use std::{
    collections::BTreeMap,
    sync::{
        Mutex,
        atomic::{AtomicBool, Ordering as AtomicOrdering},
    },
};

use deskbase_backend::{PROTOCOL_INVALID, refresh_secret_key};
use deskbase_framework::{
    db::test_support::{self, TestDb},
    secret::{CredentialBackend, CredentialError, MemoryCredentials, SecretStore},
    time::Timestamp,
};
use serde_json::json;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    task::JoinHandle,
};

use super::*;

const TINY_PNG: &[u8] = &[
    0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, b'I', b'H', b'D', b'R',
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4,
    0x89,
];

#[derive(Clone, Debug)]
struct RecordedRequest {
    method: String,
    path: String,
    headers: BTreeMap<String, String>,
}

struct MockState {
    mobile: String,
    avatar: Option<String>,
    avatar_missing: bool,
    omit_login_refresh_cookie: bool,
    reject_refresh_origin: bool,
    reject_refresh_disabled: bool,
    requests: Vec<RecordedRequest>,
}

impl Default for MockState {
    fn default() -> Self {
        Self {
            mobile: "13800138000".to_owned(),
            avatar: None,
            avatar_missing: false,
            omit_login_refresh_cookie: false,
            reject_refresh_origin: false,
            reject_refresh_disabled: false,
            requests: Vec::new(),
        }
    }
}

struct MockServer {
    base_url: String,
    state: Arc<Mutex<MockState>>,
    handle: JoinHandle<()>,
}

impl Drop for MockServer {
    fn drop(&mut self) {
        self.handle.abort();
    }
}

impl MockServer {
    async fn start() -> Self {
        let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
        let address = listener.local_addr().unwrap();
        let state = Arc::new(Mutex::new(MockState::default()));
        let server_state = state.clone();
        let handle = tokio::spawn(async move {
            while let Ok((stream, _)) = listener.accept().await {
                let state = server_state.clone();
                tokio::spawn(async move {
                    handle_connection(stream, state).await;
                });
            }
        });
        Self {
            base_url: format!("http://{address}"),
            state,
            handle,
        }
    }

    fn clear_requests(&self) {
        self.state.lock().unwrap().requests.clear();
    }

    fn requests(&self) -> Vec<RecordedRequest> {
        self.state.lock().unwrap().requests.clone()
    }

    fn set_reject_refresh_origin(&self, reject: bool) {
        self.state.lock().unwrap().reject_refresh_origin = reject;
    }

    fn set_reject_refresh_disabled(&self, reject: bool) {
        self.state.lock().unwrap().reject_refresh_disabled = reject;
    }
}

fn find_header_end(bytes: &[u8]) -> Option<usize> {
    bytes.windows(4).position(|window| window == b"\r\n\r\n")
}

async fn read_http_request(stream: &mut TcpStream) -> Option<RecordedRequest> {
    let mut buffer = Vec::new();
    let mut chunk = [0_u8; 1024];
    let header_end = loop {
        let read = stream.read(&mut chunk).await.ok()?;
        if read == 0 {
            return None;
        }
        buffer.extend_from_slice(&chunk[..read]);
        if let Some(pos) = find_header_end(&buffer) {
            break pos;
        }
    };
    let head = String::from_utf8_lossy(&buffer[..header_end]);
    let mut lines = head.split("\r\n");
    let request_line = lines.next()?;
    let mut parts = request_line.split_whitespace();
    let method = parts.next()?.to_owned();
    let path = parts.next()?.to_owned();
    let mut headers = BTreeMap::new();
    let mut content_length = 0_usize;
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            let lower = name.trim().to_ascii_lowercase();
            let value = value.trim().to_owned();
            if lower == "content-length" {
                content_length = value.parse().unwrap_or(0);
            }
            headers.insert(lower, value);
        }
    }
    let body_start = header_end + 4;
    while buffer.len() < body_start + content_length {
        let read = stream.read(&mut chunk).await.ok()?;
        if read == 0 {
            break;
        }
        buffer.extend_from_slice(&chunk[..read]);
    }
    Some(RecordedRequest {
        method,
        path,
        headers,
    })
}

async fn write_json_response(
    stream: &mut TcpStream,
    status: &str,
    extra_headers: &[String],
    body: serde_json::Value,
) {
    let payload = body.to_string();
    let mut response = format!(
        "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n",
        payload.len()
    );
    for header in extra_headers {
        response.push_str(header);
        response.push_str("\r\n");
    }
    response.push_str("\r\n");
    response.push_str(&payload);
    let _ = stream.write_all(response.as_bytes()).await;
    let _ = stream.shutdown().await;
}

