//! 后端客户端单元测试与本地模拟 HTTP 服务集成测试。

use std::{
    collections::BTreeMap,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    },
    time::Duration,
};

use base64::{Engine as _, engine::general_purpose::STANDARD};
use deskbase_framework::{
    error::INPUT_INVALID,
    secret::{
        CredentialBackend, CredentialError, MemoryCredentials, SECRET_NOT_FOUND,
        SECRET_UNAVAILABLE, SecretStore, validate_key,
    },
    time::Timestamp,
};
use reqwest::{
    Method,
    header::{HeaderMap, HeaderValue, SET_COOKIE},
};
use secrecy::{ExposeSecret, SecretString};
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    sync::{Barrier, Notify},
    task::JoinHandle,
};

use crate::{
    ACCOUNT_LOCKED, BackendClient, BackendSecrets, CAPTCHA_REQUIRED, ERROR_CODES, FILE_EMPTY,
    FILE_SIZE_EXCEEDED, FILE_TYPE_NOT_ALLOWED, INVALID_CREDENTIALS, MAX_AVATAR_BYTES,
    MAX_RESPONSE_BYTES, MAX_SERVER_URL_CHARS, MEMBER_NOT_FOUND, MOBILE_NOT_BOUND, MOBILE_USED,
    NETWORK_UNREACHABLE, NOT_FOUND, ORIGIN_DENIED, PASSWORD_INVALID, PERMISSION_DENIED,
    PROTOCOL_INVALID, PasswordPolicy, RATE_LIMITED, REFRESH_COOKIE_PATH, RefreshCookie,
    RememberedConnection, SESSION_EXPIRED, SMS_CODE_EXPIRED, SMS_CODE_INVALID,
    SMS_SCENE_NOT_ALLOWED, ServerUrl, SessionExpiredKind, SessionExpiredNotice, URL_INVALID,
    USER_DISABLED, build_user_agent, build_user_agent_with_platform,
    cookie::{RefreshCookieOwner, decode_cookie, encode_cookie},
    error::map_business_error,
    extract_refresh_cookie, is_token_failure_code, refresh_secret_key, validate_avatar_bytes,
    webview_origin,
};

mod chat;

const TEST_SYNC_TIMEOUT: Duration = Duration::from_secs(5);

async fn wait_or_abort<T, F: std::future::Future>(
    task: &mut JoinHandle<T>,
    future: F,
    label: &str,
) -> F::Output {
    match tokio::time::timeout(TEST_SYNC_TIMEOUT, future).await {
        Ok(output) => output,
        Err(_) => {
            task.abort();
            panic!("timed out waiting for {label}");
        }
    }
}

async fn join_with_timeout<T>(mut task: JoinHandle<T>, label: &str) -> T {
    match tokio::time::timeout(TEST_SYNC_TIMEOUT, &mut task).await {
        Ok(joined) => joined.unwrap(),
        Err(_) => {
            task.abort();
            panic!("timed out joining {label}");
        }
    }
}

#[derive(Clone, Debug)]
struct MockRequest {
    method: String,
    path: String,
    headers: BTreeMap<String, Vec<String>>,
    body: String,
    body_bytes: Vec<u8>,
}

impl MockRequest {
    fn header(&self, name: &str) -> Option<&str> {
        self.headers
            .get(&name.to_ascii_lowercase())
            .and_then(|values| values.first())
            .map(String::as_str)
    }

    fn json_body(&self) -> Value {
        serde_json::from_str(&self.body).unwrap()
    }
}

struct MockResponse {
    status: u16,
    content_type: String,
    headers: Vec<(String, String)>,
    body: Vec<u8>,
    delay: Option<Duration>,
    barrier: Option<Arc<Barrier>>,
}

impl MockResponse {
    fn ok_json(payload: Value) -> Self {
        Self {
            status: 200,
            content_type: "application/json".to_owned(),
            headers: Vec::new(),
            body: payload.to_string().into_bytes(),
            delay: None,
            barrier: None,
        }
    }

    fn status_json(status: u16, payload: Value) -> Self {
        Self {
            status,
            content_type: "application/json".to_owned(),
            headers: Vec::new(),
            body: payload.to_string().into_bytes(),
            delay: None,
            barrier: None,
        }
    }

    fn bytes(status: u16, content_type: &str, body: Vec<u8>) -> Self {
        Self {
            status,
            content_type: content_type.to_owned(),
            headers: Vec::new(),
            body,
            delay: None,
            barrier: None,
        }
    }

    fn with_header(mut self, name: impl Into<String>, value: impl Into<String>) -> Self {
        self.headers.push((name.into(), value.into()));
        self
    }

    fn with_delay(mut self, delay: Duration) -> Self {
        self.delay = Some(delay);
        self
    }

    fn with_barrier(mut self, barrier: Arc<Barrier>) -> Self {
        self.barrier = Some(barrier);
        self
    }
}

type MockHandler = Arc<dyn Fn(&MockRequest) -> MockResponse + Send + Sync>;

struct MockServer {
    base_url: String,
    requests: Arc<Mutex<Vec<MockRequest>>>,
    handle: JoinHandle<()>,
}

impl MockServer {
    async fn start<F>(handler: F) -> Self
    where
        F: Fn(&MockRequest) -> MockResponse + Send + Sync + 'static,
    {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let addr = listener.local_addr().unwrap();
        let requests = Arc::new(Mutex::new(Vec::new()));
        let recorded = requests.clone();
        let handler: MockHandler = Arc::new(handler);

        let handle = tokio::spawn(async move {
            while let Ok((stream, _)) = listener.accept().await {
                let recorded = recorded.clone();
                let handler = handler.clone();
                tokio::spawn(async move {
                    handle_connection(stream, recorded, handler).await;
                });
            }
        });

        Self {
            base_url: format!("http://{addr}"),
            requests,
            handle,
        }
    }

    fn url(&self) -> &str {
        &self.base_url
    }

    fn requests(&self) -> Vec<MockRequest> {
        self.requests.lock().unwrap().clone()
    }
}

impl Drop for MockServer {
    fn drop(&mut self) {
        self.handle.abort();
    }
}

async fn handle_connection(
    mut stream: TcpStream,
    recorded: Arc<Mutex<Vec<MockRequest>>>,
    handler: MockHandler,
) {
    let Some(request) = read_http_request(&mut stream).await else {
        return;
    };
    recorded.lock().unwrap().push(request.clone());
    let response = handler(&request);
    if response.status == 101 {
        chat::expire_socket(stream, &request).await;
        return;
    }
    if let Some(barrier) = response.barrier
        && tokio::time::timeout(TEST_SYNC_TIMEOUT, barrier.wait())
            .await
            .is_err()
    {
        return;
    }
    if let Some(delay) = response.delay {
        tokio::time::sleep(delay).await;
    }

    let reason = match response.status {
        200 => "OK",
        401 => "Unauthorized",
        403 => "Forbidden",
        404 => "Not Found",
        429 => "Too Many Requests",
        500 => "Internal Server Error",
        _ => "Status",
    };
    let mut raw = format!(
        "HTTP/1.1 {} {}\r\nContent-Type: {}\r\nContent-Length: {}\r\nConnection: close\r\n",
        response.status,
        reason,
        response.content_type,
        response.body.len()
    );
    for (name, value) in &response.headers {
        raw.push_str(name);
        raw.push_str(": ");
        raw.push_str(value);
        raw.push_str("\r\n");
    }
    raw.push_str("\r\n");
    let _ = stream.write_all(raw.as_bytes()).await;
    let _ = stream.write_all(&response.body).await;
    let _ = stream.flush().await;
    let _ = stream.shutdown().await;
}

async fn read_http_request(stream: &mut TcpStream) -> Option<MockRequest> {
    let mut buffer = Vec::new();
    let mut chunk = [0u8; 4096];
    let header_end = loop {
        if let Some(pos) = find_header_end(&buffer) {
            break pos;
        }
        let read = stream.read(&mut chunk).await.ok()?;
        if read == 0 {
            return None;
        }
        buffer.extend_from_slice(&chunk[..read]);
    };

    let head = std::str::from_utf8(&buffer[..header_end]).ok()?;
    let mut lines = head.split("\r\n");
    let request_line = lines.next()?;
    let mut parts = request_line.split_whitespace();
    let method = parts.next()?.to_owned();
    let path = parts.next()?.to_owned();

    let mut headers: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            headers
                .entry(name.trim().to_ascii_lowercase())
                .or_default()
                .push(value.trim().to_owned());
        }
    }

    let is_chunked = headers
        .get("transfer-encoding")
        .into_iter()
        .flatten()
        .any(|value| value.to_ascii_lowercase().contains("chunked"));
    let body_start = header_end + 4;
    let body_bytes = if is_chunked {
        read_chunked_body(stream, &mut buffer, body_start).await?
    } else {
        let content_length = headers
            .get("content-length")
            .and_then(|values| values.first())
            .and_then(|value| value.parse::<usize>().ok())
            .unwrap_or(0);
        while buffer.len() < body_start + content_length {
            let read = stream.read(&mut chunk).await.ok()?;
            if read == 0 {
                break;
            }
            buffer.extend_from_slice(&chunk[..read]);
        }
        let body_end = (body_start + content_length).min(buffer.len());
        buffer[body_start..body_end].to_vec()
    };
    let body = String::from_utf8_lossy(&body_bytes).into_owned();

    Some(MockRequest {
        method,
        path,
        headers,
        body,
        body_bytes,
    })
}

async fn read_chunked_body(
    stream: &mut TcpStream,
    buffer: &mut Vec<u8>,
    mut cursor: usize,
) -> Option<Vec<u8>> {
    let mut decoded = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        let size_end = loop {
            if let Some(rel) = buffer[cursor..].windows(2).position(|w| w == b"\r\n") {
                break cursor + rel;
            }
            let read = stream.read(&mut chunk).await.ok()?;
            if read == 0 {
                return None;
            }
            buffer.extend_from_slice(&chunk[..read]);
        };
        let size_str = std::str::from_utf8(&buffer[cursor..size_end])
            .ok()?
            .split(';')
            .next()?
            .trim();
        let size = usize::from_str_radix(size_str, 16).ok()?;
        cursor = size_end + 2;
        if size == 0 {
            return Some(decoded);
        }
        while buffer.len() < cursor + size + 2 {
            let read = stream.read(&mut chunk).await.ok()?;
            if read == 0 {
                return None;
            }
            buffer.extend_from_slice(&chunk[..read]);
        }
        decoded.extend_from_slice(&buffer[cursor..cursor + size]);
        cursor += size + 2;
    }
}

fn find_header_end(bytes: &[u8]) -> Option<usize> {
    bytes.windows(4).position(|window| window == b"\r\n\r\n")
}

fn test_client() -> (TempDir, Arc<BackendSecrets>, BackendClient) {
    let dir = TempDir::new().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let client = BackendClient::with_timeout(
        secrets.clone(),
        Duration::from_secs(5),
        Duration::from_secs(10),
    )
    .unwrap();
    (dir, secrets, client)
}

fn future_millis() -> i64 {
    Timestamp::now().as_millis() + 3_600_000
}

fn past_millis() -> i64 {
    Timestamp::now().as_millis() - 60_000
}

fn member_user_payload(mobile: &str) -> Value {
    json!({
        "code": 0,
        "message": "ok",
        "data": {
            "id": "1024",
            "mobile": mobile,
            "nickname": "Test Member",
            "avatar": null,
            "email": "member@example.com",
            "sex": 1,
            "point": 120,
            "experience": 50,
            "level": {
                "id": "10",
                "name": "黄金会员",
                "level": 2,
                "icon": null
            }
        },
        "error": null
    })
}

fn login_payload_for_user(user_id: &str, access_token: &str, expires_time: i64) -> Value {
    json!({
        "code": 0,
        "message": "ok",
        "data": {
            "userId": user_id,
            "accessToken": access_token,
            "deletionCancelled": false,
            "expiresTime": expires_time
        },
        "error": null
    })
}

fn login_payload(access_token: &str, expires_time: i64) -> Value {
    login_payload_for_user("1024", access_token, expires_time)
}

#[test]
fn server_url_validation_and_normalization() {
    assert_eq!(
        ServerUrl::parse("  http://127.0.0.1:48281/  ")
            .unwrap()
            .as_str(),
        "http://127.0.0.1:48281"
    );
    assert_eq!(
        ServerUrl::parse("http://localhost:48281/app-api/")
            .unwrap()
            .as_str(),
        "http://localhost:48281"
    );
    assert_eq!(
        ServerUrl::parse("http://127.0.0.2:48281/")
            .unwrap()
            .as_str(),
        "http://127.0.0.2:48281"
    );
    assert_eq!(
        ServerUrl::parse("HTTPS://Example.COM:48281/app-api/")
            .unwrap()
            .as_str(),
        "https://example.com:48281"
    );
    assert_eq!(
        ServerUrl::parse("https://host.example/app-api")
            .unwrap()
            .as_str(),
        "https://host.example"
    );
    assert_eq!(
        ServerUrl::parse("https://host.example/sub/")
            .unwrap()
            .as_str(),
        "https://host.example/sub"
    );
    assert_eq!(
        ServerUrl::parse("http://[::1]:48281/").unwrap().as_str(),
        "http://[::1]:48281"
    );

    let url = ServerUrl::parse("https://host.example/sub/").unwrap();
    assert_eq!(
        url.app_api_url("/member/auth/login"),
        "https://host.example/sub/app-api/member/auth/login"
    );

    let oversized = format!("https://example.com/{}", "a".repeat(MAX_SERVER_URL_CHARS));
    for invalid in [
        "",
        "   ",
        "ftp://example.com",
        "file:///etc/passwd",
        "http:127.0.0.1:48281",
        "http://",
        "http://example.com",
        "HTTP://Example.COM:48281/app-api/",
        "http://192.168.1.10:8080",
        "http://0.0.0.0:48281",
        "http://[::]:48281",
        "http://localhost.example.com",
        "https://example.com/a b",
        "https://example.com/\npath",
        "https://user:pass@example.com",
        "https://user@example.com",
        "https://example.com?x=1",
        "https://example.com#section",
        "https://example.com\\path",
        oversized.as_str(),
    ] {
        assert_eq!(
            ServerUrl::parse(invalid).unwrap_err().code(),
            URL_INVALID,
            "{invalid}"
        );
    }
    assert_eq!(ERROR_CODES.len(), 26);
    assert!(is_token_failure_code(1_004_003));
    assert!(!is_token_failure_code(1_004_005));
    assert!(!is_token_failure_code(1_004_008));
}

#[test]
fn cookie_extraction_and_secret_key_derivation() {
    let mut headers = HeaderMap::new();
    headers.append(
        SET_COOKIE,
        HeaderValue::from_static("other_cookie=ignored; Path=/app-api/member; HttpOnly"),
    );
    headers.append(
        SET_COOKIE,
        HeaderValue::from_static(
            "custom_rt_first=old-val; PATH=\"/app-api/member/auth/\"; HttpOnly; Max-Age=3600",
        ),
    );
    headers.append(
        SET_COOKIE,
        HeaderValue::from_static(
            "custom_rt_cleared=bye; Path=/app-api/member/auth; Max-Age=0; HttpOnly",
        ),
    );
    headers.append(
        SET_COOKIE,
        HeaderValue::from_static(
            "custom_rt_neg=bye; Path=/app-api/member/auth; Max-Age=-10; HttpOnly",
        ),
    );
    headers.append(
        SET_COOKIE,
        HeaderValue::from_static(
            "member_refresh_token=secret-value-123; pAtH=/app-api/member/auth; SameSite=Lax",
        ),
    );

    let extracted = extract_refresh_cookie(&headers).unwrap();
    assert_eq!(extracted.name, "member_refresh_token");
    assert_eq!(extracted.value.expose_secret(), "secret-value-123");
    assert!(!format!("{extracted:?}").contains("secret-value-123"));
    assert_eq!(REFRESH_COOKIE_PATH, "/app-api/member/auth");

    let owner = RefreshCookieOwner {
        server_url: "https://example.com".to_owned(),
        mobile: "13800138000".to_owned(),
        user_id: "1024".to_owned(),
    };
    let encoded = encode_cookie(&extracted, &owner).unwrap();
    let decoded = decode_cookie(&encoded).unwrap();
    assert_eq!(decoded.cookie.name, "member_refresh_token");
    assert_eq!(decoded.cookie.value.expose_secret(), "secret-value-123");
    assert_eq!(decoded.owner, owner);

    let mut only_cleared = HeaderMap::new();
    only_cleared.append(
        SET_COOKIE,
        HeaderValue::from_static("rt=dead; Path=/app-api/member/auth; Max-Age=0"),
    );
    assert!(extract_refresh_cookie(&only_cleared).is_none());

    let key = refresh_secret_key("https://example.com", "13800138000");
    assert!(key.starts_with("backend.refresh."));
    assert_eq!(key.len(), "backend.refresh.".len() + 64);
    validate_key(&key).unwrap();
    assert_ne!(
        key,
        refresh_secret_key("https://other.example.com", "13800138000")
    );
    assert_ne!(
        key,
        refresh_secret_key("https://example.com", "13900139000")
    );
}