async fn handle_connection(mut stream: TcpStream, state: Arc<Mutex<MockState>>) {
    let Some(request) = read_http_request(&mut stream).await else {
        return;
    };
    let (
        mobile,
        avatar,
        avatar_missing,
        omit_login_refresh_cookie,
        reject_refresh_origin,
        reject_refresh_disabled,
    ) = {
        let mut guard = state.lock().unwrap();
        guard.requests.push(request.clone());
        (
            guard.mobile.clone(),
            guard.avatar.clone(),
            guard.avatar_missing,
            guard.omit_login_refresh_cookie,
            guard.reject_refresh_origin,
            guard.reject_refresh_disabled,
        )
    };
    let expires_time = Timestamp::now().as_millis() + 3_600_000;

    match (request.method.as_str(), request.path.as_str()) {
        ("POST", "/app-api/member/auth/login" | "/app-api/member/auth/sms-login") => {
            let headers = if omit_login_refresh_cookie {
                Vec::new()
            } else {
                vec![
                    "Set-Cookie: member_refresh=refresh-1; HttpOnly; Path=/app-api/member/auth; SameSite=Lax"
                        .to_owned(),
                ]
            };
            write_json_response(
                &mut stream,
                "200 OK",
                &headers,
                json!({
                    "code": 0,
                    "data": {
                        "userId": "1024",
                        "accessToken": "access-1",
                        "deletionCancelled": false,
                        "expiresTime": expires_time
                    },
                    "message": "ok"
                }),
            )
            .await;
        }
        ("POST", "/app-api/member/auth/refresh-token") => {
            if reject_refresh_origin {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({
                        "code": 1_004_008,
                        "data": null,
                        "message": "请求来源不被允许"
                    }),
                )
                .await;
                return;
            }
            if reject_refresh_disabled {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({
                        "code": 1_004_005,
                        "data": null,
                        "message": "账号已停用"
                    }),
                )
                .await;
                return;
            }
            let has_cookie = request
                .headers
                .get("cookie")
                .is_some_and(|value| value.contains("member_refresh="));
            let has_origin = request
                .headers
                .get("origin")
                .is_some_and(|value| value == webview_origin());
            if !has_cookie || !has_origin {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({
                        "code": 1_004_001,
                        "data": null,
                        "message": "缺少刷新凭据"
                    }),
                )
                .await;
                return;
            }
            let cookie = "Set-Cookie: member_refresh=refresh-2; HttpOnly; Path=/app-api/member/auth; SameSite=Lax".to_owned();
            write_json_response(
                &mut stream,
                "200 OK",
                &[cookie],
                json!({
                    "code": 0,
                    "data": {
                        "userId": "1024",
                        "accessToken": "access-2",
                        "deletionCancelled": false,
                        "expiresTime": expires_time
                    },
                    "message": "ok"
                }),
            )
            .await;
        }
        ("GET", "/app-api/member/user/get") => {
            let authorized = request
                .headers
                .get("authorization")
                .is_some_and(|value| value.starts_with("Bearer "));
            if !authorized {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({
                        "code": 1_004_001,
                        "data": null,
                        "message": "用户未登录"
                    }),
                )
                .await;
                return;
            }
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0,
                    "data": {
                        "id": "1024",
                        "mobile": mobile,
                        "nickname": "测试会员",
                        "avatar": avatar,
                        "point": 0,
                        "experience": 0
                    },
                    "message": "ok"
                }),
            )
            .await;
        }
        ("GET", "/files/avatar.png") => {
            if avatar_missing {
                let response = "HTTP/1.1 404 Not Found\r\nContent-Type: text/plain\r\nContent-Length: 7\r\nConnection: close\r\n\r\nmissing";
                let _ = stream.write_all(response.as_bytes()).await;
                let _ = stream.shutdown().await;
            } else {
                let head = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: image/png\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    TINY_PNG.len()
                );
                let _ = stream.write_all(head.as_bytes()).await;
                let _ = stream.write_all(TINY_PNG).await;
                let _ = stream.shutdown().await;
            }
        }
        ("POST", "/app-api/member/auth/logout") => {
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0,
                    "data": true,
                    "message": "ok"
                }),
            )
            .await;
        }
        _ => {
            write_json_response(
                &mut stream,
                "404 Not Found",
                &[],
                json!({
                    "code": 404,
                    "data": null,
                    "message": "not found"
                }),
            )
            .await;
        }
    }
}

async fn setup_db(test: &TestDb) {
    let migrations = [
        deskbase_framework::migrations::MIGRATIONS,
        migrations::MIGRATIONS,
    ]
    .concat();
    test.upgrade(&migrations, 1).await.unwrap();
}

fn build_service(test: &TestDb, credentials: &MemoryCredentials, address: &str) -> ServerService {
    let secrets = Arc::new(
        SecretStore::with_backend(test.root.path(), credentials.clone())
            .unwrap()
            .boxed(),
    );
    let backend = Arc::new(BackendClient::new(secrets).unwrap());
    let url = ServerUrl::parse(address).unwrap();
    let service = ServerService::new(backend, Some(url.clone()));
    assert!(
        service
            .started
            .set(Started {
                url,
                db: test.db.clone(),
            })
            .is_ok()
    );
    service
}

fn login_input() -> ServerLoginInput {
    ServerLoginInput {
        mobile: "13800138000".to_owned(),
        password: "secret-password".to_owned(),
        verification: None,
    }
}

#[test]
fn login_input_rejects_unknown_fields() {
    let mut input = json!({
        "mobile": "13800138000",
        "password": "secret-password"
    });
    assert!(serde_json::from_value::<ServerLoginInput>(input.clone()).is_ok());
    input["serverUrl"] = json!("https://example.org");
    assert!(serde_json::from_value::<ServerLoginInput>(input).is_err());
}

#[tokio::test]
async fn first_session_status_is_disconnected_without_remembered_server() {
    test_support::run(async |test| {
        setup_db(test).await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, "https://api.example.org");
        let actor = ExecutionContext::new(Actor::User(Id::new()), "trace-1");

        let status = service.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Disconnected);
        assert!(status.session.is_none());
        assert!(status.remembered_mobile.is_none());
        assert!(status.expired_reason.is_none());
        assert_eq!(status.webview_origin, webview_origin());
    })
    .await;
}

#[tokio::test]
async fn login_persists_connection_metadata_without_password_and_returns_session() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &server.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-2");

        let session = service.login(&actor, login_input()).await.unwrap();
        assert_eq!(session.session_id, "1");
        assert_eq!(session.server_url, server.base_url);
        assert_eq!(session.user.mobile.as_deref(), Some("13800138000"));
        assert_eq!(session.refresh_count, 0);
        assert!(session.last_refreshed_at.is_none());
        let requests = server.requests();
        assert_eq!(requests.len(), 2);
        assert_eq!(requests[0].method, "POST");
        assert_eq!(requests[0].path, "/app-api/member/auth/login");
        assert_eq!(requests[1].path, "/app-api/member/user/get");

        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert_eq!(row.server_url, server.base_url);
        assert_eq!(row.mobile, "13800138000");
        assert!(row.auto_connect);

        let status = service.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Connected);
        assert_eq!(status.remembered_mobile, Some("13800138000".to_owned()));
    })
    .await;
}

#[tokio::test]
async fn sms_login_validates_code_and_commits_the_same_connection_and_refresh_cookie() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &server.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-sms");
        let input = |code: &str| ServerSmsLoginInput {
            mobile: "13800138000".to_owned(),
            code: code.to_owned(),
        };
        for invalid_code in ["123", "1234567", "123a"] {
            assert_eq!(
                service
                    .sms_login(&actor, input(invalid_code))
                    .await
                    .unwrap_err()
                    .code(),
                INPUT_INVALID
            );
        }
        assert!(server.requests().is_empty());
        server.state.lock().unwrap().omit_login_refresh_cookie = true;
        assert_eq!(
            service
                .sms_login(&actor, input("0123"))
                .await
                .unwrap_err()
                .code(),
            PROTOCOL_INVALID
        );
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .is_none()
        );
        assert!(service.backend.current_snapshot().unwrap().is_none());
        server.state.lock().unwrap().omit_login_refresh_cookie = false;
        let session = service.sms_login(&actor, input("0123")).await.unwrap();
        let requests = server.requests();
        assert_eq!(requests[1].path, "/app-api/member/auth/sms-login");
        assert_eq!(requests[2].path, "/app-api/member/user/get");
        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(row.auto_connect);
        assert_eq!(row.server_url, server.base_url);
        assert_eq!(row.user_id.as_deref(), Some(session.user.id.as_str()));
        assert_eq!(
            service.session_status(&actor).await.unwrap().state,
            ServerSessionState::Connected
        );
    })
    .await;
}

#[tokio::test]
async fn login_after_logout_replaces_the_remembered_server_and_mobile() {
    test_support::run(async |test| {
        setup_db(test).await;
        let first = MockServer::start().await;
        let second = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &first.base_url);
        let actor = ExecutionContext::new(Actor::User(Id::new()), "trace-relogin");
        service.login(&actor, login_input()).await.unwrap();
        service
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap();

        let service = build_service(test, &credentials, &second.base_url);
        let mut input = login_input();
        input.mobile = " 13900139000 ".to_owned();
        second.state.lock().unwrap().mobile = "139****9000".to_owned();
        service.login(&actor, input).await.unwrap();
        first.clear_requests();

        let restarted = build_service(test, &credentials, &second.base_url);
        let status = restarted.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Connected);
        let session = status.session.unwrap();
        assert_eq!(session.server_url, second.base_url);
        assert_eq!(session.user.mobile.as_deref(), Some("139****9000"));
        assert_eq!(status.remembered_mobile, Some("13900139000".to_owned()));
        assert!(first.requests().is_empty());
    })
    .await;
}

#[tokio::test]
async fn restart_restores_session_via_refresh_token_and_member_info() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-3");

        {
            let service = build_service(test, &credentials, &server.base_url);
            service.login(&actor, login_input()).await.unwrap();
        }
        server.clear_requests();

        let restarted = build_service(test, &credentials, &server.base_url);
        let status = restarted.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Connected);
        assert!(status.expired_reason.is_none());

        let session = status.session.unwrap();
        assert_eq!(session.server_url, server.base_url);
        assert_eq!(session.user.mobile.as_deref(), Some("13800138000"));
        assert_eq!(session.refresh_count, 1);
        assert!(session.last_refreshed_at.is_some());

        let paths: Vec<_> = server
            .requests()
            .into_iter()
            .map(|req| (req.method, req.path))
            .collect();
        assert_eq!(
            paths,
            [
                (
                    "POST".to_owned(),
                    "/app-api/member/auth/refresh-token".to_owned()
                ),
                ("GET".to_owned(), "/app-api/member/user/get".to_owned()),
            ]
        );
    })
    .await;
}

#[tokio::test]
async fn logout_disables_auto_connect_but_keeps_remembered_across_restart() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-4");

        {
            let service = build_service(test, &credentials, &server.base_url);
            service.login(&actor, login_input()).await.unwrap();
            service
                .logout(&actor, ServerLogoutInput::default())
                .await
                .unwrap();
        }

        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row.auto_connect);
        assert_eq!(row.server_url, server.base_url);
        assert_eq!(row.mobile, "13800138000");

        server.clear_requests();
        let restarted = build_service(test, &credentials, &server.base_url);
        let status = restarted.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Disconnected);
        assert!(status.session.is_none());
        assert!(status.expired_reason.is_none());
        assert_eq!(status.remembered_mobile, Some("13800138000".to_owned()));
        assert!(server.requests().is_empty());
    })
    .await;
}

#[tokio::test]
async fn restart_restore_origin_denied_disables_auto_connect_and_returns_notice() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-5");

        {
            let service = build_service(test, &credentials, &server.base_url);
            service.login(&actor, login_input()).await.unwrap();
        }

        server.set_reject_refresh_origin(true);
        let restarted = build_service(test, &credentials, &server.base_url);
        let status = restarted.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Disconnected);
        assert!(status.session.is_none());
        assert!(status.remembered_mobile.is_some());

        let notice = status.expired_reason.unwrap();
        assert_eq!(notice.kind, SessionExpiredKind::OriginDenied);
        assert_eq!(notice.origin.as_deref(), Some(webview_origin()));

        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row.auto_connect);
    })
    .await;
}