#[tokio::test]
async fn password_policy_returns_policy_or_none_on_404() {
    let (_dir, _secrets, client) = test_client();

    let server = MockServer::start(|req| match req.path.as_str() {
        "/app-api/member/auth/password-policy" => MockResponse::ok_json(json!({
            "code": 0,
            "message": "ok",
            "data": { "minLength": 10, "maxBytes": 72 }
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let policy = client.password_policy(server.url()).await.unwrap();
    assert_eq!(
        policy,
        Some(PasswordPolicy {
            min_length: 10,
            max_bytes: 72
        })
    );

    let legacy_server =
        MockServer::start(|_| MockResponse::status_json(404, json!({ "detail": "Not Found" })))
            .await;
    assert_eq!(
        client.password_policy(legacy_server.url()).await.unwrap(),
        None
    );
}

#[tokio::test]
async fn public_member_requests_bind_purpose_and_keep_the_deployment_prefix() {
    use crate::CaptchaPurpose::{Login, PasswordReset};

    let (_dir, _secrets, client) = test_client();
    let server = MockServer::start(|req| {
        let data = match req.path.as_str() {
            "/team/admin-api/system/captcha/get" => json!({
                "provider": "block_puzzle", "purpose": "password_reset", "token": "a".repeat(43),
                "data": { "width": 320, "height": 160, "piece_width": 42, "image": "jpeg", "piece": "png" }
            }),
            "/team/admin-api/system/captcha/check" => json!({
                "purpose": "password_reset", "verification": "v".repeat(43)
            }),
            "/team/app-api/member/auth/send-sms-code" => json!(4),
            "/team/app-api/member/user/reset-password" => json!(false),
            _ => return MockResponse::status_json(404, json!({})),
        };
        MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data":data }))
    }).await;
    let url = ServerUrl::parse(&format!("{}/team/", server.url())).unwrap();
    let mobile = "13800138000";
    let challenge = client.captcha_get(&url, PasswordReset).await.unwrap();
    assert_eq!(challenge.piece_width, 42);
    let proof = client
        .captcha_check(&url, PasswordReset, &challenge.challenge_id, 135)
        .await
        .unwrap();
    assert_eq!(
        client
            .send_sms_code(&url, mobile, PasswordReset, Some(&proof))
            .await
            .unwrap(),
        4
    );
    client
        .send_sms_code(&url, mobile, Login, None)
        .await
        .unwrap();
    let error = client
        .reset_password(&url, mobile, "0123", &SecretString::from("secret"))
        .await
        .unwrap_err();
    assert_eq!(error.code(), PROTOCOL_INVALID);
    let requests = server.requests();
    assert_eq!(requests.len(), 5);
    for request in &requests[..2] {
        assert_eq!(request.header("terminal"), None);
    }
    for request in &requests[2..] {
        assert_eq!(request.header("terminal"), Some("40"));
    }
    assert!(
        requests
            .iter()
            .all(|r| r.header("authorization").is_none() && r.header("cookie").is_none())
    );
    assert_eq!(requests[0].json_body(), json!({"purpose":"password_reset"}));
    assert_eq!(
        requests[1].json_body(),
        json!({
            "purpose":"password_reset","challengeId":"a".repeat(43),"answer":{"points":[{"x":135,"y":0}]}
        })
    );
    assert_eq!(
        requests[2].json_body(),
        json!({"mobile":mobile,"scene":4,"verification":"v".repeat(43)})
    );
    assert_eq!(requests[3].json_body(), json!({"mobile":mobile,"scene":1}));
    assert_eq!(requests[4].method, "PUT");
    assert_eq!(
        requests[4].json_body(),
        json!({"mobile":mobile,"code":"0123","password":"secret"})
    );
    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(
        client
            .captcha_check(&url, Login, &challenge.challenge_id, 135)
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert_eq!(
        map_business_error(1_002_002).code(),
        crate::CAPTCHA_INCORRECT
    );
    assert_eq!(map_business_error(1_002_004).code(), crate::CAPTCHA_EXPIRED);
    assert_eq!(map_business_error(1_003_003_007).code(), SMS_CODE_INVALID);
}

#[tokio::test]
async fn login_normal_flow_and_provisional_cleanup() {
    let (_dir, secrets, client) = test_client();

    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-login-1", future_millis())).with_header(
                "Set-Cookie",
                "member_refresh=rt-login-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let snapshot = client
        .login(
            &format!("{}/app-api/", server.url()),
            "13800138000",
            &SecretString::from("secret-pass"),
            Some("captcha-token-1"),
        )
        .await
        .unwrap();

    assert_eq!(snapshot.session_id, "1");
    assert_eq!(snapshot.server_url, server.url());
    assert_eq!(snapshot.user.id, "1024");
    assert_eq!(snapshot.user.mobile.as_deref(), Some("13800138000"));
    assert_eq!(snapshot.user.nickname.as_deref(), Some("Test Member"));
    assert_eq!(snapshot.refresh_count, 0);
    assert!(snapshot.last_refreshed_at.is_none());
    assert_eq!(client.current_snapshot().unwrap(), Some(snapshot));

    let requests = server.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(requests[0].path, "/app-api/member/auth/login");
    assert_eq!(requests[1].path, "/app-api/member/user/get");
    let login_json = requests[0].json_body();
    assert_eq!(login_json["mobile"], "13800138000");
    assert_eq!(login_json["password"], "secret-pass");
    assert_eq!(login_json["verification"], "captcha-token-1");
    assert!(login_json.get("username").is_none());

    assert_eq!(
        requests[1].header("authorization"),
        Some("Bearer at-login-1")
    );

    let key = refresh_secret_key(server.url(), "13800138000");
    let stored = decode_cookie(&secrets.get(&key).unwrap()).unwrap();
    assert_eq!(stored.cookie.name, "member_refresh");
    assert_eq!(stored.cookie.value.expose_secret(), "rt-login-1");
    assert_eq!(stored.owner.server_url, server.url());
    assert_eq!(stored.owner.mobile, "13800138000");
    assert_eq!(stored.owner.user_id, "1024");

    // Failed member/user/get must clean up provisional session.
    let (_dir2, secrets2, client2) = test_client();
    let failing_user_server =
        MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
            ("POST", "/app-api/member/auth/login") => {
                MockResponse::ok_json(login_payload("at-fail", future_millis())).with_header(
                    "Set-Cookie",
                    "member_refresh=rt-fail; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                )
            }
            ("GET", "/app-api/member/user/get") => MockResponse::ok_json(json!({
                "code": 500,
                "message": "member get error",
                "data": null
            })),
            _ => MockResponse::status_json(404, json!({})),
        })
        .await;

    let err = client2
        .login(
            failing_user_server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap_err();
    assert_eq!(err.params()["serverCode"], "500");
    assert!(!err.params().contains_key("serverMessage"));
    assert!(client2.current_snapshot().unwrap().is_none());
    let failed_key = refresh_secret_key(failing_user_server.url(), "13800138000");
    assert_eq!(
        secrets2.get(&failed_key).unwrap_err().code(),
        SECRET_NOT_FOUND
    );
}

#[tokio::test]
async fn login_and_member_error_mappings() {
    let (_dir, _secrets, client) = test_client();

    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            let body = req.json_body();
            assert!(body.get("verification").is_none());
            let mobile = body["mobile"].as_str().unwrap_or_default();
            match mobile {
                "13800000001" => MockResponse::ok_json(json!({
                    "code": 1_003_003_000,
                    "message": "手机号或密码不正确",
                    "data": null
                })),
                "13800000002" => MockResponse::ok_json(json!({
                    "code": 1_003_003_003,
                    "message": "账号已临时锁定",
                    "data": null
                })),
                "13800000003" => MockResponse::ok_json(json!({
                    "code": 1_003_003_001,
                    "message": "会员账号已被禁用",
                    "data": null
                })),
                "13800000004" => MockResponse::ok_json(json!({
                    "code": 1_003_003_002,
                    "message": "验证码校验失败",
                    "data": null
                })),
                "13800000005" => MockResponse::ok_json(json!({
                    "code": 1_002_003_013,
                    "message": "密码长度不足",
                    "data": null
                })),
                "13800000006" => MockResponse::ok_json(json!({
                    "code": 1_002_014_003,
                    "message": "验证码不正确",
                    "data": null
                })),
                "13800000007" => MockResponse::ok_json(json!({
                    "code": 1_002_014_001,
                    "message": "验证码已过期",
                    "data": null
                })),
                "13800000008" => MockResponse::ok_json(json!({
                    "code": 1_003_003_006,
                    "message": "短信场景不允许",
                    "data": null
                })),
                "13800000009" => MockResponse::ok_json(json!({
                    "code": 1_003_001_000,
                    "message": "会员用户不存在",
                    "data": null
                })),
                "13800000010" => MockResponse::ok_json(json!({
                    "code": 1_003_001_001,
                    "message": "手机号未注册会员",
                    "data": null
                })),
                "13800000011" => MockResponse::ok_json(json!({
                    "code": 1_003_001_002,
                    "message": "手机号已被使用",
                    "data": null
                })),
                "13800000012" => MockResponse::ok_json(json!({
                    "code": 1_002_014_005,
                    "message": "短信发送过于频繁",
                    "data": null
                })),
                _ => MockResponse::status_json(404, json!({})),
            }
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let cases = [
        ("13800000001", INVALID_CREDENTIALS, "1003003000"),
        ("13800000002", ACCOUNT_LOCKED, "1003003003"),
        ("13800000003", USER_DISABLED, "1003003001"),
        ("13800000004", CAPTCHA_REQUIRED, "1003003002"),
        ("13800000005", PASSWORD_INVALID, "1002003013"),
        ("13800000006", SMS_CODE_INVALID, "1002014003"),
        ("13800000007", SMS_CODE_EXPIRED, "1002014001"),
        ("13800000008", SMS_SCENE_NOT_ALLOWED, "1003003006"),
        ("13800000009", MEMBER_NOT_FOUND, "1003001000"),
        ("13800000010", MOBILE_NOT_BOUND, "1003001001"),
        ("13800000011", MOBILE_USED, "1003001002"),
        ("13800000012", RATE_LIMITED, "1002014005"),
    ];
    for (mobile, expected_code, expected_server_code) in cases {
        let error = client
            .login(server.url(), mobile, &SecretString::from("old-pass"), None)
            .await
            .unwrap_err();
        assert_eq!(error.code(), expected_code);
        assert_eq!(error.params()["serverCode"], expected_server_code);
        assert!(!error.params().contains_key("serverMessage"));
        assert!(!error.params().contains_key("serverErrorFields"));
    }
}

#[tokio::test]
async fn request_json_refreshes_on_1004003_and_rotates_cookie() {
    let (_dir, secrets, client) = test_client();

    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-v1", future_millis())).with_header(
                "Set-Cookie",
                "dyn_cookie=rt-v1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            assert_eq!(req.header("cookie"), Some("dyn_cookie=rt-v1"));
            assert_eq!(req.header("origin"), Some(webview_origin()));
            MockResponse::ok_json(login_payload("at-v2", future_millis())).with_header(
                "Set-Cookie",
                "rotated_cookie=rt-v2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/demo/ping") => match req.header("authorization") {
            Some("Bearer at-v1") => MockResponse::ok_json(json!({
                "code": 1_004_003,
                "message": "访问令牌已过期",
                "data": null
            })),
            Some("Bearer at-v2") => MockResponse::ok_json(json!({
                "code": 0,
                "message": "ok",
                "data": { "pong": true }
            })),
            _ => MockResponse::status_json(401, json!({})),
        },
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let result: Value = client
        .request_json::<(), Value>(Method::GET, "/member/demo/ping", None)
        .await
        .unwrap();
    assert_eq!(result["pong"], true);

    let snapshot = client.current_snapshot().unwrap().unwrap();
    assert_eq!(snapshot.refresh_count, 1);
    assert!(snapshot.last_refreshed_at.is_some());

    let key = refresh_secret_key(server.url(), "13800138000");
    let rotated = decode_cookie(&secrets.get(&key).unwrap()).unwrap();
    assert_eq!(rotated.cookie.name, "rotated_cookie");
    assert_eq!(rotated.cookie.value.expose_secret(), "rt-v2");
}

#[tokio::test]
async fn concurrent_requests_share_single_flight_refresh() {
    let (_dir, _secrets, client) = test_client();
    let client = Arc::new(client);
    let refresh_hits = Arc::new(AtomicUsize::new(0));
    let expired_barrier = Arc::new(Barrier::new(2));

    let hits_clone = refresh_hits.clone();
    let barrier_clone = expired_barrier.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "rt_single=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            hits_clone.fetch_add(1, Ordering::SeqCst);
            MockResponse::ok_json(login_payload("at-2", future_millis()))
                .with_header(
                    "Set-Cookie",
                    "rt_single=rt-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                )
                .with_delay(Duration::from_millis(60))
        }
        ("GET", "/app-api/member/demo/a") | ("GET", "/app-api/member/demo/b") => {
            match req.header("authorization") {
                Some("Bearer at-1") => MockResponse::ok_json(json!({
                    "code": 1_004_003,
                    "message": "expired",
                    "data": null
                }))
                .with_barrier(barrier_clone.clone()),
                Some("Bearer at-2") => MockResponse::ok_json(json!({
                    "code": 0,
                    "message": "ok",
                    "data": { "path": req.path }
                })),
                _ => MockResponse::status_json(401, json!({})),
            }
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let (res_a, res_b) = tokio::join!(
        client.request_json::<(), Value>(Method::GET, "/member/demo/a", None),
        client.request_json::<(), Value>(Method::GET, "/member/demo/b", None),
    );
    assert_eq!(res_a.unwrap()["path"], "/app-api/member/demo/a");
    assert_eq!(res_b.unwrap()["path"], "/app-api/member/demo/b");
    assert_eq!(refresh_hits.load(Ordering::SeqCst), 1);
    assert_eq!(client.current_snapshot().unwrap().unwrap().refresh_count, 1);
}

#[tokio::test]
async fn refresh_origin_denied_records_notice_notifies_and_keeps_secret() {
    let (_dir, secrets, client) = test_client();
    let notices = Arc::new(Mutex::new(Vec::<SessionExpiredNotice>::new()));
    let notices_cb = notices.clone();
    client
        .on_session_expired(Arc::new(move |notice| {
            notices_cb.lock().unwrap().push(notice);
        }))
        .unwrap();

    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "rt_origin=rt-keep; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/check") => MockResponse::ok_json(json!({
            "code": 1_004_003,
            "message": "expired",
            "data": null
        })),
        ("POST", "/app-api/member/auth/refresh-token") => MockResponse::ok_json(json!({
            "code": 1_004_008,
            "message": "来源未被允许",
            "data": null
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let error = client
        .request_json::<(), Value>(Method::GET, "/member/demo/check", None)
        .await
        .unwrap_err();
    assert_eq!(error.code(), ORIGIN_DENIED);
    assert_eq!(error.params()["serverCode"], "1004008");
    assert_eq!(error.params()["origin"], webview_origin());
    assert!(!error.params().contains_key("serverMessage"));

    assert!(client.current_snapshot().unwrap().is_none());
    let expected_notice = SessionExpiredNotice {
        kind: SessionExpiredKind::OriginDenied,
        origin: Some(webview_origin().to_owned()),
    };
    assert_eq!(
        client.last_expired_notice().unwrap(),
        Some(expected_notice.clone())
    );
    assert_eq!(notices.lock().unwrap().as_slice(), &[expected_notice]);

    let key = refresh_secret_key(server.url(), "13800138000");
    assert!(secrets.get(&key).is_ok());

    client.clear_expired_notice().unwrap();
    assert!(client.last_expired_notice().unwrap().is_none());
}

#[tokio::test]
async fn refresh_token_invalid_1004001_deletes_secret_and_records_notice() {
    let (_dir, secrets, client) = test_client();
    let notices = Arc::new(Mutex::new(Vec::<SessionExpiredNotice>::new()));
    let notices_cb = notices.clone();
    client
        .on_session_expired(Arc::new(move |notice| {
            notices_cb.lock().unwrap().push(notice);
        }))
        .unwrap();

    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "rt_dead=rt-dead-val; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/check") => MockResponse::ok_json(json!({
            "code": 1_004_003,
            "message": "expired",
            "data": null
        })),
        ("POST", "/app-api/member/auth/refresh-token") => MockResponse::ok_json(json!({
            "code": 1_004_001,
            "message": "刷新令牌无效",
            "data": null
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let error = client
        .request_json::<(), Value>(Method::GET, "/member/demo/check", None)
        .await
        .unwrap_err();
    assert_eq!(error.code(), SESSION_EXPIRED);
    assert!(client.current_snapshot().unwrap().is_none());

    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);

    let expected_notice = SessionExpiredNotice {
        kind: SessionExpiredKind::TokenExpired,
        origin: None,
    };
    assert_eq!(
        client.last_expired_notice().unwrap(),
        Some(expected_notice.clone())
    );
    assert_eq!(notices.lock().unwrap().as_slice(), &[expected_notice]);
}

#[tokio::test]
async fn restore_session_success_and_failure_paths() {
    let (_dir, secrets, client) = test_client();

    // Missing secret -> SESSION_EXPIRED + TokenExpired notice.
    let missing_err = client
        .restore_session_for_subject("http://127.0.0.1:48281", "13800138000", "1024")
        .await
        .unwrap_err();
    assert_eq!(missing_err.code(), SESSION_EXPIRED);
    assert_eq!(
        client.last_expired_notice().unwrap(),
        Some(SessionExpiredNotice {
            kind: SessionExpiredKind::TokenExpired,
            origin: None,
        })
    );

    // Success path: restores session, rotates cookie, clears expired notice.
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/refresh-token") => {
            assert_eq!(req.header("cookie"), Some("saved_rt=rt-old"));
            assert_eq!(req.header("origin"), Some(webview_origin()));
            MockResponse::ok_json(login_payload("at-restored", future_millis())).with_header(
                "Set-Cookie",
                "saved_rt=rt-rotated; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            assert_eq!(req.header("authorization"), Some("Bearer at-restored"));
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let key = refresh_secret_key(server.url(), "13800138000");
    let stored = encode_cookie(
        &RefreshCookie {
            name: "saved_rt".to_owned(),
            value: SecretString::from("rt-old"),
        },
        &RefreshCookieOwner {
            server_url: server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&key, &stored).unwrap();

    let other_server = MockServer::start(|_| MockResponse::status_json(404, json!({}))).await;
    for (url, mobile) in [
        (other_server.url(), "13800138000"),
        (server.url(), "13900139000"),
    ] {
        let error = client
            .restore_session_for_subject(url, mobile, "1024")
            .await
            .unwrap_err();
        assert_eq!(error.code(), SESSION_EXPIRED);
        assert!(client.current_snapshot().unwrap().is_none());
    }
    assert!(server.requests().is_empty());
    assert!(other_server.requests().is_empty());

    let snapshot = client
        .restore_session_for_subject(&format!("{}/app-api/", server.url()), "13800138000", "1024")
        .await
        .unwrap();
    assert_eq!(snapshot.refresh_count, 1);
    assert!(snapshot.last_refreshed_at.is_some());
    assert!(client.last_expired_notice().unwrap().is_none());
    assert_eq!(
        decode_cookie(&secrets.get(&key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-rotated"
    );

    // Network unreachable must NOT delete stored secret.
    let closed_listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let closed_addr = closed_listener.local_addr().unwrap();
    drop(closed_listener);
    let closed_url = format!("http://{closed_addr}");
    let closed_key = refresh_secret_key(&closed_url, "13800138000");
    let closed_stored = encode_cookie(
        &RefreshCookie {
            name: "saved_rt".to_owned(),
            value: SecretString::from("rt-old"),
        },
        &RefreshCookieOwner {
            server_url: closed_url.clone(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&closed_key, &closed_stored).unwrap();
    let net_err = client
        .restore_session_for_subject(&closed_url, "13800138000", "1024")
        .await
        .unwrap_err();
    assert_eq!(net_err.code(), NETWORK_UNREACHABLE);
    assert!(secrets.get(&closed_key).is_ok());

    // 1004008 keeps secret and sets OriginDenied notice; 1004005 deletes secret.
    let origin_server = MockServer::start(|_| {
        MockResponse::ok_json(json!({
            "code": 1_004_008,
            "message": "Origin denied",
            "data": null
        }))
    })
    .await;
    let origin_key = refresh_secret_key(origin_server.url(), "13800138000");
    let origin_stored = encode_cookie(
        &RefreshCookie {
            name: "saved_rt".to_owned(),
            value: SecretString::from("rt-old"),
        },
        &RefreshCookieOwner {
            server_url: origin_server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&origin_key, &origin_stored).unwrap();
    let origin_err = client
        .restore_session_for_subject(origin_server.url(), "13800138000", "1024")
        .await
        .unwrap_err();
    assert_eq!(origin_err.code(), ORIGIN_DENIED);
    assert!(secrets.get(&origin_key).is_ok());
    assert_eq!(
        client.last_expired_notice().unwrap().unwrap().kind,
        SessionExpiredKind::OriginDenied
    );

    let disabled_server = MockServer::start(|_| {
        MockResponse::ok_json(json!({
            "code": 1_004_005,
            "message": "用户已禁用",
            "data": null
        }))
    })
    .await;
    let disabled_key = refresh_secret_key(disabled_server.url(), "13800138000");
    let disabled_stored = encode_cookie(
        &RefreshCookie {
            name: "saved_rt".to_owned(),
            value: SecretString::from("rt-old"),
        },
        &RefreshCookieOwner {
            server_url: disabled_server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&disabled_key, &disabled_stored).unwrap();
    let disabled_err = client
        .restore_session_for_subject(disabled_server.url(), "13800138000", "1024")
        .await
        .unwrap_err();
    assert_eq!(disabled_err.code(), USER_DISABLED);
    assert_eq!(
        secrets.get(&disabled_key).unwrap_err().code(),
        SECRET_NOT_FOUND
    );
}

#[tokio::test]
async fn logout_valid_token_expired_token_and_offline_cleanup() {
    // 1. Valid access token logs out directly without refresh.
    let (_dir1, secrets1, client1) = test_client();
    let server1 = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-valid", future_millis())).with_header(
                "Set-Cookie",
                "rt_logout=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/logout") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;
    client1
        .login(
            server1.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    client1.logout().await.unwrap();
    assert!(client1.current_snapshot().unwrap().is_none());
    let key1 = refresh_secret_key(server1.url(), "13800138000");
    assert_eq!(secrets1.get(&key1).unwrap_err().code(), SECRET_NOT_FOUND);
    let logout_req1 = server1
        .requests()
        .into_iter()
        .find(|req| req.path == "/app-api/member/auth/logout")
        .unwrap();
    assert_eq!(logout_req1.header("authorization"), Some("Bearer at-valid"));
    assert_eq!(logout_req1.header("cookie"), Some("rt_logout=rt-1"));
    assert_eq!(logout_req1.header("origin"), Some(webview_origin()));
    assert!(
        !server1
            .requests()
            .iter()
            .any(|req| req.path == "/app-api/member/auth/refresh-token")
    );

    // 2. Locally expired access token refreshes first, then logs out with rotated token & cookie.
    let (_dir2, secrets2, client2) = test_client();
    let server2 = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-expired", past_millis())).with_header(
                "Set-Cookie",
                "rt_exp=rt-old; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            MockResponse::ok_json(login_payload("at-fresh", future_millis())).with_header(
                "Set-Cookie",
                "rt_exp=rt-fresh; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("POST", "/app-api/member/auth/logout") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;
    client2
        .login(
            server2.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    client2.logout().await.unwrap();
    assert!(client2.current_snapshot().unwrap().is_none());
    let key2 = refresh_secret_key(server2.url(), "13800138000");
    assert_eq!(secrets2.get(&key2).unwrap_err().code(), SECRET_NOT_FOUND);
    let logout_req2 = server2
        .requests()
        .into_iter()
        .find(|req| req.path == "/app-api/member/auth/logout")
        .unwrap();
    assert_eq!(logout_req2.header("authorization"), Some("Bearer at-fresh"));
    assert_eq!(logout_req2.header("cookie"), Some("rt_exp=rt-fresh"));

    // 3. When refresh & logout both fail, local memory and SecretStore are still cleared.
    let (_dir3, secrets3, client3) = test_client();
    let server3 = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-fail", future_millis())).with_header(
                "Set-Cookie",
                "rt_fail=rt-dead; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/logout") => MockResponse::ok_json(json!({
            "code": 1_004_003,
            "message": "expired",
            "data": null
        })),
        ("POST", "/app-api/member/auth/refresh-token") => MockResponse::ok_json(json!({
            "code": 1_004_001,
            "message": "refresh invalid",
            "data": null
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;
    client3
        .login(
            server3.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    client3.logout().await.unwrap();
    assert!(client3.current_snapshot().unwrap().is_none());
    assert!(client3.last_expired_notice().unwrap().is_none());
    let key3 = refresh_secret_key(server3.url(), "13800138000");
    assert_eq!(secrets3.get(&key3).unwrap_err().code(), SECRET_NOT_FOUND);
}

#[tokio::test]
async fn logout_retries_once_after_401_and_public_helpers_work() {
    let (_dir, secrets, client) = test_client();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "rt_retry=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            let next = if req.header("cookie") == Some("rt_retry=rt-1") {
                ("at-2", "rt-2")
            } else {
                ("at-3", "rt-3")
            };
            MockResponse::ok_json(login_payload(next.0, future_millis())).with_header(
                "Set-Cookie",
                format!(
                    "rt_retry={}; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                    next.1
                ),
            )
        }
        ("POST", "/app-api/member/auth/logout") => match req.header("authorization") {
            Some("Bearer at-2") => MockResponse::ok_json(json!({
                "code": 1_004_003,
                "message": "expired on server",
                "data": null
            })),
            Some("Bearer at-3") => {
                MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
            }
            _ => MockResponse::status_json(401, json!({})),
        },
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let gen1 = client.refresh_access_token().await.unwrap();
    assert!(gen1 >= 2);
    let user = client.refresh_member_user().await.unwrap();
    assert_eq!(user.mobile.as_deref(), Some("13800138000"));

    client.logout().await.unwrap();
    assert!(client.current_snapshot().unwrap().is_none());
    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);

    let logout_reqs: Vec<_> = server
        .requests()
        .into_iter()
        .filter(|req| req.path == "/app-api/member/auth/logout")
        .collect();
    assert_eq!(logout_reqs.len(), 2);
    assert_eq!(logout_reqs[0].header("authorization"), Some("Bearer at-2"));
    assert_eq!(logout_reqs[1].header("authorization"), Some("Bearer at-3"));
    assert_eq!(logout_reqs[1].header("cookie"), Some("rt_retry=rt-3"));
}

#[test]
fn user_agent_formats_product_version_and_platform() {
    assert_eq!(
        build_user_agent_with_platform("Example App", "1.2.3", "Windows NT 10.0; Win64; x64"),
        "ExampleApp/1.2.3 (Windows NT 10.0; Win64; x64)"
    );
    assert_eq!(
        build_user_agent_with_platform("示例应用", "2.0.0", "Macintosh; Intel Mac OS X"),
        "DeskBase/2.0.0 (Macintosh; Intel Mac OS X)"
    );
    let current = build_user_agent("Dushan DeskBase", "0.1.0");
    assert!(current.contains("/0.1.0 ("));
    assert!(current.ends_with(')'));
    assert!(!current.split(' ').next().unwrap().contains(' '));
}

#[tokio::test]
async fn app_api_requests_send_desktop_terminal() {
    let (_dir, _secrets, client) = test_client();
    let server = MockServer::start(|_| {
        MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": 4 }))
    })
    .await;
    let url = ServerUrl::parse(server.url()).unwrap();
    client
        .send_sms_code(&url, "13800138000", crate::CaptchaPurpose::Login, None)
        .await
        .unwrap();

    let requests = server.requests();
    assert_eq!(requests[0].path, "/app-api/member/auth/send-sms-code");
    assert_eq!(requests[0].header("terminal"), Some("40"));
}

#[tokio::test]
async fn backend_client_sends_configured_user_agent_header() {
    let dir = TempDir::new().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let client = BackendClient::with_identity(secrets, "Example App", "1.2.3").unwrap();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("GET", "/app-api/member/auth/password-policy") => MockResponse::ok_json(json!({
            "code": 0,
            "message": "ok",
            "data": { "minLength": 10, "maxBytes": 72 }
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    assert!(
        client
            .password_policy(server.url())
            .await
            .unwrap()
            .is_some()
    );
    let expected = build_user_agent("Example App", "1.2.3");
    let requests = server.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].header("user-agent"), Some(expected.as_str()));
}

#[tokio::test]
async fn business_error_only_exposes_controlled_params() {
    let (_dir, _secrets, client) = test_client();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => MockResponse::ok_json(json!({
            "code": 422,
            "message": "SYNTHETIC_SERVER_MESSAGE_422",
            "data": null,
            "error": {
                "fields": [
                    { "field": "mobile", "message": "SYNTHETIC_FIELD_MESSAGE" },
                    { "field": "", "message": "SYNTHETIC_EMPTY_FIELD" }
                ]
            }
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let error = client
        .login(server.url(), "12345", &SecretString::from("pass"), None)
        .await
        .unwrap_err();
    assert_eq!(error.code(), crate::SERVER_ERROR);
    assert_eq!(
        error.params().get("serverCode").map(String::as_str),
        Some("422")
    );
    assert_eq!(error.params().len(), 1);
    assert!(!error.params().contains_key("serverMessage"));
    assert!(!error.params().contains_key("serverErrorFields"));
    let serialized = serde_json::to_string(error.params()).unwrap();
    let debugged = format!("{error:?}");
    assert!(!serialized.contains("SYNTHETIC_SERVER_MESSAGE_422"));
    assert!(!serialized.contains("SYNTHETIC_FIELD_MESSAGE"));
    assert!(!debugged.contains("SYNTHETIC_SERVER_MESSAGE_422"));
    assert!(!debugged.contains("SYNTHETIC_FIELD_MESSAGE"));
}

const TINY_PNG: &[u8] = &[
    0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, b'I', b'H', b'D', b'R',
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4,
    0x89,
];
const TINY_PNG_NEW: &[u8] = &[
    0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, b'I', b'H', b'D', b'R',
    0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x02, 0x08, 0x06, 0x00, 0x00, 0x00, 0x72, 0xB6, 0x0D,
    0x24,
];
const TINY_JPEG: &[u8] = &[0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, b'J', b'F', b'I', b'F'];
const TINY_GIF: &[u8] = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;";
const TINY_WEBP: &[u8] = b"RIFF\x12\x00\x00\x00WEBPVP8 \x06\x00\x00\x00";

#[tokio::test]
async fn refresh_member_user_replaces_active_snapshot_user_and_avatar_data_url() {
    let (_dir, _secrets, client) = test_client();
    let nickname = Arc::new(Mutex::new("初始昵称".to_owned()));
    let avatar: Arc<Mutex<Option<String>>> =
        Arc::new(Mutex::new(Some("/files/old.png".to_owned())));

    let nick_srv = nickname.clone();
    let avatar_srv = avatar.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-refresh-user", future_millis())).with_header(
                "Set-Cookie",
                "rt_user=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => MockResponse::ok_json(json!({
            "code": 0,
            "message": "ok",
            "data": {
                "id": "1024",
                "mobile": "13800138000",
                "nickname": nick_srv.lock().unwrap().clone(),
                "avatar": avatar_srv.lock().unwrap().clone(),
                "avatarDataUrl": "javascript:alert(1)"
            },
            "error": null
        })),
        ("GET", "/files/old.png") => MockResponse::bytes(200, "image/png", TINY_PNG.to_vec()),
        ("GET", "/files/new.png") => MockResponse::bytes(200, "image/png", TINY_PNG_NEW.to_vec()),
        ("GET", "/files/broken.png") => MockResponse::bytes(404, "text/plain", b"missing".to_vec()),
        ("GET", "/files/svg.png") => MockResponse::bytes(
            200,
            "image/svg+xml",
            b"<svg xmlns='http://www.w3.org/2000/svg'></svg>".to_vec(),
        ),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let old_data_url = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG));
    let new_data_url = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG_NEW));

    let before = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    assert_eq!(before.user.nickname.as_deref(), Some("初始昵称"));
    assert_eq!(before.user.avatar.as_deref(), Some("/files/old.png"));
    assert_eq!(
        before.user.avatar_data_url.as_deref(),
        Some(old_data_url.as_str())
    );

    *nickname.lock().unwrap() = "新昵称".to_owned();
    *avatar.lock().unwrap() = Some("/files/new.png".to_owned());

    let updated = client.refresh_member_user().await.unwrap();
    assert_eq!(updated.nickname.as_deref(), Some("新昵称"));
    assert_eq!(updated.avatar.as_deref(), Some("/files/new.png"));
    assert_eq!(
        updated.avatar_data_url.as_deref(),
        Some(new_data_url.as_str())
    );

    let after = client.current_snapshot().unwrap().unwrap();
    assert_eq!(after.user, updated);
    assert_eq!(after.server_url, before.server_url);
    assert_eq!(after.connected_at, before.connected_at);
    assert_eq!(after.last_refreshed_at, before.last_refreshed_at);
    assert_eq!(after.refresh_count, before.refresh_count);

    // 清空头像后 avatar 与 avatar_data_url 均回到 None
    *avatar.lock().unwrap() = None;
    let cleared = client.refresh_member_user().await.unwrap();
    assert!(cleared.avatar.is_none());
    assert!(cleared.avatar_data_url.is_none());
    assert!(
        client
            .current_snapshot()
            .unwrap()
            .unwrap()
            .user
            .avatar_data_url
            .is_none()
    );

    // 头像下载失败（404 / SVG）不阻断刷新，avatar_data_url 回退 None
    for failing_path in ["/files/broken.png", "/files/svg.png"] {
        *avatar.lock().unwrap() = Some(failing_path.to_owned());
        let refreshed = client.refresh_member_user().await.unwrap();
        assert_eq!(refreshed.avatar.as_deref(), Some(failing_path));
        assert!(refreshed.avatar_data_url.is_none());
        assert!(
            client
                .current_snapshot()
                .unwrap()
                .unwrap()
                .user
                .avatar_data_url
                .is_none()
        );
    }
}

#[tokio::test]
async fn restore_session_encodes_avatar_and_falls_back_on_download_failure() {
    let (_dir, secrets, client) = test_client();
    let avatar_path: Arc<Mutex<String>> = Arc::new(Mutex::new("/files/avatar.png".to_owned()));
    let avatar_srv = avatar_path.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            MockResponse::ok_json(login_payload("at-2", future_millis())).with_header(
                "Set-Cookie",
                "rt=rt-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => MockResponse::ok_json(json!({
            "code": 0,
            "message": "ok",
            "data": {
                "id": "1024",
                "mobile": "13800138000",
                "nickname": "恢复会员",
                "avatar": avatar_srv.lock().unwrap().clone()
            },
            "error": null
        })),
        ("GET", "/files/avatar.png") => MockResponse::bytes(200, "image/png", TINY_PNG.to_vec()),
        ("GET", "/files/missing.png") => {
            MockResponse::bytes(404, "text/plain", b"missing".to_vec())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let expected_data_url = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG));
    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let restarted = BackendClient::with_timeout(
        secrets.clone(),
        Duration::from_secs(5),
        Duration::from_secs(10),
    )
    .unwrap();
    let restored = restarted
        .restore_session_for_subject(server.url(), "13800138000", "1024")
        .await
        .unwrap();
    assert_eq!(
        restored.user.avatar_data_url.as_deref(),
        Some(expected_data_url.as_str())
    );

    *avatar_path.lock().unwrap() = "/files/missing.png".to_owned();
    let restarted_missing =
        BackendClient::with_timeout(secrets, Duration::from_secs(5), Duration::from_secs(10))
            .unwrap();
    let restored_missing = restarted_missing
        .restore_session_for_subject(server.url(), "13800138000", "1024")
        .await
        .unwrap();
    assert_eq!(
        restored_missing.user.avatar.as_deref(),
        Some("/files/missing.png")
    );
    assert!(restored_missing.user.avatar_data_url.is_none());
}

#[test]
fn validate_avatar_bytes_enforces_size_and_magic_whitelist() {
    assert_eq!(validate_avatar_bytes(&[]).unwrap_err().code(), FILE_EMPTY);
    let mut oversized = Vec::with_capacity(MAX_AVATAR_BYTES + 1);
    oversized.extend_from_slice(TINY_PNG);
    oversized.resize(MAX_AVATAR_BYTES + 1, 0);
    assert_eq!(
        validate_avatar_bytes(&oversized).unwrap_err().code(),
        FILE_SIZE_EXCEEDED
    );
    assert_eq!(
        validate_avatar_bytes(b"<svg></svg>").unwrap_err().code(),
        FILE_TYPE_NOT_ALLOWED
    );
    assert_eq!(validate_avatar_bytes(TINY_PNG).unwrap(), "image/png");
    assert_eq!(validate_avatar_bytes(TINY_JPEG).unwrap(), "image/jpeg");
    assert_eq!(validate_avatar_bytes(TINY_GIF).unwrap(), "image/gif");
    assert_eq!(validate_avatar_bytes(TINY_WEBP).unwrap(), "image/webp");
}

#[tokio::test]
async fn refresh_member_user_skips_snapshot_write_when_session_changes_or_logs_out() {
    let (_dir, _secrets, client) = test_client();
    let client = Arc::new(client);

    let pause_for_token = Arc::new(Mutex::new(Option::<String>::None));
    let started_notify = Arc::new(Notify::new());
    let release_barrier = Arc::new(Mutex::new(Option::<Arc<Barrier>>::None));

    let pause_srv = pause_for_token.clone();
    let started_srv = started_notify.clone();
    let release_srv = release_barrier.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            let mobile = req.json_body()["mobile"]
                .as_str()
                .unwrap_or_default()
                .to_owned();
            let (user_id, token) = if mobile == "13800138000" {
                ("1001", "at-session-a")
            } else {
                ("1002", "at-session-b")
            };
            MockResponse::ok_json(login_payload_for_user(user_id, token, future_millis()))
                .with_header(
                    "Set-Cookie",
                    format!("rt_sw={token}; Path=/app-api/member/auth; HttpOnly; Max-Age=86400"),
                )
        }
        ("POST", "/app-api/member/auth/logout") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        ("GET", "/app-api/member/user/get") => {
            let auth = req.header("authorization").unwrap_or_default();
            let should_pause = pause_srv
                .lock()
                .unwrap()
                .as_deref()
                .is_some_and(|target| target == auth);
            if should_pause {
                *pause_srv.lock().unwrap() = None;
                let barrier = release_srv.lock().unwrap().clone().unwrap();
                started_srv.notify_one();
                let (stale_id, stale_mobile, stale_nick) = if auth == "Bearer at-session-a" {
                    ("1001", "13800138000", "旧会话A刷新值")
                } else {
                    ("1002", "13900139000", "旧会话B刷新值")
                };
                return MockResponse::ok_json(json!({
                    "code": 0,
                    "message": "ok",
                    "data": {
                        "id": stale_id,
                        "mobile": stale_mobile,
                        "nickname": stale_nick,
                        "avatar": null
                    },
                    "error": null
                }))
                .with_barrier(barrier);
            }
            let (id, mobile, nick) = if auth == "Bearer at-session-a" {
                ("1001", "13800138000", "会话A")
            } else {
                ("1002", "13900139000", "会话B")
            };
            MockResponse::ok_json(json!({
                "code": 0,
                "message": "ok",
                "data": {
                    "id": id,
                    "mobile": mobile,
                    "nickname": nick,
                    "avatar": null
                },
                "error": null
            }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    // 1. 请求期间切换到新会话，旧响应不得覆盖新会话快照。
    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    assert_eq!(
        client
            .current_snapshot()
            .unwrap()
            .unwrap()
            .user
            .nickname
            .as_deref(),
        Some("会话A")
    );

    let barrier_swap = Arc::new(Barrier::new(2));
    *release_barrier.lock().unwrap() = Some(barrier_swap.clone());
    *pause_for_token.lock().unwrap() = Some("Bearer at-session-a".to_owned());

    let client_task = client.clone();
    let mut refresh_a = tokio::spawn(async move { client_task.refresh_member_user().await });
    wait_or_abort(&mut refresh_a, started_notify.notified(), "member request").await;

    client
        .login(
            server.url(),
            "13900139000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    assert_eq!(
        client
            .current_snapshot()
            .unwrap()
            .unwrap()
            .user
            .nickname
            .as_deref(),
        Some("会话B")
    );

    wait_or_abort(
        &mut refresh_a,
        barrier_swap.wait(),
        "release member response",
    )
    .await;
    let error = join_with_timeout(refresh_a, "member refresh")
        .await
        .unwrap_err();
    assert_eq!(error.code(), SESSION_EXPIRED);
    assert_eq!(
        client
            .current_snapshot()
            .unwrap()
            .unwrap()
            .user
            .nickname
            .as_deref(),
        Some("会话B")
    );
    assert_eq!(client.current_snapshot().unwrap().unwrap().user.id, "1002");

    // 2. 请求期间退出登录，旧响应不得写回快照。
    let barrier_logout = Arc::new(Barrier::new(2));
    *release_barrier.lock().unwrap() = Some(barrier_logout.clone());
    *pause_for_token.lock().unwrap() = Some("Bearer at-session-b".to_owned());

    let client_task = client.clone();
    let mut refresh_b = tokio::spawn(async move { client_task.refresh_member_user().await });
    wait_or_abort(&mut refresh_b, started_notify.notified(), "member request").await;

    client.logout().await.unwrap();
    assert!(client.current_snapshot().unwrap().is_none());

    wait_or_abort(
        &mut refresh_b,
        barrier_logout.wait(),
        "release member response",
    )
    .await;
    let error = join_with_timeout(refresh_b, "member refresh")
        .await
        .unwrap_err();
    assert_eq!(error.code(), SESSION_EXPIRED);
    assert!(client.current_snapshot().unwrap().is_none());
}

#[test]
fn maps_file_device_and_resource_not_found_business_errors() {
    let cases = [
        (1_001_003_002, FILE_EMPTY),
        (1_001_003_003, FILE_TYPE_NOT_ALLOWED),
        (1_001_003_004, FILE_SIZE_EXCEEDED),
        (1_002_003_012, PERMISSION_DENIED),
        (1_002_008_010, NOT_FOUND),
        (1_002_008_020, NOT_FOUND),
    ];
    for (server_code, expected) in cases {
        let error = map_business_error(server_code);
        assert_eq!(error.code(), expected, "code={server_code}");
        assert_eq!(
            error.params().get("serverCode").map(String::as_str),
            Some(server_code.to_string().as_str())
        );
        assert!(!error.params().contains_key("serverMessage"));
    }
}

#[tokio::test]
async fn request_multipart_json_uploads_file_and_retries_after_token_refresh() {
    let (_dir, _secrets, client) = test_client();
    let png_bytes: Vec<u8> = vec![0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x01];

    // 未登录直接返回 SESSION_EXPIRED；非法表单元信息返回 INPUT_INVALID。
    let unauth = client
        .request_multipart_json::<String>(
            "/infra/file/avatar-upload",
            "file",
            "avatar.png",
            "image/png",
            png_bytes.clone(),
        )
        .await
        .unwrap_err();
    assert_eq!(unauth.code(), SESSION_EXPIRED);

    for (field, filename, mime, expected_path) in [
        ("", "avatar.png", "image/png", "fieldName"),
        ("file", "", "image/png", "filename"),
        ("file", ".", "image/png", "filename"),
        ("file", "..", "image/png", "filename"),
        ("file", "../avatar.png", "image/png", "filename"),
        ("file", "dir\\avatar.png", "image/png", "filename"),
        ("file", "bad\nname.png", "image/png", "filename"),
        ("file", "bad\0name.png", "image/png", "filename"),
        ("file", "my\"photo.png", "image/png", "filename"),
        ("file", "a;b.png", "image/png", "filename"),
        (
            "file",
            "Screenshot 2026-12-11 09:21:00.png",
            "image/png",
            "filename",
        ),
        ("file", "avatar.png", "not a mime type", "contentType"),
    ] {
        let invalid = client
            .request_multipart_json::<String>(
                "/infra/file/avatar-upload",
                field,
                filename,
                mime,
                png_bytes.clone(),
            )
            .await
            .unwrap_err();
        assert_eq!(invalid.code(), deskbase_framework::error::INPUT_INVALID);
        assert_eq!(
            invalid.params().get("path").map(String::as_str),
            Some(expected_path)
        );
    }

    let upload_calls = Arc::new(AtomicUsize::new(0));
    let upload_calls_srv = upload_calls.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-expired", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-upload; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => MockResponse::ok_json(member_user_payload("13800138000")),
        ("POST", "/app-api/member/auth/refresh-token") => {
            MockResponse::ok_json(login_payload("at-fresh", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-upload-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("POST", "/app-api/infra/file/avatar-upload") => {
            let attempt = upload_calls_srv.fetch_add(1, Ordering::SeqCst);
            if attempt == 0 {
                assert_eq!(req.header("authorization"), Some("Bearer at-expired"));
                MockResponse::status_json(
                    401,
                    json!({ "code": 401, "message": "token expired", "data": null }),
                )
            } else {
                assert_eq!(req.header("authorization"), Some("Bearer at-fresh"));
                MockResponse::ok_json(json!({
                    "code": 0,
                    "message": "ok",
                    "data": "http://127.0.0.1:48281/admin-api/infra/file/10/get/usage/avatar/avatar.png"
                }))
            }
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let url = client
        .request_multipart_json::<String>(
            "/infra/file/avatar-upload",
            "file",
            "avatar.png",
            "image/png",
            png_bytes.clone(),
        )
        .await
        .unwrap();
    assert_eq!(
        url,
        "http://127.0.0.1:48281/admin-api/infra/file/10/get/usage/avatar/avatar.png"
    );

    let uploads: Vec<_> = server
        .requests()
        .into_iter()
        .filter(|req| req.path == "/app-api/infra/file/avatar-upload")
        .collect();
    assert_eq!(uploads.len(), 2);
    for upload in uploads {
        let content_type = upload.header("content-type").unwrap();
        assert!(
            content_type.starts_with("multipart/form-data; boundary="),
            "{content_type}"
        );
        assert!(upload.body.contains("name=\"file\""));
        assert!(upload.body.contains("filename=\"avatar.png\""));
        assert!(upload.body.contains("image/png"));
        assert!(
            upload
                .body_bytes
                .windows(png_bytes.len())
                .any(|window| window == png_bytes.as_slice()),
            "multipart body should contain raw PNG bytes"
        );
    }
}

#[tokio::test]
async fn avatar_fetch_blocks_cross_origin_loopback_probe() {
    let (_dir, _secrets, client) = test_client();
    let internal_hits = Arc::new(AtomicUsize::new(0));
    let internal_hits_srv = internal_hits.clone();
    let internal_server = MockServer::start(move |_| {
        internal_hits_srv.fetch_add(1, Ordering::SeqCst);
        MockResponse::bytes(200, "image/png", TINY_PNG.to_vec())
    })
    .await;

    let internal_avatar_url = format!("{}/internal/secret.png", internal_server.url());
    for server_origin in ["https://api.example.com", "http://127.0.0.1:1"] {
        let server_url = ServerUrl::parse(server_origin).unwrap();
        let data_url = client
            .fetch_avatar_data_url(Some(&internal_avatar_url), &server_url)
            .await;
        assert!(data_url.is_none());
    }

    let https_origin = ServerUrl::parse("https://api.example.com").unwrap();
    let localhost_url = internal_avatar_url.replace("http://127.0.0.1:", "http://localhost:");
    let localhost_result = client
        .fetch_avatar_data_url(Some(&localhost_url), &https_origin)
        .await;
    assert!(localhost_result.is_none());

    for ipv6_local in [
        "http://[::1]:8080/internal/secret.png",
        "http://[::ffff:127.0.0.1]:8080/internal/secret.png",
        "http://169.254.169.254/latest/meta-data/avatar.png",
        "https://[::1]:8080/internal/secret.png",
        "https://[::ffff:127.0.0.1]:8080/internal/secret.png",
        "https://169.254.169.254/latest/meta-data/avatar.png",
    ] {
        assert!(
            client
                .fetch_avatar_data_url(Some(ipv6_local), &https_origin)
                .await
                .is_none()
        );
    }

    assert_eq!(
        internal_hits.load(Ordering::SeqCst),
        0,
        "跨源本地回环地址不应被头像下载器探测"
    );
}

#[tokio::test]
async fn avatar_fetch_blocks_redirect_into_loopback_target() {
    let (_dir, _secrets, client) = test_client();
    let internal_hits = Arc::new(AtomicUsize::new(0));
    let internal_hits_srv = internal_hits.clone();
    let internal_server = MockServer::start(move |_| {
        internal_hits_srv.fetch_add(1, Ordering::SeqCst);
        MockResponse::bytes(200, "image/png", TINY_PNG.to_vec())
    })
    .await;

    let redirect_target = format!("{}/internal/secret.png", internal_server.url());
    let api_server = MockServer::start(move |req| match req.path.as_str() {
        "/files/redirect-avatar.png" => MockResponse::bytes(302, "text/plain", Vec::new())
            .with_header("Location", redirect_target.clone()),
        _ => MockResponse::bytes(404, "text/plain", b"not found".to_vec()),
    })
    .await;

    let api_origin = ServerUrl::parse(api_server.url()).unwrap();
    let data_url = client
        .fetch_avatar_data_url(Some("/files/redirect-avatar.png"), &api_origin)
        .await;

    assert_eq!(
        internal_hits.load(Ordering::SeqCst),
        0,
        "头像下载器不应盲目跟随 302 重定向进入其他本机端口"
    );
    assert!(data_url.is_none());
}

#[tokio::test]
async fn avatar_fetch_rejects_url_with_embedded_credentials() {
    let (_dir, _secrets, client) = test_client();
    let hits = Arc::new(AtomicUsize::new(0));
    let hits_srv = hits.clone();
    let server = MockServer::start(move |_| {
        hits_srv.fetch_add(1, Ordering::SeqCst);
        MockResponse::bytes(200, "image/png", TINY_PNG.to_vec())
    })
    .await;

    let server_origin = ServerUrl::parse(server.url()).unwrap();
    let host_port = server.url().trim_start_matches("http://");
    for url_with_creds in [
        format!("http://alice:s3cr3t@{host_port}/avatar.png"),
        format!("http://alice@{host_port}/avatar.png"),
        format!("http://:s3cr3t@{host_port}/avatar.png"),
        format!("http://@{host_port}/avatar.png"),
    ] {
        let data_url = client
            .fetch_avatar_data_url(Some(&url_with_creds), &server_origin)
            .await;
        assert!(data_url.is_none());
    }

    assert_eq!(
        hits.load(Ordering::SeqCst),
        0,
        "头像地址携带 userinfo 时不应发出请求或 Basic 凭据"
    );
}

#[tokio::test]
async fn avatar_fetch_allows_same_origin_loopback_and_sends_configured_user_agent() {
    let dir = TempDir::new().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let client = BackendClient::with_identity(secrets, "Example App", "1.2.3").unwrap();
    let server = MockServer::start(|req| match req.path.as_str() {
        "/admin-api/infra/file/10/get/avatar.png" => {
            MockResponse::bytes(200, "image/png", TINY_PNG.to_vec())
        }
        _ => MockResponse::bytes(404, "text/plain", b"not found".to_vec()),
    })
    .await;

    let server_origin = ServerUrl::parse(server.url()).unwrap();
    let full_url = format!("{}/admin-api/infra/file/10/get/avatar.png", server.url());
    let data_url = client
        .fetch_avatar_data_url(Some(&full_url), &server_origin)
        .await;
    let expected_data_url = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG));
    assert_eq!(data_url.as_deref(), Some(expected_data_url.as_str()));

    let expected_ua = build_user_agent("Example App", "1.2.3");
    let requests = server.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].header("user-agent"), Some(expected_ua.as_str()));
    assert!(requests[0].header("authorization").is_none());
}

#[tokio::test]
async fn avatar_fetch_rejects_http_cross_origin_when_server_is_https() {
    let (_dir, _secrets, client) = test_client();
    let https_origin = ServerUrl::parse("https://api.example.com").unwrap();
    // 使用纯公网 IP 字面量但协议从 https 降级为 http，必须在发请求前被拦截。
    let downgraded = client
        .fetch_avatar_data_url(Some("http://1.1.1.1/avatar.png"), &https_origin)
        .await;
    assert!(downgraded.is_none());

    // 即使是同主机但从 https 降级为 http 也必须拒绝。
    let same_host_downgraded = client
        .fetch_avatar_data_url(Some("http://api.example.com/avatar.png"), &https_origin)
        .await;
    assert!(same_host_downgraded.is_none());
}

#[test]
fn avatar_public_unicast_filter_covers_all_disallowed_and_allowed_ranges() {
    use std::net::{IpAddr, SocketAddr};

    use crate::avatar::{filter_public_unicast_addrs, is_public_unicast_ip};

    let blocked = [
        // 环回
        "127.0.0.1",
        "127.255.255.254",
        "::1",
        "::ffff:127.0.0.1",
        // 私网 RFC1918
        "10.0.0.1",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.1",
        "::ffff:10.0.0.1",
        "::ffff:172.16.0.1",
        "::ffff:192.168.1.1",
        // 链路本地与云元数据
        "169.254.0.1",
        "169.254.169.254",
        "::ffff:169.254.169.254",
        "fe80::1",
        "febf::1",
        // CGNAT 100.64.0.0/10
        "100.64.0.1",
        "100.127.255.254",
        "::ffff:100.64.0.1",
        // 未指定与本网络 0.0.0.0/8
        "0.0.0.0",
        "0.1.2.3",
        "::",
        "::ffff:0.0.0.0",
        // 组播
        "224.0.0.1",
        "239.255.255.255",
        "ff02::1",
        "::ffff:224.0.0.1",
        // 广播与保留 240.0.0.0/4
        "255.255.255.255",
        "240.0.0.1",
        "::ffff:255.255.255.255",
        // 文档与基准测试网段
        "192.0.2.1",
        "198.51.100.1",
        "203.0.113.1",
        "198.18.0.1",
        "198.19.255.254",
        "192.0.0.1",
        "2001:db8::1",
        "3fff::1",
        "2001:2::1",
        // IPv6 唯一本地 fc00::/7 与非全球单播
        "fc00::1",
        "fd12:3456:789a::1",
        "100::1",
        "64:ff9b::1",
        "fec0::1",
    ];
    for raw in blocked {
        let ip: IpAddr = raw.parse().unwrap();
        assert!(!is_public_unicast_ip(ip), "应拦截非公网单播地址 {raw}");
    }

    let allowed = [
        "1.1.1.1",
        "8.8.8.8",
        "93.184.216.34",
        "100.63.255.254",
        "100.128.0.1",
        "172.15.255.254",
        "172.32.0.1",
        "198.17.255.254",
        "198.20.0.1",
        "::ffff:8.8.8.8",
        "2606:4700:4700::1111",
        "2400:3200::1",
        "2001:4860:4860::8888",
    ];
    for raw in allowed {
        let ip: IpAddr = raw.parse().unwrap();
        assert!(is_public_unicast_ip(ip), "应放行公网单播地址 {raw}");
    }

    let mixed = [
        SocketAddr::new("127.0.0.1".parse().unwrap(), 443),
        SocketAddr::new("169.254.169.254".parse().unwrap(), 443),
        SocketAddr::new("8.8.8.8".parse().unwrap(), 443),
        SocketAddr::new("fc00::1".parse().unwrap(), 443),
        SocketAddr::new("2606:4700:4700::1111".parse().unwrap(), 443),
    ];
    let filtered = filter_public_unicast_addrs(mixed);
    assert_eq!(
        filtered,
        vec![
            SocketAddr::new("8.8.8.8".parse().unwrap(), 443),
            SocketAddr::new("2606:4700:4700::1111".parse().unwrap(), 443),
        ]
    );

    let all_private = [
        SocketAddr::new("127.0.0.1".parse().unwrap(), 443),
        SocketAddr::new("10.0.0.1".parse().unwrap(), 443),
        SocketAddr::new("::ffff:192.168.1.1".parse().unwrap(), 443),
    ];
    assert!(filter_public_unicast_addrs(all_private).is_empty());
}

#[test]
fn protection_rate_limit_1008021_maps_to_rate_limited() {
    let error = map_business_error(1_008_021);
    assert_eq!(
        error.code(),
        RATE_LIMITED,
        "后端 @rate_limit 业务码 1008021 应映射为 backend.server.rate_limited"
    );
}

#[tokio::test]
async fn user_disabled_1004005_does_not_issue_redundant_refresh_request() {
    let (_dir, secrets, client) = test_client();
    let refresh_hits = Arc::new(AtomicUsize::new(0));
    let refresh_hits_srv = refresh_hits.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-active", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            refresh_hits_srv.fetch_add(1, Ordering::SeqCst);
            MockResponse::ok_json(json!({
                "code": 1_004_005,
                "message": "账号已禁用",
                "data": null
            }))
        }
        ("GET", "/app-api/system/announcement/page")
        | ("POST", "/app-api/infra/file/avatar-upload") => MockResponse::ok_json(json!({
            "code": 1_004_005,
            "message": "账号已禁用",
            "data": null
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let key = refresh_secret_key(server.url(), "13800138000");
    let err = client
        .request_json::<(), Value>(reqwest::Method::GET, "/system/announcement/page", None)
        .await
        .unwrap_err();
    assert_eq!(err.code(), USER_DISABLED);
    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
    assert_eq!(
        refresh_hits.load(Ordering::SeqCst),
        0,
        "账号已禁用（1004005）不应再触发多余的刷新令牌请求"
    );

    // multipart 上传同样在收到 1004005 时直接清会话与刷新 Cookie，不触发续期。
    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let upload_err = client
        .request_multipart_json::<String>(
            "/infra/file/avatar-upload",
            "file",
            "avatar.png",
            "image/png",
            TINY_PNG.to_vec(),
        )
        .await
        .unwrap_err();
    assert_eq!(upload_err.code(), USER_DISABLED);
    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
    assert_eq!(refresh_hits.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn http_refresh_retries_only_unexecuted_attempts_and_keeps_unknown_results() {
    for expected in [RATE_LIMITED, crate::SERVER_ERROR, crate::NETWORK_TIMEOUT] {
        check_http_refresh_result(expected).await;
    }
}

async fn check_http_refresh_result(expected: deskbase_framework::error::ErrorCode) {
    let dir = TempDir::new().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let client = BackendClient::with_timeout(
        secrets.clone(),
        Duration::from_secs(2),
        Duration::from_secs(1),
    )
    .unwrap();
    let notices = Arc::new(Mutex::new(Vec::<SessionExpiredNotice>::new()));
    let notices_cb = notices.clone();
    client
        .on_session_expired(Arc::new(move |notice| {
            notices_cb.lock().unwrap().push(notice);
        }))
        .unwrap();

    let refresh_attempt = Arc::new(AtomicUsize::new(0));
    let refresh_attempt_srv = refresh_attempt.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-old", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            match refresh_attempt_srv.fetch_add(1, Ordering::SeqCst) {
                0 if expected == RATE_LIMITED => MockResponse::status_json(429, json!({})),
                0 if expected == crate::SERVER_ERROR => MockResponse::status_json(503, json!({})),
                0 => MockResponse::ok_json(login_payload("at-slow", future_millis()))
                    .with_delay(Duration::from_secs(2)),
                _ => MockResponse::ok_json(login_payload("at-fresh", future_millis())).with_header(
                    "Set-Cookie",
                    "member_rt=rt-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                ),
            }
        }
        ("GET", "/app-api/member/demo/ping") => match req.header("authorization") {
            Some("Bearer at-old") => MockResponse::ok_json(json!({
                "code": 1_004_003,
                "message": "访问令牌已过期",
                "data": null
            })),
            Some("Bearer at-fresh") => MockResponse::ok_json(json!({
                "code": 0,
                "message": "ok",
                "data": { "pong": true }
            })),
            _ => MockResponse::status_json(401, json!({})),
        },
        ("POST", "/app-api/member/auth/logout") => MockResponse::status_json(401, json!({})),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let key = refresh_secret_key(server.url(), "13800138000");

    let request = || client.request_json::<(), Value>(Method::GET, "/member/demo/ping", None);
    assert_eq!(request().await.unwrap_err().code(), expected);
    assert!(client.current_snapshot().unwrap().is_some());
    assert!(secrets.get(&key).is_ok());
    assert!(client.last_expired_notice().unwrap().is_none());
    assert!(notices.lock().unwrap().is_empty());

    if expected != RATE_LIMITED {
        // 503 与读取超时都无法排除服务器已消费旧凭据。补拉、主动续期和登出不得再轮换。
        assert_eq!(request().await.unwrap_err().code(), expected);
        assert_eq!(
            client.refresh_access_token().await.unwrap_err().code(),
            expected
        );
        assert_eq!(client.current_snapshot().unwrap().unwrap().refresh_count, 0);
        client.logout().await.unwrap();
        assert_eq!(refresh_attempt.load(Ordering::SeqCst), 1);
        assert!(notices.lock().unwrap().is_empty());
        return;
    }

    let recovered = request().await.unwrap();
    assert_eq!(recovered["pong"], true);
    let snapshot = client.current_snapshot().unwrap().unwrap();
    assert_eq!(snapshot.refresh_count, 1);
    assert_eq!(
        decode_cookie(&secrets.get(&key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-2"
    );
    assert_eq!(refresh_attempt.load(Ordering::SeqCst), 2);
}

#[derive(Clone, Default)]
struct FaultyCredentials {
    inner: Arc<MemoryCredentials>,
    fail_get: Arc<AtomicBool>,
    fail_delete: Arc<AtomicBool>,
    get_calls: Arc<AtomicUsize>,
    delete_calls: Arc<AtomicUsize>,
}

impl CredentialBackend for FaultyCredentials {
    fn get(&self, account: &str) -> Result<SecretString, CredentialError> {
        self.get_calls.fetch_add(1, Ordering::SeqCst);
        if self.fail_get.load(Ordering::SeqCst) {
            return Err(CredentialError::Unavailable);
        }
        self.inner.get(account)
    }

    fn set(&self, account: &str, value: &SecretString) -> Result<(), CredentialError> {
        self.inner.set(account, value)
    }

    fn delete(&self, account: &str) -> Result<(), CredentialError> {
        self.delete_calls.fetch_add(1, Ordering::SeqCst);
        if self.fail_delete.load(Ordering::SeqCst) {
            return Err(CredentialError::Unavailable);
        }
        self.inner.delete(account)
    }
}

fn test_client_with_faulty_secrets() -> (
    TempDir,
    FaultyCredentials,
    Arc<BackendSecrets>,
    BackendClient,
) {
    let dir = TempDir::new().unwrap();
    let backend = FaultyCredentials::default();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), backend.clone())
            .unwrap()
            .boxed(),
    );
    let client = BackendClient::with_timeout(
        secrets.clone(),
        Duration::from_secs(5),
        Duration::from_secs(10),
    )
    .unwrap();
    (dir, backend, secrets, client)
}

#[tokio::test]
async fn non_loopback_http_rejected_across_login_restore_and_password_policy() {
    let (_dir, backend, _secrets, client) = test_client_with_faulty_secrets();
    for url in [
        "http://example.com:48281",
        "http://192.168.1.20:48281",
        "http://0.0.0.0:48281",
    ] {
        assert_eq!(
            client.password_policy(url).await.unwrap_err().code(),
            URL_INVALID
        );
        assert_eq!(
            client
                .login(url, "13800138000", &SecretString::from("pass"), None)
                .await
                .unwrap_err()
                .code(),
            URL_INVALID
        );
        assert_eq!(
            client
                .restore_session_for_subject(url, "13800138000", "1024")
                .await
                .unwrap_err()
                .code(),
            URL_INVALID
        );
    }
    assert_eq!(backend.get_calls.load(Ordering::SeqCst), 0);
}

#[tokio::test]
async fn password_policy_only_treats_explicit_endpoint_404_as_none() {
    let (_dir, _secrets, client) = test_client();

    let http_404_envelope = MockServer::start(|_| {
        MockResponse::status_json(
            404,
            json!({ "code": 404, "message": "not found", "data": null }),
        )
    })
    .await;
    assert_eq!(
        client
            .password_policy(http_404_envelope.url())
            .await
            .unwrap(),
        None
    );

    let biz_not_found_200 = MockServer::start(|_| {
        MockResponse::ok_json(json!({
            "code": 1_002_008_010,
            "message": "record missing",
            "data": null
        }))
    })
    .await;
    assert_eq!(
        client
            .password_policy(biz_not_found_200.url())
            .await
            .unwrap_err()
            .code(),
        NOT_FOUND
    );

    let biz_404_in_200 = MockServer::start(|_| {
        MockResponse::ok_json(json!({
            "code": 404,
            "message": "business not found",
            "data": null
        }))
    })
    .await;
    assert_eq!(
        client
            .password_policy(biz_404_in_200.url())
            .await
            .unwrap_err()
            .code(),
        NOT_FOUND
    );

    let biz_not_found_404 = MockServer::start(|_| {
        MockResponse::status_json(
            404,
            json!({ "code": 1_002_008_010, "message": "record missing", "data": null }),
        )
    })
    .await;
    assert_eq!(
        client
            .password_policy(biz_not_found_404.url())
            .await
            .unwrap_err()
            .code(),
        NOT_FOUND
    );
}

#[tokio::test]
async fn login_rejects_missing_or_cleared_refresh_cookie_while_refresh_allows_non_rotation() {
    for cookie_header in [
        None,
        Some("member_rt=dead; Path=/app-api/member/auth; Max-Age=0"),
        Some("member_rt=wrong; Path=/other/path; Max-Age=86400"),
    ] {
        let (_dir, secrets, client) = test_client();
        let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
            ("POST", "/app-api/member/auth/login") => {
                let mut resp = MockResponse::ok_json(login_payload("at-no-rt", future_millis()));
                if let Some(header) = cookie_header {
                    resp = resp.with_header("Set-Cookie", header);
                }
                resp
            }
            ("GET", "/app-api/member/user/get") => {
                MockResponse::ok_json(member_user_payload("13800138000"))
            }
            _ => MockResponse::status_json(404, json!({})),
        })
        .await;

        let err = client
            .login(
                server.url(),
                "13800138000",
                &SecretString::from("pass"),
                None,
            )
            .await
            .unwrap_err();
        assert_eq!(err.code(), PROTOCOL_INVALID);
        assert!(client.current_snapshot().unwrap().is_none());
        let key = refresh_secret_key(server.url(), "13800138000");
        assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
        assert!(
            !server
                .requests()
                .iter()
                .any(|req| req.path == "/app-api/member/user/get")
        );
    }

    // 续期接口不轮换刷新 Cookie 时仍应放行并保留原刷新令牌。
    let (_dir, secrets, client) = test_client();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-keep; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            MockResponse::ok_json(login_payload("at-2", future_millis()))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    client.refresh_access_token().await.unwrap();
    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(
        decode_cookie(&secrets.get(&key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-keep"
    );
}

#[tokio::test]
async fn subject_mismatch_blocks_login_restore_refresh_and_user_refresh() {
    // 1. 登录响应主体与会员资料主体不一致：不得写凭据或发布会话。
    let (_dir1, secrets1, client1) = test_client();
    let login_mismatch = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload_for_user("1001", "at-1", future_millis()))
                .with_header(
                    "Set-Cookie",
                    "member_rt=rt-1001; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                )
        }
        ("GET", "/app-api/member/user/get") => MockResponse::ok_json(json!({
            "code": 0,
            "message": "ok",
            "data": { "id": "2002", "mobile": "13800138000", "nickname": "Wrong" }
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;
    let err1 = client1
        .login(
            login_mismatch.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap_err();
    assert_eq!(err1.code(), PROTOCOL_INVALID);
    assert!(client1.current_snapshot().unwrap().is_none());
    assert_eq!(
        secrets1
            .get(&refresh_secret_key(login_mismatch.url(), "13800138000"))
            .unwrap_err()
            .code(),
        SECRET_NOT_FOUND
    );

    // 2. 会话恢复响应主体不一致：不得落盘新轮换 Cookie，也不得发布会话。
    let (_dir2, secrets2, client2) = test_client();
    let restore_mismatch =
        MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
            ("POST", "/app-api/member/auth/refresh-token") => {
                MockResponse::ok_json(login_payload_for_user("1001", "at-r", future_millis()))
                    .with_header(
                        "Set-Cookie",
                        "member_rt=rt-hijacked; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                    )
            }
            ("GET", "/app-api/member/user/get") => MockResponse::ok_json(json!({
                "code": 0,
                "message": "ok",
                "data": { "id": "2002", "mobile": "13800138000", "nickname": "Hijacked" }
            })),
            _ => MockResponse::status_json(404, json!({})),
        })
        .await;
    let restore_key = refresh_secret_key(restore_mismatch.url(), "13800138000");
    let original_encoded = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-original"),
        },
        &RefreshCookieOwner {
            server_url: restore_mismatch.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1001".to_owned(),
        },
    )
    .unwrap();
    secrets2.set(&restore_key, &original_encoded).unwrap();
    let err2 = client2
        .restore_session_for_subject(restore_mismatch.url(), "13800138000", "1001")
        .await
        .unwrap_err();
    assert_eq!(err2.code(), PROTOCOL_INVALID);
    assert!(client2.current_snapshot().unwrap().is_none());
    assert_eq!(
        decode_cookie(&secrets2.get(&restore_key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-original"
    );

    // 3. 热续期与资料刷新主体不一致：不得轮换凭据，也不得覆盖会话快照。
    let (_dir3, secrets3, client3) = test_client();
    let profile_calls = Arc::new(AtomicUsize::new(0));
    let profile_calls_srv = profile_calls.clone();
    let hot_mismatch =
        MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
            ("POST", "/app-api/member/auth/login") => {
                MockResponse::ok_json(login_payload_for_user("1001", "at-1001", future_millis()))
                    .with_header(
                        "Set-Cookie",
                        "member_rt=rt-1001; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                    )
            }
            ("POST", "/app-api/member/auth/refresh-token") => {
                MockResponse::ok_json(login_payload_for_user("2002", "at-2002", future_millis()))
                    .with_header(
                        "Set-Cookie",
                        "member_rt=rt-2002; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                    )
            }
            ("GET", "/app-api/member/user/get") => {
                let call = profile_calls_srv.fetch_add(1, Ordering::SeqCst);
                let id = if call == 0 { "1001" } else { "2002" };
                MockResponse::ok_json(json!({
                    "code": 0,
                    "message": "ok",
                    "data": { "id": id, "mobile": "13800138000", "nickname": format!("User-{id}") }
                }))
            }
            _ => MockResponse::status_json(404, json!({})),
        })
        .await;
    client3
        .login(
            hot_mismatch.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let hot_key = refresh_secret_key(hot_mismatch.url(), "13800138000");

    assert_eq!(
        client3.refresh_access_token().await.unwrap_err().code(),
        PROTOCOL_INVALID
    );
    assert_eq!(
        decode_cookie(&secrets3.get(&hot_key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-1001"
    );
    assert_eq!(
        client3.current_snapshot().unwrap().unwrap().refresh_count,
        0
    );

    assert_eq!(
        client3.refresh_member_user().await.unwrap_err().code(),
        PROTOCOL_INVALID
    );
    assert_eq!(client3.current_snapshot().unwrap().unwrap().user.id, "1001");
}

#[tokio::test]
async fn unpublished_login_is_not_visible_to_concurrent_requests_or_refresh() {
    let (_dir, _secrets, client) = test_client();
    let client = Arc::new(client);
    let started = Arc::new(Notify::new());
    let release = Arc::new(Barrier::new(2));

    let started_srv = started.clone();
    let release_srv = release.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-pending", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-pending; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            started_srv.notify_one();
            MockResponse::ok_json(member_user_payload("13800138000"))
                .with_barrier(release_srv.clone())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let login_client = client.clone();
    let login_url = server.url().to_owned();
    let login_task = tokio::spawn(async move {
        login_client
            .login(&login_url, "13800138000", &SecretString::from("pass"), None)
            .await
    });
    started.notified().await;

    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(
        client
            .request_json::<(), Value>(Method::GET, "/member/demo/ping", None)
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        client.refresh_access_token().await.unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert!(
        !server
            .requests()
            .iter()
            .any(|req| req.path == "/app-api/member/demo/ping"
                || req.path == "/app-api/member/auth/refresh-token")
    );

    release.wait().await;
    let snapshot = login_task.await.unwrap().unwrap();
    assert_eq!(snapshot.session_id, "1");
}

#[tokio::test]
async fn stale_session_expiry_does_not_clear_relogged_same_user_session_or_secret() {
    let (_dir, secrets, client) = test_client();
    let client = Arc::new(client);
    let notices = Arc::new(Mutex::new(Vec::<SessionExpiredNotice>::new()));
    let notices_cb = notices.clone();
    client
        .on_session_expired(Arc::new(move |notice| {
            notices_cb.lock().unwrap().push(notice);
        }))
        .unwrap();

    let login_count = Arc::new(AtomicUsize::new(0));
    let started = Arc::new(Notify::new());
    let release = Arc::new(Barrier::new(2));

    let login_count_srv = login_count.clone();
    let started_srv = started.clone();
    let release_srv = release.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            let n = login_count_srv.fetch_add(1, Ordering::SeqCst) + 1;
            MockResponse::ok_json(login_payload(&format!("at-s{n}"), future_millis())).with_header(
                "Set-Cookie",
                format!("member_rt=rt-s{n}; Path=/app-api/member/auth; HttpOnly; Max-Age=86400"),
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/slow") => {
            started_srv.notify_one();
            MockResponse::ok_json(json!({
                "code": 1_004_005,
                "message": "disabled",
                "data": null
            }))
            .with_barrier(release_srv.clone())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let session_1 = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    assert_eq!(session_1.session_id, "1");

    let req_client = client.clone();
    let stale_req = tokio::spawn(async move {
        req_client
            .request_json::<(), Value>(Method::GET, "/member/demo/slow", None)
            .await
    });
    started.notified().await;

    let session_2 = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    assert_eq!(session_2.session_id, "2");

    release.wait().await;
    assert_eq!(stale_req.await.unwrap().unwrap_err().code(), USER_DISABLED);

    let active = client.current_snapshot().unwrap().unwrap();
    assert_eq!(active.session_id, "2");
    assert!(client.last_expired_notice().unwrap().is_none());
    assert!(notices.lock().unwrap().is_empty());
    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(
        decode_cookie(&secrets.get(&key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-s2"
    );
}

#[tokio::test]
async fn logout_cleans_remembered_secret_and_surfaces_storage_delete_failure() {
    let (_dir, backend, secrets, client) = test_client_with_faulty_secrets();
    let remembered_url = "https://remembered.example";
    let remembered_key = refresh_secret_key(remembered_url, "13800138000");
    let encoded = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-remembered"),
        },
        &RefreshCookieOwner {
            server_url: remembered_url.to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&remembered_key, &encoded).unwrap();
    let remembered_unverified = RememberedConnection {
        server_url: remembered_url,
        mobile: "13800138000",
        user_id: None,
    };

    // 1. 无活动内存会话且主体不可核验时，不发起远端连接，仅按记住的连接清理刷新令牌；已缺失时幂等成功。
    client
        .logout_with_fallback(Some(remembered_unverified))
        .await
        .unwrap();
    assert_eq!(
        secrets.get(&remembered_key).unwrap_err().code(),
        SECRET_NOT_FOUND
    );
    client
        .logout_with_fallback(Some(remembered_unverified))
        .await
        .unwrap();

    // 2. 删除底层故障不得被静默吞掉。
    secrets.set(&remembered_key, &encoded).unwrap();
    backend.fail_delete.store(true, Ordering::SeqCst);
    assert_eq!(
        client
            .logout_with_fallback(Some(remembered_unverified))
            .await
            .unwrap_err()
            .code(),
        SECRET_UNAVAILABLE
    );
    backend.fail_delete.store(false, Ordering::SeqCst);
    secrets.delete(&remembered_key).unwrap();

    // 3. 活动会话的凭据损坏或读取失败时，仍独立执行本地删除并传播删除故障。
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/logout") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let active_key = refresh_secret_key(server.url(), "13800138000");
    secrets
        .set(&active_key, &SecretString::from("corrupt-not-json"))
        .unwrap();
    client.logout().await.unwrap();
    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(
        secrets.get(&active_key).unwrap_err().code(),
        SECRET_NOT_FOUND
    );

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    backend.fail_get.store(true, Ordering::SeqCst);
    backend.fail_delete.store(true, Ordering::SeqCst);
    assert_eq!(
        client.logout().await.unwrap_err().code(),
        SECRET_UNAVAILABLE
    );
    assert!(client.current_snapshot().unwrap().is_none());
}

#[tokio::test]
async fn envelope_requires_explicit_data_and_message_fields() {
    let (_dir, _secrets, client) = test_client();
    let server = MockServer::start(|req| match req.path.as_str() {
        "/app-api/member/auth/login" => {
            MockResponse::ok_json(login_payload("at-env", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-env; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        "/app-api/member/user/get" => MockResponse::ok_json(member_user_payload("13800138000")),
        "/app-api/member/demo/missing-data" => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok" }))
        }
        "/app-api/member/demo/null-data" => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": null }))
        }
        "/app-api/member/demo/missing-message" => {
            MockResponse::ok_json(json!({ "code": 0, "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    assert_eq!(
        client
            .request_json::<(), Value>(Method::GET, "/member/demo/missing-data", None)
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert_eq!(
        client
            .request_json::<(), Option<Value>>(Method::GET, "/member/demo/missing-data", None)
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert_eq!(
        client
            .request_json::<(), Option<Value>>(Method::GET, "/member/demo/null-data", None)
            .await
            .unwrap(),
        None
    );
    assert_eq!(
        client
            .request_json::<(), PasswordPolicy>(Method::GET, "/member/demo/null-data", None)
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert_eq!(
        client
            .request_json::<(), bool>(Method::GET, "/member/demo/missing-message", None)
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
}

#[tokio::test]
async fn session_bound_requests_reject_switched_and_relogged_sessions() {
    for invalid in ["", "   ", "0", "-1", "abc", "1a"] {
        let err = BackendClient::parse_session_id(invalid).unwrap_err();
        assert_eq!(err.code(), INPUT_INVALID);
        assert_eq!(
            err.params().get("path").map(String::as_str),
            Some("sessionId")
        );
    }
    assert_eq!(BackendClient::parse_session_id(" 42 ").unwrap(), 42);

    let (_dir, _secrets, client) = test_client();
    let business_hits = Arc::new(AtomicUsize::new(0));
    let business_hits_srv = business_hits.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/ping") | ("POST", "/app-api/infra/file/avatar-upload") => {
            business_hits_srv.fetch_add(1, Ordering::SeqCst);
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let session_1 = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let old_id = BackendClient::parse_session_id(&session_1.session_id).unwrap();
    let ended = client.session_end(old_id).unwrap();
    let session_2 = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    assert!(ended.has_changed().is_err());
    assert!(client.session_end(old_id).is_err());
    assert_eq!(session_1.session_id, "1");
    assert_eq!(session_2.session_id, "2");

    assert_eq!(
        client.require_session(old_id).unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        client
            .verify_session_user(old_id, "1024")
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        client
            .request_json_for_session::<(), bool>(old_id, Method::GET, "/member/demo/ping", None)
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        client
            .request_multipart_json_for_session::<bool>(
                old_id,
                "/infra/file/avatar-upload",
                "file",
                "avatar.png",
                "image/png",
                TINY_PNG.to_vec(),
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        client
            .refresh_member_user_for_session(old_id)
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(business_hits.load(Ordering::SeqCst), 0);

    let new_id = BackendClient::parse_session_id(&session_2.session_id).unwrap();
    assert_eq!(
        client
            .verify_session_user(new_id, "9999")
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert!(client.verify_session_user(new_id, "1024").is_ok());
}

#[tokio::test]
async fn synthetic_upstream_error_text_never_leaks_into_errors_or_notices() {
    let (_dir, _secrets, client) = test_client();
    let marker = "SYNTHETIC_UNTRUSTED_MARKER_9911";
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/expired") => MockResponse::ok_json(json!({
            "code": 1_004_003,
            "message": marker,
            "data": null
        })),
        ("POST", "/app-api/member/auth/refresh-token") => MockResponse::ok_json(json!({
            "code": 1_004_008,
            "message": marker,
            "data": null,
            "error": {
                "fields": [{ "field": "origin", "message": marker }]
            }
        })),
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let err = client
        .request_json::<(), Value>(Method::GET, "/member/demo/expired", None)
        .await
        .unwrap_err();
    assert_eq!(err.code(), ORIGIN_DENIED);
    assert_eq!(
        err.params().get("serverCode").map(String::as_str),
        Some("1004008")
    );
    assert_eq!(
        err.params().get("origin").map(String::as_str),
        Some(webview_origin())
    );
    assert!(
        !serde_json::to_string(err.params())
            .unwrap()
            .contains(marker)
    );
    assert!(!format!("{err:?}").contains(marker));

    let notice = client.last_expired_notice().unwrap().unwrap();
    assert_eq!(notice.kind, SessionExpiredKind::OriginDenied);
    assert_eq!(notice.origin.as_deref(), Some(webview_origin()));
    assert!(!serde_json::to_string(&notice).unwrap().contains(marker));
}

#[tokio::test]
async fn login_with_persist_blocks_concurrent_requests_until_committed_and_rolls_back_secret() {
    let (_dir, secrets, client) = test_client();
    let client = Arc::new(client);
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/ping") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let key = refresh_secret_key(server.url(), "13800138000");
    let previous = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-previous"),
        },
        &RefreshCookieOwner {
            server_url: server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&key, &previous).unwrap();

    let persist_entered = Arc::new(Notify::new());
    let persist_release = Arc::new(Barrier::new(2));
    let entered_cb = persist_entered.clone();
    let release_cb = persist_release.clone();
    let login_client = client.clone();
    let login_url = server.url().to_owned();

    let mut login_task = tokio::spawn(async move {
        login_client
            .login_with_persist(
                &login_url,
                "13800138000",
                crate::LoginCredential::Password {
                    password: &SecretString::from("pass"),
                    verification: None,
                },
                move |_, _| {
                    let entered = entered_cb.clone();
                    let release = release_cb.clone();
                    async move {
                        entered.notify_one();
                        tokio::time::timeout(TEST_SYNC_TIMEOUT, release.wait())
                            .await
                            .expect("timed out waiting for persist_release in persist callback");
                        Err(deskbase_framework::error::AppError::new(
                            deskbase_framework::error::INTERNAL_UNEXPECTED,
                        ))
                    }
                },
            )
            .await
    });

    wait_or_abort(
        &mut login_task,
        persist_entered.notified(),
        "persist_entered",
    )
    .await;
    // 持久化尚未确认前，会话绝不能对并发请求可见。
    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(
        wait_or_abort(
            &mut login_task,
            client.request_json::<(), bool>(Method::GET, "/member/demo/ping", None),
            "concurrent request_json",
        )
        .await
        .unwrap_err()
        .code(),
        SESSION_EXPIRED
    );
    assert!(
        !server
            .requests()
            .iter()
            .any(|req| req.path == "/app-api/member/demo/ping")
    );

    wait_or_abort(&mut login_task, persist_release.wait(), "persist_release").await;
    let err = join_with_timeout(login_task, "login_task")
        .await
        .unwrap_err();
    assert_eq!(err.code(), deskbase_framework::error::INTERNAL_UNEXPECTED);
    assert!(client.current_snapshot().unwrap().is_none());
    // 持久化失败后必须恢复先前的刷新凭据。
    assert_eq!(
        decode_cookie(&secrets.get(&key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-previous"
    );
}

#[tokio::test]
async fn stale_retry_token_failure_does_not_expire_newer_token_generation() {
    let (_dir, secrets, client) = test_client();
    let client = Arc::new(client);
    let notices = Arc::new(Mutex::new(Vec::<SessionExpiredNotice>::new()));
    let notices_cb = notices.clone();
    client
        .on_session_expired(Arc::new(move |notice| {
            notices_cb.lock().unwrap().push(notice);
        }))
        .unwrap();

    let refresh_count = Arc::new(AtomicUsize::new(0));
    let retry_started = Arc::new(Notify::new());
    let retry_release = Arc::new(Barrier::new(2));
    let refresh_count_srv = refresh_count.clone();
    let retry_started_srv = retry_started.clone();
    let retry_release_srv = retry_release.clone();

    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-g1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-g1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            let n = refresh_count_srv.fetch_add(1, Ordering::SeqCst) + 2;
            MockResponse::ok_json(login_payload(&format!("at-g{n}"), future_millis())).with_header(
                "Set-Cookie",
                format!("member_rt=rt-g{n}; Path=/app-api/member/auth; HttpOnly; Max-Age=86400"),
            )
        }
        ("GET", "/app-api/member/demo/race") => match req.header("authorization") {
            Some("Bearer at-g1") => MockResponse::ok_json(json!({
                "code": 1_004_003,
                "message": "expired g1",
                "data": null
            })),
            Some("Bearer at-g2") => {
                retry_started_srv.notify_one();
                MockResponse::ok_json(json!({
                    "code": 1_004_003,
                    "message": "stale retry g2",
                    "data": null
                }))
                .with_barrier(retry_release_srv.clone())
            }
            _ => MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true })),
        },
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();

    let req_client = client.clone();
    let mut req_task = tokio::spawn(async move {
        req_client
            .request_json::<(), bool>(Method::GET, "/member/demo/race", None)
            .await
    });

    // 等旧请求拿到 g2 并进入重试请求后，再触发一次新的轮换到 g3。
    wait_or_abort(&mut req_task, retry_started.notified(), "retry_started").await;
    let g3 = wait_or_abort(
        &mut req_task,
        client.refresh_access_token(),
        "refresh_access_token",
    )
    .await
    .unwrap();
    assert_eq!(g3, 3);

    wait_or_abort(&mut req_task, retry_release.wait(), "retry_release").await;
    assert_eq!(
        join_with_timeout(req_task, "req_task")
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );

    // g2 重试晚到的 401 绝不能把已轮换到 g3 的活动会话或凭据清掉。
    let active = client.current_snapshot().unwrap().unwrap();
    assert_eq!(active.refresh_count, 2);
    assert!(client.last_expired_notice().unwrap().is_none());
    assert!(notices.lock().unwrap().is_empty());
    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(
        decode_cookie(&secrets.get(&key).unwrap())
            .unwrap()
            .cookie
            .value
            .expose_secret(),
        "rt-g3"
    );
}

#[tokio::test]
async fn restore_session_interleaved_with_logout_does_not_revive_session_or_rewrite_secret() {
    let (_dir, secrets, client) = test_client();
    let client = Arc::new(client);
    let restore_started = Arc::new(Notify::new());
    let restore_release = Arc::new(Barrier::new(2));
    let started_srv = restore_started.clone();
    let release_srv = restore_release.clone();

    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/refresh-token") => {
            started_srv.notify_one();
            MockResponse::ok_json(login_payload("at-revived", future_millis()))
                .with_header(
                    "Set-Cookie",
                    "member_rt=rt-revived; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                )
                .with_barrier(release_srv.clone())
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let key = refresh_secret_key(server.url(), "13800138000");
    let stored = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-before-logout"),
        },
        &RefreshCookieOwner {
            server_url: server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&key, &stored).unwrap();

    let restore_client = client.clone();
    let restore_url = server.url().to_owned();
    let mut restore_task = tokio::spawn(async move {
        restore_client
            .restore_session_for_subject(&restore_url, "13800138000", "1024")
            .await
    });

    wait_or_abort(
        &mut restore_task,
        restore_started.notified(),
        "restore_started",
    )
    .await;
    wait_or_abort(
        &mut restore_task,
        client.logout_with_fallback(Some(RememberedConnection {
            server_url: server.url(),
            mobile: "13800138000",
            user_id: Some("1024"),
        })),
        "logout_with_fallback",
    )
    .await
    .unwrap();
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);

    wait_or_abort(&mut restore_task, restore_release.wait(), "restore_release").await;
    assert_eq!(
        join_with_timeout(restore_task, "restore_task")
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(client.current_snapshot().unwrap().is_none());
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
}

#[tokio::test]
async fn logout_dual_credential_conflict_falls_back_to_access_token_only() {
    let (_dir, secrets, client) = test_client();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-fam-a", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-fam-a; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/logout") => {
            if req.header("cookie").is_some() {
                MockResponse::status_json(
                    401,
                    json!({
                        "code": 1_004_002,
                        "message": "invalid credentials",
                        "data": null
                    }),
                )
            } else {
                assert_eq!(req.header("authorization"), Some("Bearer at-fam-a"));
                MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
            }
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let snapshot = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    // 模拟凭据槽位已被另一会话族覆盖导致退出时双凭据冲突。
    let key = refresh_secret_key(server.url(), "13800138000");
    let foreign = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-fam-b"),
        },
        &RefreshCookieOwner {
            server_url: server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets.set(&key, &foreign).unwrap();

    let session_id = BackendClient::parse_session_id(&snapshot.session_id).unwrap();
    let cleanup = client.logout_session(Some(session_id), None).await.unwrap();
    assert!(cleanup.had_active_session);
    assert!(cleanup.remote_confirmed);
    assert!(cleanup.secret_error.is_none());
    assert!(client.current_snapshot().unwrap().is_none());

    let requests = server.requests();
    let logout_reqs: Vec<&MockRequest> = requests
        .iter()
        .filter(|req| req.method == "POST" && req.path == "/app-api/member/auth/logout")
        .collect();
    assert_eq!(logout_reqs.len(), 2);
    assert!(logout_reqs[0].header("cookie").is_some());
    assert!(logout_reqs[1].header("cookie").is_none());
    assert_eq!(
        logout_reqs[1].header("authorization"),
        Some("Bearer at-fam-a")
    );
    assert!(
        !requests
            .iter()
            .any(|req| req.path == "/app-api/member/auth/refresh-token"),
        "双凭据冲突时不得用异族 Cookie 触发续期"
    );
}

#[tokio::test]
async fn send_request_rejects_oversized_responses_across_2xx_error_and_chunked_streams() {
    let (_dir, _secrets, client) = test_client();
    let over_limit = 4 * 1024 * 1024 + 1024;
    let oversized_2xx = format!(
        r#"{{"code":0,"data":"{}","message":"ok"}}"#,
        "a".repeat(over_limit)
    )
    .into_bytes();
    let oversized_5xx = format!(
        r#"{{"code":500,"data":null,"message":"{}"}}"#,
        "e".repeat(over_limit)
    )
    .into_bytes();

    let server = MockServer::start(move |req| match req.path.as_str() {
        "/app-api/member/auth/password-policy" => {
            MockResponse::bytes(200, "application/json", oversized_2xx.clone())
        }
        "/app-api/member/auth/login" => {
            MockResponse::bytes(500, "application/json", oversized_5xx.clone())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let err_2xx = client.password_policy(server.url()).await.unwrap_err();
    assert_eq!(err_2xx.code(), PROTOCOL_INVALID);

    let err_5xx = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap_err();
    assert_eq!(err_5xx.code(), PROTOCOL_INVALID);

    // 无 Content-Length 的分块流超过上限时立即中断并拒绝，绝不等待永不结束的后续分块。
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let mut chunked_server = tokio::spawn(async move {
        let Ok((mut stream, _)) = listener.accept().await else {
            return false;
        };
        let mut req_buf = [0u8; 1024];
        let _ = stream.read(&mut req_buf).await;
        let head = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n";
        if stream.write_all(head).await.is_err() {
            return true;
        }
        let prefix = b"{\"code\":0,\"data\":\"";
        let prefix_chunk = format!("{:x}\r\n", prefix.len());
        if stream.write_all(prefix_chunk.as_bytes()).await.is_err()
            || stream.write_all(prefix).await.is_err()
            || stream.write_all(b"\r\n").await.is_err()
        {
            return true;
        }
        let block = vec![b'x'; 64 * 1024];
        let block_head = format!("{:x}\r\n", block.len());
        // 仅写入刚好超过 4 MiB 的分块且不发结束块 `0\r\n\r\n`：若客户端未流式截断则会一直挂起，
        // 若客户端按上限中止并释放响应，则服务端应立刻观察到写入失败或对端关闭连接。
        for _ in 0..65 {
            if stream.write_all(block_head.as_bytes()).await.is_err()
                || stream.write_all(&block).await.is_err()
                || stream.write_all(b"\r\n").await.is_err()
            {
                return true;
            }
        }
        let mut probe = [0u8; 1];
        matches!(stream.read(&mut probe).await, Ok(0) | Err(_))
    });

    let chunked_url = format!("http://{addr}");
    let chunked_err = wait_or_abort(
        &mut chunked_server,
        client.password_policy(&chunked_url),
        "oversized chunked response",
    )
    .await
    .unwrap_err();
    assert_eq!(chunked_err.code(), PROTOCOL_INVALID);
    let peer_closed = join_with_timeout(chunked_server, "oversized chunked server").await;
    assert!(peer_closed, "超限分块响应应在达到上限后立即断开连接");
}

#[tokio::test]
async fn password_policy_rejects_oversized_or_truncated_404_and_enforces_exact_body_boundary() {
    let (_dir, _secrets, client) = test_client();

    // 1. 恰好等于 MAX_RESPONSE_BYTES 的合法响应须放行，+1 字节须返回 PROTOCOL_INVALID。
    let prefix = r#"{"code":0,"data":{"minLength":8,"maxBytes":72},"message":""#;
    let suffix = r#""}"#;
    let pad_exact = MAX_RESPONSE_BYTES - prefix.len() - suffix.len();
    let exact_body = format!("{prefix}{}{suffix}", "p".repeat(pad_exact)).into_bytes();
    assert_eq!(exact_body.len(), MAX_RESPONSE_BYTES);
    let over_by_one = format!("{prefix}{}x{suffix}", "p".repeat(pad_exact)).into_bytes();
    assert_eq!(over_by_one.len(), MAX_RESPONSE_BYTES + 1);

    let boundary_server = MockServer::start(move |req| match req.path.as_str() {
        "/app-api/member/auth/password-policy" => {
            MockResponse::bytes(200, "application/json", exact_body.clone())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;
    let exact_policy = tokio::time::timeout(
        TEST_SYNC_TIMEOUT,
        client.password_policy(boundary_server.url()),
    )
    .await
    .expect("exact limit response should finish")
    .unwrap()
    .unwrap();
    assert_eq!(exact_policy.min_length, 8);
    assert_eq!(exact_policy.max_bytes, 72);

    let over_server = MockServer::start(move |_| {
        MockResponse::bytes(200, "application/json", over_by_one.clone())
    })
    .await;
    let over_err =
        tokio::time::timeout(TEST_SYNC_TIMEOUT, client.password_policy(over_server.url()))
            .await
            .expect("over-by-one response should fail")
            .unwrap_err();
    assert_eq!(over_err.code(), PROTOCOL_INVALID);

    // 2. HTTP 404 且响应体超限不得被吞为 Ok(None)，必须返回 PROTOCOL_INVALID。
    let oversized_404 = vec![b'z'; MAX_RESPONSE_BYTES + 1];
    let server_404_over =
        MockServer::start(move |_| MockResponse::bytes(404, "text/plain", oversized_404.clone()))
            .await;
    let err_404_over = tokio::time::timeout(
        TEST_SYNC_TIMEOUT,
        client.password_policy(server_404_over.url()),
    )
    .await
    .expect("oversized 404 should fail")
    .unwrap_err();
    assert_eq!(err_404_over.code(), PROTOCOL_INVALID);

    // 3. HTTP 404 读取响应流期间连接意外断开，不得被吞为 Ok(None)，必须上抛网络错误。
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let addr = listener.local_addr().unwrap();
    let trunc_server = tokio::spawn(async move {
        let Ok((mut stream, _)) = listener.accept().await else {
            return;
        };
        let mut req_buf = [0u8; 1024];
        let _ = stream.read(&mut req_buf).await;
        let head = b"HTTP/1.1 404 Not Found\r\nContent-Type: text/plain\r\nContent-Length: 4096\r\nConnection: close\r\n\r\npartial-404-body";
        let _ = stream.write_all(head).await;
        let _ = stream.shutdown().await;
    });
    let trunc_url = format!("http://{addr}");
    let err_404_trunc = tokio::time::timeout(TEST_SYNC_TIMEOUT, client.password_policy(&trunc_url))
        .await
        .expect("truncated 404 should fail")
        .unwrap_err();
    assert_eq!(err_404_trunc.code(), NETWORK_UNREACHABLE);
    trunc_server.abort();
}

#[tokio::test]
async fn refresh_member_user_does_not_download_avatar_after_session_switch() {
    let (_dir, _secrets, client) = test_client();
    let client = Arc::new(client);

    let pause_first = Arc::new(AtomicBool::new(false));
    let started_notify = Arc::new(Notify::new());
    let release_barrier = Arc::new(Barrier::new(2));
    let stale_avatar_hits = Arc::new(AtomicUsize::new(0));

    let pause_srv = pause_first.clone();
    let started_srv = started_notify.clone();
    let barrier_srv = release_barrier.clone();
    let avatar_hits_srv = stale_avatar_hits.clone();
    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            let mobile = req.json_body()["mobile"]
                .as_str()
                .unwrap_or_default()
                .to_owned();
            let (user_id, token) = if mobile == "13800138000" {
                ("1001", "at-a")
            } else {
                ("1002", "at-b")
            };
            MockResponse::ok_json(login_payload_for_user(user_id, token, future_millis()))
                .with_header(
                    "Set-Cookie",
                    format!("rt_av={token}; Path=/app-api/member/auth; HttpOnly; Max-Age=86400"),
                )
        }
        ("GET", "/app-api/member/user/get") => {
            let auth = req.header("authorization").unwrap_or_default();
            if auth == "Bearer at-a" && pause_srv.swap(false, Ordering::SeqCst) {
                started_srv.notify_one();
                return MockResponse::ok_json(json!({
                    "code": 0,
                    "message": "ok",
                    "data": {
                        "id": "1001",
                        "mobile": "13800138000",
                        "nickname": "会话A",
                        "avatar": "/files/stale-avatar.png"
                    }
                }))
                .with_barrier(barrier_srv.clone());
            }
            let (id, mobile, nick) = if auth == "Bearer at-a" {
                ("1001", "13800138000", "会话A")
            } else {
                ("1002", "13900139000", "会话B")
            };
            MockResponse::ok_json(json!({
                "code": 0,
                "message": "ok",
                "data": { "id": id, "mobile": mobile, "nickname": nick, "avatar": null }
            }))
        }
        ("GET", "/files/stale-avatar.png") => {
            avatar_hits_srv.fetch_add(1, Ordering::SeqCst);
            MockResponse::bytes(200, "image/png", TINY_PNG.to_vec())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    pause_first.store(true, Ordering::SeqCst);

    let client_task = client.clone();
    let mut refresh_task = tokio::spawn(async move { client_task.refresh_member_user().await });
    wait_or_abort(
        &mut refresh_task,
        started_notify.notified(),
        "refresh start",
    )
    .await;

    client
        .login(
            server.url(),
            "13900139000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    wait_or_abort(&mut refresh_task, release_barrier.wait(), "release barrier").await;

    let error = join_with_timeout(refresh_task, "refresh_member_user")
        .await
        .unwrap_err();
    assert_eq!(error.code(), SESSION_EXPIRED);
    assert_eq!(stale_avatar_hits.load(Ordering::SeqCst), 0);
    assert_eq!(client.current_snapshot().unwrap().unwrap().user.id, "1002");
}

#[tokio::test]
async fn logout_during_inflight_refresh_blocks_requests_prevents_replay_and_revokes_rotated_credentials()
 {
    let (_dir, secrets, client) = test_client();
    let client = Arc::new(client);
    let refresh_started = Arc::new(Notify::new());
    let refresh_release = Arc::new(Barrier::new(2));
    let started_srv = refresh_started.clone();
    let release_srv = refresh_release.clone();

    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("GET", "/app-api/member/demo/ping") => match req.header("authorization") {
            Some("Bearer at-1") => MockResponse::ok_json(json!({
                "code": 1_004_003,
                "message": "expired",
                "data": null
            })),
            _ => MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true })),
        },
        ("GET", "/app-api/member/demo/other") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            started_srv.notify_one();
            MockResponse::ok_json(login_payload("at-2", future_millis()))
                .with_header(
                    "Set-Cookie",
                    "member_rt=rt-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                )
                .with_barrier(release_srv.clone())
        }
        ("POST", "/app-api/member/auth/logout") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let session = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let session_id = BackendClient::parse_session_id(&session.session_id).unwrap();

    let req_client = client.clone();
    let mut req_task = tokio::spawn(async move {
        req_client
            .request_json_for_session::<(), bool>(
                session_id,
                Method::GET,
                "/member/demo/ping",
                None,
            )
            .await
    });
    wait_or_abort(&mut req_task, refresh_started.notified(), "refresh_started").await;

    let logout_client = client.clone();
    let mut logout_task =
        tokio::spawn(async move { logout_client.logout_session(Some(session_id), None).await });

    // 等待退出任务先执行到标为退出中（或在未修版本阻塞在 refresh_lock）。
    tokio::time::sleep(Duration::from_millis(30)).await;

    // 一旦收到有效退出意图，即使续期仍在途，普通请求也必须立即拒绝且零外呼，快照不再暴露该会话。
    let other_err = wait_or_abort(
        &mut logout_task,
        client.request_json_for_session::<(), bool>(
            session_id,
            Method::GET,
            "/member/demo/other",
            None,
        ),
        "concurrent request during logout",
    )
    .await
    .unwrap_err();
    assert_eq!(other_err.code(), SESSION_EXPIRED);
    assert!(client.current_snapshot().unwrap().is_none());

    wait_or_abort(&mut req_task, refresh_release.wait(), "refresh_release").await;

    let req_err = join_with_timeout(req_task, "req_task").await.unwrap_err();
    assert_eq!(req_err.code(), SESSION_EXPIRED);
    let cleanup = join_with_timeout(logout_task, "logout_task").await.unwrap();
    assert!(cleanup.had_active_session);
    assert!(cleanup.remote_confirmed);
    assert!(cleanup.secret_error.is_none());

    let requests = server.requests();
    assert_eq!(
        requests
            .iter()
            .filter(|req| req.path == "/app-api/member/demo/ping")
            .count(),
        1,
        "续期完成后原请求不得用新令牌重放"
    );
    assert!(
        !requests
            .iter()
            .any(|req| req.path == "/app-api/member/demo/other"),
        "退出中发起的普通请求必须零外呼"
    );
    let logout_reqs: Vec<_> = requests
        .iter()
        .filter(|req| req.method == "POST" && req.path == "/app-api/member/auth/logout")
        .collect();
    assert_eq!(logout_reqs.len(), 1);
    assert_eq!(logout_reqs[0].header("authorization"), Some("Bearer at-2"));
    assert_eq!(logout_reqs[0].header("cookie"), Some("member_rt=rt-2"));

    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
}

#[tokio::test]
async fn logout_without_memory_session_revokes_via_cookie_only_when_verified_and_skips_remote_when_unverifiable()
 {
    let (_dir, secrets, client) = test_client();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/logout") => {
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let key = refresh_secret_key(server.url(), "13800138000");
    let bound_secret = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-cold-1"),
        },
        &RefreshCookieOwner {
            server_url: server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();

    // 1. 保存的服务地址、主体与刷新凭据归属全部一致时，走 Cookie 单凭据撤销并确认远端已注销。
    secrets.set(&key, &bound_secret).unwrap();
    let verified = client
        .logout_session(
            None,
            Some(RememberedConnection {
                server_url: server.url(),
                mobile: "13800138000",
                user_id: Some("1024"),
            }),
        )
        .await
        .unwrap();
    assert!(!verified.had_active_session);
    assert!(verified.remote_confirmed);
    assert!(verified.secret_error.is_none());
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
    let logout_reqs: Vec<_> = server
        .requests()
        .into_iter()
        .filter(|req| req.method == "POST" && req.path == "/app-api/member/auth/logout")
        .collect();
    assert_eq!(logout_reqs.len(), 1);
    assert!(logout_reqs[0].header("authorization").is_none());
    assert_eq!(logout_reqs[0].header("cookie"), Some("member_rt=rt-cold-1"));
    assert_eq!(logout_reqs[0].header("origin"), Some(webview_origin()));

    // 2. 缺少保存的主体、主体不匹配、旧格式无归属凭据、非法明文地址均不得发起远端请求，只清本机并报未确认。
    let (_dir2, secrets2, client2) = test_client();
    let unverified_server = MockServer::start(|_| {
        MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
    })
    .await;
    let key2 = refresh_secret_key(unverified_server.url(), "13800138000");
    let bound_secret2 = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-cold-2"),
        },
        &RefreshCookieOwner {
            server_url: unverified_server.url().to_owned(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();

    // 2a. 缺少保存的主体 user_id
    secrets2.set(&key2, &bound_secret2).unwrap();
    let missing_subject = client2
        .logout_session(
            None,
            Some(RememberedConnection {
                server_url: unverified_server.url(),
                mobile: "13800138000",
                user_id: None,
            }),
        )
        .await
        .unwrap();
    assert!(!missing_subject.remote_confirmed);
    assert_eq!(secrets2.get(&key2).unwrap_err().code(), SECRET_NOT_FOUND);

    // 2b. 保存的主体与凭据归属不一致
    secrets2.set(&key2, &bound_secret2).unwrap();
    let mismatched_subject = client2
        .logout_session(
            None,
            Some(RememberedConnection {
                server_url: unverified_server.url(),
                mobile: "13800138000",
                user_id: Some("9999"),
            }),
        )
        .await
        .unwrap();
    assert!(!mismatched_subject.remote_confirmed);
    assert_eq!(secrets2.get(&key2).unwrap_err().code(), SECRET_NOT_FOUND);

    // 2c. 缺少归属元信息的旧格式凭据
    secrets2
        .set(
            &key2,
            &SecretString::from(r#"{"name":"member_rt","value":"rt-legacy"}"#),
        )
        .unwrap();
    let legacy_secret = client2
        .logout_session(
            None,
            Some(RememberedConnection {
                server_url: unverified_server.url(),
                mobile: "13800138000",
                user_id: Some("1024"),
            }),
        )
        .await
        .unwrap();
    assert!(!legacy_secret.remote_confirmed);
    assert_eq!(secrets2.get(&key2).unwrap_err().code(), SECRET_NOT_FOUND);
    assert!(unverified_server.requests().is_empty());
}

#[tokio::test]
async fn logout_offline_clears_local_state_and_reports_remote_unconfirmed() {
    // 1. 活动会话离线退出：清理内存和本机凭据，并明确报告远端未确认。
    let (_dir, secrets, client) = test_client();
    let server = MockServer::start(|req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-offline", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-offline; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;
    let url = server.url().to_owned();
    let session = client
        .login(&url, "13800138000", &SecretString::from("pass"), None)
        .await
        .unwrap();
    let session_id = BackendClient::parse_session_id(&session.session_id).unwrap();
    // 停掉替身服务模拟离线。
    drop(server);

    let active_offline = client.logout_session(Some(session_id), None).await.unwrap();
    assert!(active_offline.had_active_session);
    assert!(!active_offline.remote_confirmed);
    assert!(active_offline.secret_error.is_none());
    assert!(client.current_snapshot().unwrap().is_none());
    let key = refresh_secret_key(&url, "13800138000");
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);

    // 2. 无内存会话但可核验归属的凭据在离线时尝试单凭据撤销失败：清本机并报告远端未确认。
    let (_dir2, secrets2, client2) = test_client();
    let closed_listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let closed_addr = closed_listener.local_addr().unwrap();
    drop(closed_listener);
    let closed_url = format!("http://{closed_addr}");
    let closed_key = refresh_secret_key(&closed_url, "13800138000");
    let encoded = encode_cookie(
        &RefreshCookie {
            name: "member_rt".to_owned(),
            value: SecretString::from("rt-offline-cold"),
        },
        &RefreshCookieOwner {
            server_url: closed_url.clone(),
            mobile: "13800138000".to_owned(),
            user_id: "1024".to_owned(),
        },
    )
    .unwrap();
    secrets2.set(&closed_key, &encoded).unwrap();

    let cold_offline = client2
        .logout_session(
            None,
            Some(RememberedConnection {
                server_url: &closed_url,
                mobile: "13800138000",
                user_id: Some("1024"),
            }),
        )
        .await
        .unwrap();
    assert!(!cold_offline.had_active_session);
    assert!(!cold_offline.remote_confirmed);
    assert!(cold_offline.secret_error.is_none());
    assert_eq!(
        secrets2.get(&closed_key).unwrap_err().code(),
        SECRET_NOT_FOUND
    );
}

#[tokio::test]
async fn duplicate_logout_concurrent_and_sequential_sends_single_remote_revocation() {
    let (_dir, secrets, client) = test_client();
    let client = Arc::new(client);
    let logout_started = Arc::new(Notify::new());
    let logout_release = Arc::new(Barrier::new(2));
    let started_srv = logout_started.clone();
    let release_srv = logout_release.clone();

    let server = MockServer::start(move |req| match (req.method.as_str(), req.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            MockResponse::ok_json(login_payload("at-dup", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-dup; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        ("GET", "/app-api/member/user/get") => {
            MockResponse::ok_json(member_user_payload("13800138000"))
        }
        ("POST", "/app-api/member/auth/logout") => {
            started_srv.notify_one();
            MockResponse::ok_json(json!({ "code": 0, "message": "ok", "data": true }))
                .with_barrier(release_srv.clone())
        }
        _ => MockResponse::status_json(404, json!({})),
    })
    .await;

    let session = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    let session_id = BackendClient::parse_session_id(&session.session_id).unwrap();

    let first_client = client.clone();
    let mut first_task =
        tokio::spawn(async move { first_client.logout_session(Some(session_id), None).await });
    wait_or_abort(&mut first_task, logout_started.notified(), "logout_started").await;

    let second_client = client.clone();
    let second_task =
        tokio::spawn(async move { second_client.logout_session(Some(session_id), None).await });
    tokio::time::sleep(Duration::from_millis(20)).await;

    wait_or_abort(&mut first_task, logout_release.wait(), "logout_release").await;
    let first_res = join_with_timeout(first_task, "first_logout").await.unwrap();
    let second_res = join_with_timeout(second_task, "second_logout")
        .await
        .unwrap();
    assert!(first_res.had_active_session);
    assert!(first_res.remote_confirmed);
    assert!(!second_res.had_active_session);
    assert!(second_res.remote_confirmed);

    // 顺序重复退出同样幂等且不重复发包。
    let third_res = client.logout_session(Some(session_id), None).await.unwrap();
    assert!(!third_res.had_active_session);
    assert!(third_res.remote_confirmed);

    let logout_count = server
        .requests()
        .iter()
        .filter(|req| req.method == "POST" && req.path == "/app-api/member/auth/logout")
        .count();
    assert_eq!(logout_count, 1);
    let key = refresh_secret_key(server.url(), "13800138000");
    assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
}

#[tokio::test]
async fn logout_discards_inflight_reads_but_keeps_confirmed_writes() {
    for retry in [false, true] {
        for method in [Method::GET, Method::PUT, Method::POST] {
            let (_dir, _secrets, client) = test_client();
            let started = Arc::new(Notify::new());
            let release = Arc::new(Barrier::new(2));
            let ready = started.clone();
            let gate = release.clone();
            let server = MockServer::start(move |req| match req.path.as_str() {
                "/app-api/member/auth/login" => {
                    MockResponse::ok_json(login_payload("first", future_millis())).with_header(
                        "Set-Cookie",
                        "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                    )
                }
                "/app-api/member/user/get" => {
                    MockResponse::ok_json(member_user_payload("13800138000"))
                }
                "/app-api/member/auth/refresh-token" => {
                    MockResponse::ok_json(login_payload("next", future_millis()))
                }
                "/app-api/member/demo/ping"
                    if retry && req.header("authorization") == Some("Bearer first") =>
                {
                    MockResponse::ok_json(json!({"code":1_004_003,"message":"expired","data":null}))
                }
                "/app-api/member/demo/ping" => {
                    ready.notify_one();
                    MockResponse::ok_json(json!({"code":0,"message":"ok","data":true}))
                        .with_barrier(gate.clone())
                }
                _ => MockResponse::status_json(404, json!({})),
            })
            .await;
            let session = client
                .login(
                    server.url(),
                    "13800138000",
                    &SecretString::from("pass"),
                    None,
                )
                .await
                .unwrap();
            let id = BackendClient::parse_session_id(&session.session_id).unwrap();
            let (response, ()) = tokio::time::timeout(Duration::from_secs(5), async {
                tokio::join!(
                    async {
                        if method == Method::POST {
                            client
                                .request_multipart_json_for_session::<bool>(
                                    id,
                                    "/member/demo/ping",
                                    "file",
                                    "avatar.png",
                                    "image/png",
                                    TINY_PNG.to_vec(),
                                )
                                .await
                        } else {
                            client
                                .request_json_for_session::<(), bool>(
                                    id,
                                    method.clone(),
                                    "/member/demo/ping",
                                    None,
                                )
                                .await
                        }
                    },
                    async {
                        started.notified().await;
                        client.begin_logout_intent(Some(id)).unwrap();
                        release.wait().await;
                    }
                )
            })
            .await
            .unwrap();
            if method == Method::GET {
                assert_eq!(response.unwrap_err().code(), SESSION_EXPIRED);
            } else {
                assert!(response.unwrap().1);
            }
            assert_eq!(
                server
                    .requests()
                    .iter()
                    .filter(|r| r.path.ends_with("/ping"))
                    .count(),
                1 + usize::from(retry)
            );
        }
    }
}