#[tokio::test]
async fn login_rejects_invalid_mobile_password_or_verification_with_input_invalid() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &server.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-6");

        for bad_mobile in ["   ", "admin", "12345678901", "1380013800"] {
            let mut invalid_mobile = login_input();
            invalid_mobile.mobile = bad_mobile.to_owned();
            let error = service.login(&actor, invalid_mobile).await.unwrap_err();
            assert_eq!(error.code(), INPUT_INVALID, "{bad_mobile}");
            assert_eq!(
                error.params().get("path").map(String::as_str),
                Some("mobile")
            );
        }

        let mut empty_password = login_input();
        empty_password.password = String::new();
        let error = service.login(&actor, empty_password).await.unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(
            error.params().get("path").map(String::as_str),
            Some("password")
        );

        let mut empty_verification = login_input();
        empty_verification.verification = Some("   ".to_owned());
        let error = service.login(&actor, empty_verification).await.unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(
            error.params().get("path").map(String::as_str),
            Some("verification")
        );

        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .is_none()
        );
        assert!(server.requests().is_empty());
    })
    .await;
}

#[tokio::test]
async fn login_and_restore_carry_avatar_data_url_and_fallback_when_download_fails() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        server.state.lock().unwrap().avatar = Some("/files/avatar.png".to_owned());
        let credentials = MemoryCredentials::default();
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-avatar");

        let logged_in = {
            let service = build_service(test, &credentials, &server.base_url);
            service.login(&actor, login_input()).await.unwrap()
        };
        assert_eq!(logged_in.user.avatar.as_deref(), Some("/files/avatar.png"));
        assert!(
            logged_in
                .user
                .avatar_data_url
                .as_deref()
                .is_some_and(|value| value.starts_with("data:image/png;base64,"))
        );

        let restored = build_service(test, &credentials, &server.base_url)
            .session_status(&actor)
            .await
            .unwrap()
            .session
            .unwrap();
        assert_eq!(
            restored.user.avatar_data_url,
            logged_in.user.avatar_data_url
        );

        server.state.lock().unwrap().avatar_missing = true;
        let restored_missing = build_service(test, &credentials, &server.base_url)
            .session_status(&actor)
            .await
            .unwrap()
            .session
            .unwrap();
        assert_eq!(
            restored_missing.user.avatar.as_deref(),
            Some("/files/avatar.png")
        );
        assert!(restored_missing.user.avatar_data_url.is_none());
    })
    .await;
}

#[derive(Clone, Default)]
struct FailingDeleteCredentials {
    inner: Arc<MemoryCredentials>,
    fail_delete: Arc<AtomicBool>,
}

impl CredentialBackend for FailingDeleteCredentials {
    fn get(&self, account: &str) -> Result<SecretString, CredentialError> {
        self.inner.get(account)
    }

    fn set(&self, account: &str, value: &SecretString) -> Result<(), CredentialError> {
        self.inner.set(account, value)
    }

    fn delete(&self, account: &str) -> Result<(), CredentialError> {
        if self.fail_delete.load(AtomicOrdering::SeqCst) {
            return Err(CredentialError::Unavailable);
        }
        self.inner.delete(account)
    }
}

#[tokio::test]
async fn logout_without_active_session_cleans_remembered_secret_and_surfaces_delete_error() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let creds = FailingDeleteCredentials::default();
        let build_faulty = || {
            let secrets = Arc::new(
                SecretStore::with_backend(test.root.path(), creds.clone())
                    .unwrap()
                    .boxed(),
            );
            let backend = Arc::new(BackendClient::new(secrets.clone()).unwrap());
            let url = ServerUrl::parse(&server.base_url).unwrap();
            let service = ServerService::new(backend, Some(url.clone()));
            assert!(
                service
                    .started
                    .set(Started {
                        url,
                        db: test.db.clone(),
                    })
                    .is_ok()
            );
            (secrets, service)
        };
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-offline-logout");

        let (secrets, first_service) = build_faulty();
        let first_session = first_service.login(&actor, login_input()).await.unwrap();
        let second_session = first_service.login(&actor, login_input()).await.unwrap();
        assert_ne!(first_session.session_id, second_session.session_id);

        let key = refresh_secret_key(&server.base_url, "13800138000");
        assert!(secrets.get(&key).is_ok());

        // 模拟无活动内存会话（如刚重启恢复失败后点击切换服务器）执行退出：
        // 服务地址、主体与凭据归属均可核验，须走 Cookie 单凭据撤销并清理记住的凭据。
        server.clear_requests();
        let (_, restarted) = build_faulty();
        let cold_outcome = restarted
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap();
        assert_eq!(cold_outcome, ServerLogoutResult::RemoteConfirmed);
        let cold_logout_reqs: Vec<_> = server
            .requests()
            .into_iter()
            .filter(|req| req.method == "POST" && req.path == "/app-api/member/auth/logout")
            .collect();
        assert_eq!(cold_logout_reqs.len(), 1);
        assert!(!cold_logout_reqs[0].headers.contains_key("authorization"));
        assert_eq!(
            cold_logout_reqs[0]
                .headers
                .get("cookie")
                .map(String::as_str),
            Some("member_refresh=refresh-1")
        );
        assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row.auto_connect);

        // 若删除凭据失败，须返回专用凭据清理失败码并同步关闭自动连接。
        let (_, third_service) = build_faulty();
        third_service.login(&actor, login_input()).await.unwrap();
        creds.fail_delete.store(true, AtomicOrdering::SeqCst);
        let err = third_service
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap_err();
        assert_eq!(err.code(), LOGOUT_SECRET_CLEANUP_FAILED);
        let row_after_err = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row_after_err.auto_connect);
    })
    .await;
}

#[tokio::test]
async fn runtime_session_expiry_returns_expired_reason_and_disables_auto_connect() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &server.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-runtime-expiry");

        // 1. 登录后触发运行中来源被拒（1004008）：session_status 必须返回 OriginDenied 并关闭 auto_connect。
        service.login(&actor, login_input()).await.unwrap();
        server.set_reject_refresh_origin(true);
        let err = service.backend.refresh_access_token().await.unwrap_err();
        assert_eq!(err.code(), ORIGIN_DENIED);

        let status = service.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Disconnected);
        assert!(status.session.is_none());
        let notice = status.expired_reason.unwrap();
        assert_eq!(notice.kind, SessionExpiredKind::OriginDenied);
        assert_eq!(notice.origin.as_deref(), Some(webview_origin()));
        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row.auto_connect);

        // 2. 再次登录后触发运行中账号停用（1004005）：session_status 必须返回 TokenExpired 并关闭 auto_connect。
        server.set_reject_refresh_origin(false);
        service.login(&actor, login_input()).await.unwrap();
        server.set_reject_refresh_disabled(true);
        let disabled_err = service.backend.refresh_access_token().await.unwrap_err();
        assert_eq!(disabled_err.code(), USER_DISABLED);

        let status2 = service.session_status(&actor).await.unwrap();
        assert_eq!(status2.state, ServerSessionState::Disconnected);
        assert_eq!(
            status2.expired_reason,
            Some(SessionExpiredNotice {
                kind: SessionExpiredKind::TokenExpired,
                origin: None,
            })
        );
        let row2 = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row2.auto_connect);
    })
    .await;
}

#[tokio::test]
async fn logout_clears_memory_session_and_active_secret_even_when_db_read_fails() {
    test_support::run(async |test| {
        // 故意不建 server_connection 表，模拟本地数据库读失败。
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let secrets = Arc::new(
            SecretStore::with_backend(test.root.path(), credentials)
                .unwrap()
                .boxed(),
        );
        let backend = Arc::new(BackendClient::new(secrets.clone()).unwrap());
        let url = ServerUrl::parse(&server.base_url).unwrap();
        let service = ServerService::new(backend.clone(), Some(url.clone()));
        assert!(
            service
                .started
                .set(Started {
                    url,
                    db: test.db.clone(),
                })
                .is_ok()
        );
        let actor = ExecutionContext::new(Actor::User(Id::new()), "trace-logout-db-fail");

        backend
            .login(
                &server.base_url,
                "13800138000",
                &SecretString::from("secret-password"),
                None,
            )
            .await
            .unwrap();
        let key = refresh_secret_key(&server.base_url, "13800138000");
        assert!(secrets.get(&key).is_ok());
        server.clear_requests();

        let err = service
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap_err();
        assert_eq!(err.code(), LOGOUT_PERSISTENCE_FAILED);
        assert!(backend.current_snapshot().unwrap().is_none());
        assert_eq!(secrets.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
        assert!(
            server
                .requests()
                .iter()
                .any(|req| req.method == "POST" && req.path == "/app-api/member/auth/logout")
        );
    })
    .await;
}

#[tokio::test]
async fn logout_with_stale_session_id_preserves_relogged_and_switched_sessions() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &server.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-stale-logout");

        let first = service.login(&actor, login_input()).await.unwrap();
        let second_same_user = service.login(&actor, login_input()).await.unwrap();
        assert_ne!(first.session_id, second_same_user.session_id);

        let key = refresh_secret_key(&server.base_url, "13800138000");
        server.clear_requests();

        // 1. 同人重登后，旧会话的退出回调必须被拒绝，且不能清空新会话、凭据或 auto_connect。
        let stale_err = service
            .logout(
                &actor,
                ServerLogoutInput {
                    session_id: Some(first.session_id.clone()),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(stale_err.code(), SESSION_EXPIRED);
        assert_eq!(
            service
                .backend
                .current_snapshot()
                .unwrap()
                .unwrap()
                .session_id,
            second_same_user.session_id
        );
        assert!(
            SecretStore::with_backend(test.root.path(), credentials.clone())
                .unwrap()
                .get(&key)
                .is_ok()
        );
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap()
                .auto_connect
        );
        assert!(server.requests().is_empty());

        // 2. 切换其他会员登录后，旧会话退出同样零副作用。
        let mut other_input = login_input();
        other_input.mobile = "13900139000".to_owned();
        let third_other_user = service.login(&actor, other_input).await.unwrap();
        let stale_other = service
            .logout(
                &actor,
                ServerLogoutInput {
                    session_id: Some(second_same_user.session_id.clone()),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(stale_other.code(), SESSION_EXPIRED);
        assert_eq!(
            service
                .backend
                .current_snapshot()
                .unwrap()
                .unwrap()
                .session_id,
            third_other_user.session_id
        );
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap()
                .auto_connect
        );

        // 3. 当前会话匹配时正常退出。
        service
            .logout(
                &actor,
                ServerLogoutInput {
                    session_id: Some(third_other_user.session_id),
                },
            )
            .await
            .unwrap();
        assert!(service.backend.current_snapshot().unwrap().is_none());
        assert!(
            !storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap()
                .auto_connect
        );
    })
    .await;
}

#[tokio::test]
async fn logout_reports_combined_cleanup_failure_and_blocks_immediate_auto_reconnect() {
    test_support::run(async |test| {
        let server = MockServer::start().await;
        let creds = FailingDeleteCredentials::default();
        let secrets = Arc::new(
            SecretStore::with_backend(test.root.path(), creds.clone())
                .unwrap()
                .boxed(),
        );
        let backend = Arc::new(BackendClient::new(secrets.clone()).unwrap());
        let url = ServerUrl::parse(&server.base_url).unwrap();
        let service = ServerService::new(backend.clone(), Some(url.clone()));
        assert!(
            service
                .started
                .set(Started {
                    url,
                    db: test.db.clone(),
                })
                .is_ok()
        );
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-combined-cleanup");

        // 无 server_connection 表时同时模拟凭据删除失败与数据库失败。
        backend
            .login(
                &server.base_url,
                "13800138000",
                &SecretString::from("secret-password"),
                None,
            )
            .await
            .unwrap();
        creds.fail_delete.store(true, AtomicOrdering::SeqCst);
        let err = service
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap_err();
        assert_eq!(err.code(), LOGOUT_CLEANUP_INCOMPLETE);
        assert!(backend.current_snapshot().unwrap().is_none());

        // 即使数据库中的 auto_connect 仍为 true 且刷新凭据残留，主动退出后的同进程 session_status 也绝不自动重连。
        setup_db(test).await;
        storage::upsert_connection(
            &test.db,
            owner_id,
            &ConnectionRow {
                server_url: server.base_url.clone(),
                mobile: "13800138000".to_owned(),
                user_id: Some("1024".to_owned()),
                auto_connect: true,
            },
        )
        .await
        .unwrap();
        server.clear_requests();
        let status = service.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Disconnected);
        assert!(status.session.is_none());
        assert!(
            server.requests().is_empty(),
            "主动退出后即使持久化失败残留 auto_connect=true，也不得触发自动恢复"
        );
    })
    .await;
}

#[tokio::test]
async fn concurrent_expired_session_status_cannot_disable_newer_login_auto_connect() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = Arc::new(build_service(test, &credentials, &server.base_url));
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-status-vs-login");

        service.login(&actor, login_input()).await.unwrap();
        server.set_reject_refresh_disabled(true);
        assert_eq!(
            service
                .backend
                .refresh_access_token()
                .await
                .unwrap_err()
                .code(),
            USER_DISABLED
        );
        // 此时 expired_notice 存在且库中 auto_connect 仍为 true。
        // 模拟另一并发 login 先抢占 restore_lock，旧 session_status 随后到达锁内重读。
        let lock_guard = service.restore_lock.lock().await;
        let status_service = service.clone();
        let status_actor = ExecutionContext::new(Actor::User(owner_id), "trace-old-status");
        let mut status_task =
            tokio::spawn(async move { status_service.session_status(&status_actor).await });
        tokio::task::yield_now().await;
        tokio::time::sleep(std::time::Duration::from_millis(30)).await;
        // 锁释放前，旧 session_status 绝不能在锁外提前关掉 auto_connect。
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap()
                .auto_connect,
            "session_status 不得在获取 restore_lock 前修改 auto_connect"
        );

        // 释放锁前直接完成一次新的登录状态建立（模拟新登录先获得 restore_lock 并持久化）。
        server.set_reject_refresh_disabled(false);
        let new_snapshot = service
            .backend
            .login_with_persist(
                &server.base_url,
                "13800138000",
                LoginCredential::Password {
                    password: &SecretString::from("secret-password"),
                    verification: None,
                },
                |canonical_url, user_id| {
                    let db = test.db.clone();
                    let row = ConnectionRow {
                        server_url: canonical_url.to_owned(),
                        mobile: "13800138000".to_owned(),
                        user_id: Some(user_id.to_owned()),
                        auto_connect: true,
                    };
                    async move { storage::upsert_connection(&db, owner_id, &row).await }
                },
            )
            .await
            .unwrap();
        drop(lock_guard);

        let status =
            match tokio::time::timeout(std::time::Duration::from_secs(5), &mut status_task).await {
                Ok(joined) => joined.unwrap().unwrap(),
                Err(_) => {
                    status_task.abort();
                    panic!("timed out waiting for concurrent session_status task");
                }
            };
        assert_eq!(status.state, ServerSessionState::Connected);
        assert_eq!(
            status.session.as_ref().unwrap().session_id,
            new_snapshot.session_id
        );
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap()
                .auto_connect,
            "旧 session_status 返回后新连接的 auto_connect 必须保持开启"
        );
    })
    .await;
}

#[tokio::test]
async fn login_persistence_failure_does_not_publish_session_or_overwrite_secret() {
    test_support::run(async |test| {
        // 故意不建 server_connection 表，模拟连接持久化写入失败。
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let secrets = Arc::new(
            SecretStore::with_backend(test.root.path(), credentials)
                .unwrap()
                .boxed(),
        );
        let backend = Arc::new(BackendClient::new(secrets.clone()).unwrap());
        let url = ServerUrl::parse(&server.base_url).unwrap();
        let service = ServerService::new(backend.clone(), Some(url.clone()));
        assert!(
            service
                .started
                .set(Started {
                    url,
                    db: test.db.clone(),
                })
                .is_ok()
        );
        let actor = ExecutionContext::new(Actor::User(Id::new()), "trace-login-db-fail");

        let err = service.login(&actor, login_input()).await.unwrap_err();
        assert_eq!(err.code(), INTERNAL_UNEXPECTED);
        assert!(
            backend.current_snapshot().unwrap().is_none(),
            "持久化失败后绝不能留下已发布内存会话"
        );
        let key = refresh_secret_key(&server.base_url, "13800138000");
        assert_eq!(
            secrets.get(&key).unwrap_err().code(),
            SECRET_NOT_FOUND,
            "持久化失败后应回滚本次写入的刷新凭据"
        );
    })
    .await;
}

#[tokio::test]
async fn login_without_refresh_cookie_does_not_persist_auto_connect_or_publish_session() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        server.state.lock().unwrap().omit_login_refresh_cookie = true;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &server.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-no-refresh-cookie");

        let err = service.login(&actor, login_input()).await.unwrap_err();
        assert_eq!(err.code(), PROTOCOL_INVALID);
        assert!(service.backend.current_snapshot().unwrap().is_none());
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .is_none(),
            "缺少刷新 Cookie 时不得写入连接记录或 auto_connect"
        );
    })
    .await;
}

#[tokio::test]
async fn offline_logout_when_db_read_fails_reports_incomplete_cleanup() {
    test_support::run(async |test| {
        // 故意不建 server_connection 表，模拟无活动会话时本地连接记录读取失败。
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let secrets = Arc::new(
            SecretStore::with_backend(test.root.path(), credentials)
                .unwrap()
                .boxed(),
        );
        let backend = Arc::new(BackendClient::new(secrets.clone()).unwrap());
        let url = ServerUrl::parse(&server.base_url).unwrap();
        let service = ServerService::new(backend.clone(), Some(url.clone()));
        assert!(
            service
                .started
                .set(Started {
                    url,
                    db: test.db.clone(),
                })
                .is_ok()
        );
        let key = refresh_secret_key(&server.base_url, "13800138000");
        secrets
            .set(&key, &SecretString::from("saved-refresh-cookie"))
            .unwrap();
        let actor = ExecutionContext::new(Actor::User(Id::new()), "trace-offline-db-read-fail");

        let err = service
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap_err();
        assert_eq!(err.code(), LOGOUT_CLEANUP_INCOMPLETE);
        assert!(
            secrets.get(&key).is_ok(),
            "读取不到本地连接记录时无法定位记住的凭据键，残留凭据须如实报告为清理不完整"
        );
    })
    .await;
}

#[tokio::test]
async fn logout_without_active_session_only_cleans_locally_when_subject_unverifiable_or_offline() {
    test_support::run(async |test| {
        setup_db(test).await;
        let server = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "trace-unverified-cold-logout");

        {
            let service = build_service(test, &credentials, &server.base_url);
            service.login(&actor, login_input()).await.unwrap();
        }
        // 抹掉数据库中的主体 user_id（模拟历史记录缺少主体），此时无法核验归属，不得猜身份发远端撤销。
        storage::upsert_connection(
            &test.db,
            owner_id,
            &ConnectionRow {
                server_url: server.base_url.clone(),
                mobile: "13800138000".to_owned(),
                user_id: None,
                auto_connect: true,
            },
        )
        .await
        .unwrap();
        server.clear_requests();

        let restarted = build_service(test, &credentials, &server.base_url);
        let outcome = restarted
            .logout(&actor, ServerLogoutInput::default())
            .await
            .unwrap();
        assert_eq!(outcome, ServerLogoutResult::RemoteUnconfirmed);
        assert!(server.requests().is_empty());
        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row.auto_connect);
        let key = refresh_secret_key(&server.base_url, "13800138000");
        assert_eq!(
            SecretStore::with_backend(test.root.path(), credentials.clone())
                .unwrap()
                .get(&key)
                .unwrap_err()
                .code(),
            SECRET_NOT_FOUND
        );

        // 重新登录后停服模拟离线退出：本机清理完成且返回 RemoteUnconfirmed。
        let active_service = build_service(test, &credentials, &server.base_url);
        let session = active_service.login(&actor, login_input()).await.unwrap();
        drop(server);

        let offline_outcome = active_service
            .logout(
                &actor,
                ServerLogoutInput {
                    session_id: Some(session.session_id.clone()),
                },
            )
            .await
            .unwrap();
        assert_eq!(offline_outcome, ServerLogoutResult::RemoteUnconfirmed);
        assert!(active_service.backend.current_snapshot().unwrap().is_none());
        let row_after = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row_after.auto_connect);

        // 重复退出同一离线会话仍幂等返回 RemoteUnconfirmed。
        let repeat_outcome = active_service
            .logout(
                &actor,
                ServerLogoutInput {
                    session_id: Some(session.session_id),
                },
            )
            .await
            .unwrap();
        assert_eq!(repeat_outcome, ServerLogoutResult::RemoteUnconfirmed);
    })
    .await;
}

#[tokio::test]
async fn migrated_connection_requires_an_independent_subject_before_restore() {
    test_support::run(async |test| {
        let initial = [
            deskbase_framework::migrations::MIGRATIONS,
            &migrations::MIGRATIONS[..1],
        ]
        .concat();
        test.upgrade(&initial, 1).await.unwrap();
        let server = MockServer::start().await;
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "restart");
        test.db
            .execute(
                &sea_query::Query::insert()
                    .into_table("server_connection")
                    .columns([
                        "owner_id",
                        "server_url",
                        "username",
                        "auto_connect",
                        "updated_at",
                    ])
                    .values_panic([
                        owner_id.into(),
                        server.base_url.clone().into(),
                        "13800138000".into(),
                        true.into(),
                        Timestamp::now().into(),
                    ])
                    .to_owned(),
            )
            .await
            .unwrap();
        setup_db(test).await;
        let credentials = MemoryCredentials::default();
        let secrets = SecretStore::with_backend(test.root.path(), credentials.clone()).unwrap();
        let key = refresh_secret_key(&server.base_url, "13800138000");
        let subjects = test
            .rows::<(Option<String>,)>("server_connection", &["user_id"])
            .await;
        assert_eq!(subjects, [(None,)]);
        let mut row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(row.user_id.is_none());
        // 新格式凭据已写入，但该行没有对应的主体提交。
        build_service(test, &credentials, &server.base_url)
            .login(
                &ExecutionContext::new(Actor::User(Id::new()), "other"),
                login_input(),
            )
            .await
            .unwrap();
        let bound = secrets.get(&key).unwrap();
        server.clear_requests();
        for subject in [None, Some(""), Some(" 1024"), Some("9999"), Some("1024")] {
            if let Some(value) = subject {
                row.user_id = Some(value.into());
                storage::upsert_connection(&test.db, owner_id, &row)
                    .await
                    .unwrap();
                if value == "1024" {
                    secrets
                        .set(
                            &key,
                            &SecretString::from(r#"{"name":"member_refresh","value":"old"}"#),
                        )
                        .unwrap();
                } else {
                    secrets.set(&key, &bound).unwrap();
                }
            }
            let service = build_service(test, &credentials, &server.base_url);
            for _ in 0..2 {
                let status = service.session_status(&actor).await.unwrap();
                assert_eq!(status.state, ServerSessionState::Disconnected);
                assert!(service.backend.current_snapshot().unwrap().is_none());
            }
            assert!(server.requests().is_empty());
            let stored = storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap();
            assert!(!stored.auto_connect);
            assert_eq!(stored.user_id, row.user_id);
        }
        build_service(test, &credentials, &server.base_url)
            .login(&actor, login_input())
            .await
            .unwrap();
        server.clear_requests();
        let status = build_service(test, &credentials, &server.base_url)
            .session_status(&actor)
            .await
            .unwrap();
        assert_eq!(status.state, ServerSessionState::Connected);
        assert_eq!(server.requests().len(), 2);
        // 连接记录在关自动恢复前被另一笔登录替换，不能改掉新绑定。
        row.user_id = None;
        assert_eq!(
            storage::disable_auto_connect(&test.db, owner_id, &row)
                .await
                .unwrap_err()
                .code(),
            deskbase_framework::error::DATA_VERSION_CONFLICT
        );
        assert!(
            storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap()
                .auto_connect
        );
    })
    .await;
}

#[tokio::test]
async fn queued_disconnect_does_not_revoke_a_new_login() {
    test_support::run(async |test| {
        setup_db(test).await;
        let target = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let service = build_service(test, &credentials, &target.base_url);
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "queued");
        for _ in 0..3 {
            let (login, logout, ()) =
                tokio::time::timeout(std::time::Duration::from_secs(5), async {
                    let guard = service.restore_lock.lock().await;
                    // 先后将登录、断开排入同一把 FIFO 锁，二者登记后才放行登录。
                    tokio::join!(biased;
                        service.login(&actor, login_input()),
                        service.logout(&actor, ServerLogoutInput::default()),
                        async { drop(guard); }
                    )
                })
                .await
                .unwrap();
            let fresh = login.unwrap();
            assert_eq!(logout.unwrap_err().code(), SESSION_EXPIRED);
            assert_eq!(
                service
                    .backend
                    .current_snapshot()
                    .unwrap()
                    .unwrap()
                    .session_id,
                fresh.session_id
            );
            let row = storage::load_connection(&test.db, owner_id)
                .await
                .unwrap()
                .unwrap();
            assert!(row.auto_connect);
            assert_eq!(row.server_url, target.base_url);
            assert!(
                target
                    .requests()
                    .iter()
                    .all(|r| !r.path.ends_with("/logout"))
            );
            let key = refresh_secret_key(&row.server_url, &row.mobile);
            assert!(
                SecretStore::with_backend(test.root.path(), credentials.clone())
                    .unwrap()
                    .get(&key)
                    .is_ok()
            );
        }
    })
    .await;
}

#[tokio::test]
async fn missing_subject_write_failure_or_zero_rows_never_publishes_a_session() {
    use deskbase_framework::db::migrate::Dialect;

    for action in ["RAISE(IGNORE)", "RAISE(ABORT, 'no update')"] {
        test_support::run_on(Dialect::Sqlite, async |test| {
            setup_db(test).await;
            let server = MockServer::start().await;
            let credentials = MemoryCredentials::default();
            let owner_id = Id::new();
            let actor = ExecutionContext::new(Actor::User(owner_id), "unpersisted");
            build_service(test, &credentials, &server.base_url)
                .login(&actor, login_input())
                .await
                .unwrap();
            test.raw("UPDATE server_connection SET user_id = NULL")
                .await;
            server.clear_requests();
            let trigger = format!(
                "CREATE TRIGGER reject_update BEFORE UPDATE ON server_connection \
                 BEGIN SELECT {action}; END"
            );
            test.raw(&trigger).await;
            let service = build_service(test, &credentials, &server.base_url);
            for _ in 0..2 {
                assert!(service.session_status(&actor).await.is_err());
                assert!(service.backend.current_snapshot().unwrap().is_none());
            }
            assert!(server.requests().is_empty());
            assert!(service.login(&actor, login_input()).await.is_err());
            assert!(service.backend.current_snapshot().unwrap().is_none());
        })
        .await;
    }
}

#[tokio::test]
async fn changed_product_address_forgets_old_secret_without_network_and_keeps_mobile() {
    test_support::run(async |test| {
        setup_db(test).await;
        let old = MockServer::start().await;
        let new = MockServer::start().await;
        let credentials = MemoryCredentials::default();
        let owner_id = Id::new();
        let actor = ExecutionContext::new(Actor::User(owner_id), "new-domain");
        build_service(test, &credentials, &old.base_url)
            .login(&actor, login_input())
            .await
            .unwrap();
        let key = refresh_secret_key(&old.base_url, "13800138000");
        let store = SecretStore::with_backend(test.root.path(), credentials.clone()).unwrap();
        assert!(store.get(&key).is_ok());
        old.clear_requests();
        let service = build_service(test, &credentials, &new.base_url);
        let status = service.session_status(&actor).await.unwrap();
        assert_eq!(status.state, ServerSessionState::Disconnected);
        assert_eq!(status.remembered_mobile.as_deref(), Some("13800138000"));
        assert_eq!(store.get(&key).unwrap_err().code(), SECRET_NOT_FOUND);
        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert!(!row.auto_connect);
        assert!(new.requests().is_empty());
        service.login(&actor, login_input()).await.unwrap();
        let row = storage::load_connection(&test.db, owner_id)
            .await
            .unwrap()
            .unwrap();
        assert_eq!(row.server_url, new.base_url);
        assert!(row.auto_connect);
        assert!(old.requests().is_empty());
    })
    .await;
}
