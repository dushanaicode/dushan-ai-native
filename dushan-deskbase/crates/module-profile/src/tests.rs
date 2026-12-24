use std::sync::Mutex;

use base64::{Engine as _, engine::general_purpose::STANDARD};
use deskbase_backend::{
    FILE_EMPTY, FILE_SIZE_EXCEEDED, FILE_TYPE_NOT_ALLOWED, MAX_AVATAR_BYTES, MOBILE_NOT_BOUND,
    PASSWORD_INVALID, PERMISSION_DENIED, PROTOCOL_INVALID, SMS_CODE_INVALID, validate_avatar_bytes,
};
use deskbase_framework::{
    actor::Actor,
    id::Id,
    secret::{MemoryCredentials, SecretStore},
    time::Timestamp,
};
use serde_json::json;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    sync::{Barrier, Notify},
    task::JoinHandle,
};

use super::*;

const TINY_PNG: &[u8] = &[
    0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A, 0x00, 0x00, 0x00, 0x0D, b'I', b'H', b'D', b'R',
    0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1F, 0x15, 0xC4,
    0x89,
];
const TINY_JPEG: &[u8] = &[0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x10, b'J', b'F', b'I', b'F'];
const TINY_GIF: &[u8] = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;";
const TINY_WEBP: &[u8] = b"RIFF\x12\x00\x00\x00WEBPVP8 \x06\x00\x00\x00";

#[derive(Clone, Debug)]
struct RecordedRequest {
    method: String,
    path: String,
    content_type: Option<String>,
    body: String,
    raw_body: Vec<u8>,
}

#[derive(Clone)]
enum AvatarMode {
    Png,
    SvgContentType,
    SvgSpoofedAsPng,
    NotFound,
    Oversized,
}

struct MockState {
    login_user_id: String,
    profile_payload: serde_json::Value,
    profile_get_error: Option<(i64, String)>,
    avatar_mode: AvatarMode,
    password_policy_not_found: bool,
    sms_send_error: Option<(i64, String)>,
    update_result: bool,
    password_update_result: bool,
    password_update_error: Option<(i64, String)>,
    online_devices_payload: serde_json::Value,
    kickout_result: bool,
    kickout_error: Option<(i64, String)>,
    avatar_upload_url: String,
    avatar_upload_error: Option<(i64, String)>,
    pause_on: Option<(String, String, Arc<Notify>, Arc<Barrier>)>,
    requests: Vec<RecordedRequest>,
}

impl Default for MockState {
    fn default() -> Self {
        Self {
            login_user_id: "1001".to_owned(),
            profile_payload: default_profile_payload("/files/avatar.png"),
            profile_get_error: None,
            avatar_mode: AvatarMode::Png,
            password_policy_not_found: false,
            sms_send_error: None,
            update_result: true,
            password_update_result: true,
            password_update_error: None,
            online_devices_payload: default_online_devices_payload(),
            kickout_result: true,
            kickout_error: None,
            avatar_upload_url: "/admin-api/infra/file/10/get/usage/avatar/uploaded.png".to_owned(),
            avatar_upload_error: None,
            pause_on: None,
            requests: Vec::new(),
        }
    }
}

fn default_online_devices_payload() -> serde_json::Value {
    json!([
        {
            "tokenId": "9001",
            "deviceName": "Windows 桌面端",
            "ipAddress": "127.0.0.1",
            "loginLocation": "本地",
            "browser": "Edge",
            "os": "Windows 11",
            "loginTime": "2026-12-10T08:00:00Z",
            "online": true,
            "isCurrent": true
        },
        {
            "tokenId": "9002",
            "deviceName": "Chrome 浏览器",
            "ipAddress": "10.0.0.8",
            "loginLocation": "上海",
            "browser": "Chrome",
            "os": "macOS",
            "loginTime": "2026-12-10T07:30:00Z",
            "online": true,
            "isCurrent": false
        }
    ])
}

fn default_profile_payload(avatar: &str) -> serde_json::Value {
    json!({
        "id": "1001",
        "nickname": "爱丽丝",
        "avatar": avatar,
        "mobile": "13800138000",
        "email": "alice@example.com",
        "sex": 2,
        "point": 320,
        "experience": 1580,
        "level": {
            "id": "2",
            "name": "黄金会员",
            "level": 3,
            "icon": "https://example.test/gold.png"
        }
    })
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
}

fn find_header_end(bytes: &[u8]) -> Option<usize> {
    bytes.windows(4).position(|window| window == b"\r\n\r\n")
}

async fn read_chunked_body(
    stream: &mut TcpStream,
    buffer: &mut Vec<u8>,
    mut cursor: usize,
) -> Option<Vec<u8>> {
    let mut decoded = Vec::new();
    let mut chunk = [0_u8; 4096];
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

async fn read_http_request(stream: &mut TcpStream) -> Option<RecordedRequest> {
    let mut buffer = Vec::new();
    let mut chunk = [0_u8; 4096];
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
    let head = String::from_utf8_lossy(&buffer[..header_end]);
    let mut lines = head.split("\r\n");
    let request_line = lines.next()?;
    let mut parts = request_line.split_whitespace();
    let method = parts.next()?.to_owned();
    let path = parts.next()?.to_owned();
    let mut content_length = 0_usize;
    let mut content_type = None;
    let mut is_chunked = false;
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            let trimmed = value.trim();
            if name.trim().eq_ignore_ascii_case("content-length") {
                content_length = trimmed.parse().unwrap_or(0);
            } else if name.trim().eq_ignore_ascii_case("content-type") {
                content_type = Some(trimmed.to_owned());
            } else if name.trim().eq_ignore_ascii_case("transfer-encoding")
                && trimmed.to_ascii_lowercase().contains("chunked")
            {
                is_chunked = true;
            }
        }
    }
    let body_start = header_end + 4;
    let raw_body = if is_chunked {
        read_chunked_body(stream, &mut buffer, body_start).await?
    } else {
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
    let body = String::from_utf8_lossy(&raw_body).into_owned();
    Some(RecordedRequest {
        method,
        path,
        content_type,
        body,
        raw_body,
    })
}

async fn write_response(
    stream: &mut TcpStream,
    status: &str,
    content_type: &str,
    extra_headers: &[String],
    body: &[u8],
) {
    let mut head = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n",
        body.len()
    );
    for header in extra_headers {
        head.push_str(header);
        head.push_str("\r\n");
    }
    head.push_str("\r\n");
    let _ = stream.write_all(head.as_bytes()).await;
    let _ = stream.write_all(body).await;
    let _ = stream.shutdown().await;
}

async fn write_json(
    stream: &mut TcpStream,
    status: &str,
    extra_headers: &[String],
    body: serde_json::Value,
) {
    let payload = body.to_string();
    write_response(
        stream,
        status,
        "application/json",
        extra_headers,
        payload.as_bytes(),
    )
    .await;
}

async fn handle_connection(mut stream: TcpStream, state: Arc<Mutex<MockState>>) {
    let Some(request) = read_http_request(&mut stream).await else {
        return;
    };
    let (
        login_user_id,
        profile_payload,
        profile_get_error,
        avatar_mode,
        password_policy_not_found,
        sms_send_error,
        update_result,
        password_update_result,
        password_update_error,
        online_devices_payload,
        kickout_result,
        kickout_error,
        avatar_upload_url,
        avatar_upload_error,
        pause_barrier,
    ) = {
        let mut guard = state.lock().unwrap();
        guard.requests.push(request.clone());
        let barrier = if let Some((ref method, ref path, ref notify, ref barrier)) = guard.pause_on
            && method == &request.method
            && path == &request.path
        {
            notify.notify_one();
            let barrier = barrier.clone();
            guard.pause_on = None;
            Some(barrier)
        } else {
            None
        };
        (
            guard.login_user_id.clone(),
            guard.profile_payload.clone(),
            guard.profile_get_error.clone(),
            guard.avatar_mode.clone(),
            guard.password_policy_not_found,
            guard.sms_send_error.clone(),
            guard.update_result,
            guard.password_update_result,
            guard.password_update_error.clone(),
            guard.online_devices_payload.clone(),
            guard.kickout_result,
            guard.kickout_error.clone(),
            guard.avatar_upload_url.clone(),
            guard.avatar_upload_error.clone(),
            barrier,
        )
    };
    if let Some(barrier) = pause_barrier {
        barrier.wait().await;
    }
    let expires_time = Timestamp::now().as_millis() + 3_600_000;

    match (request.method.as_str(), request.path.as_str()) {
        ("POST", "/app-api/member/auth/login") => {
            let cookie =
                "Set-Cookie: member_refresh=refresh-1; HttpOnly; Path=/app-api/member/auth; SameSite=Lax"
                    .to_owned();
            write_json(
                &mut stream,
                "200 OK",
                &[cookie],
                json!({
                    "code": 0,
                    "data": {
                        "userId": login_user_id,
                        "accessToken": "access-1",
                        "deletionCancelled": false,
                        "expiresTime": expires_time,
                        "openid": null
                    },
                    "message": "ok"
                }),
            )
            .await;
        }
        ("GET", "/app-api/member/user/get") => {
            if let Some((code, message)) = profile_get_error {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": code, "data": null, "message": message }),
                )
                .await;
            } else {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": profile_payload, "message": "ok" }),
                )
                .await;
            }
        }
        ("PUT", "/app-api/member/user/update") => {
            if update_result
                && let Ok(parsed) = serde_json::from_str::<serde_json::Value>(&request.body)
                && let Some(avatar) = parsed.get("avatar")
            {
                state.lock().unwrap().profile_payload["avatar"] = avatar.clone();
            }
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({ "code": 0, "data": update_result, "message": "ok" }),
            )
            .await;
        }
        ("POST", "/app-api/infra/file/avatar-upload") => {
            if let Some((code, message)) = avatar_upload_error {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": code, "data": null, "message": message }),
                )
                .await;
            } else {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": avatar_upload_url, "message": "ok" }),
                )
                .await;
            }
        }
        ("GET", "/app-api/member/level/list") => {
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0, "message": "ok", "data": [{"level": 5, "experience": 2100, "name": "铂金"}]
                }),
            )
            .await;
        }
        ("GET", "/app-api/member/point/record/page?page=2&pageSize=10") => {
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0, "message": "ok", "data": {"items": [{
                        "id": "9007199254740993", "point": -8,
                        "bizType": 2, "isDefaultTitle": true,
                        "title": "管理员修改", "createTime": "2026-12-09T08:00:00Z"
                    }], "total": 11}
                }),
            )
            .await;
        }
        ("GET", "/app-api/member/sign-in/record/get-summary") => {
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0, "message": "ok", "data": {"todaySignIn": false, "continuousDay": 0}
                }),
            )
            .await;
        }
        ("POST", "/app-api/member/sign-in/record/create") => {
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0, "message": "ok", "data": {"day": 1, "point": 0, "experience": 9}
                }),
            )
            .await;
        }
        ("GET", "/app-api/member/user/online-devices") => {
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({ "code": 0, "data": online_devices_payload, "message": "ok" }),
            )
            .await;
        }
        ("DELETE", path) if path.starts_with("/app-api/member/user/online-devices/") => {
            if let Some((code, message)) = kickout_error {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": code, "data": null, "message": message }),
                )
                .await;
            } else {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": kickout_result, "message": "ok" }),
                )
                .await;
            }
        }
        ("GET", "/app-api/member/auth/password-policy") => {
            if password_policy_not_found {
                write_json(
                    &mut stream,
                    "404 Not Found",
                    &[],
                    json!({ "code": 404, "data": null, "message": "not found" }),
                )
                .await;
            } else {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({
                        "code": 0,
                        "data": { "minLength": 8, "maxBytes": 72 },
                        "message": "ok"
                    }),
                )
                .await;
            }
        }
        ("POST", "/app-api/member/auth/send-member-sms-code") => {
            if let Some((code, message)) = sms_send_error {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": code, "data": null, "message": message }),
                )
                .await;
            } else {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": 6, "message": "ok" }),
                )
                .await;
            }
        }
        ("POST", "/app-api/member/user/request-deletion") => {
            write_json(
                &mut stream,
                "200 OK",
                &[],
                json!({ "code": 0, "data": true, "message": "ok" }),
            )
            .await;
        }
        ("PUT", "/app-api/member/user/update-password") => {
            if let Some((code, message)) = password_update_error {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": code, "data": null, "message": message }),
                )
                .await;
            } else {
                write_json(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": password_update_result, "message": "ok" }),
                )
                .await;
            }
        }
        ("GET", "/files/avatar.png")
        | ("GET", "/admin-api/infra/file/10/get/usage/avatar/uploaded.png") => {
            handle_avatar_response(&mut stream, avatar_mode).await;
        }
        _ => {
            write_json(
                &mut stream,
                "404 Not Found",
                &[],
                json!({ "code": 404, "data": null, "message": "not found" }),
            )
            .await;
        }
    }
}

async fn handle_avatar_response(stream: &mut TcpStream, mode: AvatarMode) {
    match mode {
        AvatarMode::Png => {
            write_response(stream, "200 OK", "image/png", &[], TINY_PNG).await;
        }
        AvatarMode::SvgContentType => {
            write_response(
                stream,
                "200 OK",
                "image/svg+xml",
                &[],
                b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
            )
            .await;
        }
        AvatarMode::SvgSpoofedAsPng => {
            write_response(
                stream,
                "200 OK",
                "image/png",
                &[],
                b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
            )
            .await;
        }
        AvatarMode::NotFound => {
            write_response(stream, "404 Not Found", "text/plain", &[], b"missing").await;
        }
        AvatarMode::Oversized => {
            let mut body = Vec::with_capacity(MAX_AVATAR_BYTES + 16);
            body.extend_from_slice(TINY_PNG);
            body.resize(MAX_AVATAR_BYTES + 16, 0);
            write_response(stream, "200 OK", "image/png", &[], &body).await;
        }
    }
}

async fn setup_authed_service(
    server: &MockServer,
) -> (tempfile::TempDir, ProfileService, ExecutionContext, String) {
    let dir = tempfile::tempdir().unwrap();
    let credentials = MemoryCredentials::default();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), credentials)
            .unwrap()
            .boxed(),
    );
    let backend = Arc::new(
        BackendClient::with_timeout(
            secrets,
            std::time::Duration::from_secs(2),
            std::time::Duration::from_secs(2),
        )
        .unwrap(),
    );
    let snapshot = backend
        .login(
            &server.base_url,
            "13800138000",
            &SecretString::from("OldPass1!"),
            None,
        )
        .await
        .unwrap();
    server.clear_requests();
    let service = ProfileService::new(backend);
    let actor = ExecutionContext::new(Actor::User(Id::new()), "profile-test");
    (dir, service, actor, snapshot.session_id)
}

fn setup_unauthed_service() -> (tempfile::TempDir, ProfileService, ExecutionContext) {
    let dir = tempfile::tempdir().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let service = ProfileService::new(Arc::new(BackendClient::new(secrets).unwrap()));
    let actor = ExecutionContext::new(Actor::User(Id::new()), "profile-unauthed");
    (dir, service, actor)
}

#[tokio::test]
async fn get_fetches_member_profile_and_encodes_relative_png_avatar() {
    let server = MockServer::start().await;
    let (_dir, service, actor, _session_id) = setup_authed_service(&server).await;

    let profile = service.get(&actor).await.unwrap();
    assert_eq!(profile.id, "1001");
    assert_eq!(profile.nickname.as_deref(), Some("爱丽丝"));
    assert_eq!(profile.email.as_deref(), Some("alice@example.com"));
    assert_eq!(profile.mobile.as_deref(), Some("13800138000"));
    assert_eq!(profile.sex, Some(2));
    assert_eq!(profile.point, 320);
    assert_eq!(profile.experience, 1580);
    let level = profile.level.as_ref().unwrap();
    assert_eq!(level.id, "2");
    assert_eq!(level.name, "黄金会员");
    assert_eq!(level.level, 3);
    assert_eq!(level.icon.as_deref(), Some("https://example.test/gold.png"));
    assert_eq!(
        profile.avatar_data_url,
        Some(format!(
            "data:image/png;base64,{}",
            STANDARD.encode(TINY_PNG)
        ))
    );

    let reqs = server.requests();
    assert_eq!(reqs[0].method, "GET");
    assert_eq!(reqs[0].path, "/app-api/member/user/get");

    // 绝对 http:// 头像地址同样会被下载并安全编码。
    let absolute_url = format!("{}/files/avatar.png", server.base_url);
    server.state.lock().unwrap().profile_payload = default_profile_payload(&absolute_url);
    let profile = service.get(&actor).await.unwrap();
    assert_eq!(
        profile.avatar_data_url,
        Some(format!(
            "data:image/png;base64,{}",
            STANDARD.encode(TINY_PNG)
        ))
    );
}

#[tokio::test]
async fn get_rejects_svg_oversized_and_404_avatars_without_failing_profile() {
    let server = MockServer::start().await;
    let (_dir, service, actor, _session_id) = setup_authed_service(&server).await;

    for mode in [
        AvatarMode::SvgContentType,
        AvatarMode::SvgSpoofedAsPng,
        AvatarMode::NotFound,
        AvatarMode::Oversized,
    ] {
        server.state.lock().unwrap().avatar_mode = mode;
        let profile = service.get(&actor).await.unwrap();
        assert_eq!(profile.id, "1001");
        assert!(profile.avatar_data_url.is_none());
    }

    let valid_inline = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG));
    server.state.lock().unwrap().profile_payload = default_profile_payload(&valid_inline);
    let profile = service.get(&actor).await.unwrap();
    assert_eq!(profile.avatar_data_url, Some(valid_inline));

    let inline_svg = format!(
        "data:image/svg+xml;base64,{}",
        STANDARD.encode(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>")
    );
    server.state.lock().unwrap().profile_payload = default_profile_payload(&inline_svg);
    let profile = service.get(&actor).await.unwrap();
    assert!(profile.avatar_data_url.is_none());
}

#[tokio::test]
async fn get_preserves_nullable_member_fields_from_backend() {
    let server = MockServer::start().await;
    let (_dir, service, actor, _session_id) = setup_authed_service(&server).await;

    server.state.lock().unwrap().profile_payload = json!({
        "id": "1001",
        "nickname": null,
        "avatar": "ftp://example.com/blocked.png",
        "mobile": null,
        "email": null,
        "sex": null,
        "point": 0,
        "experience": 0,
        "level": null
    });

    let profile = service.get(&actor).await.unwrap();
    assert_eq!(profile.id, "1001");
    assert!(profile.nickname.is_none());
    assert!(profile.mobile.is_none());
    assert!(profile.email.is_none());
    assert!(profile.sex.is_none());
    assert_eq!(profile.point, 0);
    assert_eq!(profile.experience, 0);
    assert!(profile.level.is_none());
    assert!(profile.avatar_data_url.is_none());
}

#[tokio::test]
async fn update_validates_member_whitelist_fields_and_sends_app_api_request() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    let bad_nickname = ProfileUpdateInput {
        session_id: session_id.clone(),
        nickname: Some("   ".to_owned()),
        avatar: None,
        sex: None,
    };
    let error = service.update(&actor, bad_nickname).await.unwrap_err();
    assert_eq!(error.code(), INPUT_INVALID);
    assert_eq!(
        error.params().get("path").map(String::as_str),
        Some("nickname")
    );

    let too_long_avatar = ProfileUpdateInput {
        session_id: session_id.clone(),
        nickname: None,
        avatar: Some("a".repeat(513)),
        sex: None,
    };
    let error = service.update(&actor, too_long_avatar).await.unwrap_err();
    assert_eq!(error.code(), INPUT_INVALID);
    assert_eq!(
        error.params().get("path").map(String::as_str),
        Some("avatar")
    );

    let bad_sex = ProfileUpdateInput {
        session_id: session_id.clone(),
        nickname: None,
        avatar: None,
        sex: Some(9),
    };
    let error = service.update(&actor, bad_sex).await.unwrap_err();
    assert_eq!(error.code(), INPUT_INVALID);
    assert_eq!(error.params().get("path").map(String::as_str), Some("sex"));
    assert!(server.requests().is_empty());

    // 清空头像时发送 avatar: null；未传字段则省略。
    server.state.lock().unwrap().profile_payload["nickname"] = json!("新昵称");
    server.state.lock().unwrap().profile_payload["avatar"] = serde_json::Value::Null;
    let first_write = service
        .update(
            &actor,
            ProfileUpdateInput {
                session_id: session_id.clone(),
                nickname: Some("  新昵称  ".to_owned()),
                avatar: Some("   ".to_owned()),
                sex: Some(1),
            },
        )
        .await
        .unwrap();
    let ProfileWriteResult::Synced { profile } = first_write else {
        panic!("expected Synced result after profile update");
    };
    assert_eq!(profile.nickname.as_deref(), Some("新昵称"));
    assert!(profile.avatar.is_none());

    let requests = server.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(requests[0].method, "PUT");
    assert_eq!(requests[0].path, "/app-api/member/user/update");
    assert_eq!(requests[1].method, "GET");
    assert_eq!(requests[1].path, "/app-api/member/user/get");
    let body: serde_json::Value = serde_json::from_str(&requests[0].body).unwrap();
    assert_eq!(
        body,
        json!({
            "nickname": "新昵称",
            "avatar": null,
            "sex": 1
        })
    );
    let snapshot = service.backend.current_snapshot().unwrap().unwrap();
    assert_eq!(snapshot.user.nickname.as_deref(), Some("新昵称"));
    assert!(snapshot.user.avatar.is_none());
    assert!(snapshot.user.avatar_data_url.is_none());

    server.clear_requests();
    let expected_png_url = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG));
    let second_write = service
        .update(
            &actor,
            ProfileUpdateInput {
                session_id,
                nickname: None,
                avatar: Some("  /files/avatar.png  ".to_owned()),
                sex: None,
            },
        )
        .await
        .unwrap();
    let ProfileWriteResult::Synced { profile } = second_write else {
        panic!("expected Synced result after avatar update");
    };
    assert_eq!(profile.avatar.as_deref(), Some("/files/avatar.png"));
    assert_eq!(profile.avatar_data_url, Some(expected_png_url.clone()));
    let requests = server.requests();
    assert_eq!(requests.len(), 3);
    assert_eq!(requests[0].method, "PUT");
    assert_eq!(requests[0].path, "/app-api/member/user/update");
    assert_eq!(requests[1].method, "GET");
    assert_eq!(requests[1].path, "/app-api/member/user/get");
    assert_eq!(requests[2].method, "GET");
    assert_eq!(requests[2].path, "/files/avatar.png");
    let body: serde_json::Value = serde_json::from_str(&requests[0].body).unwrap();
    assert_eq!(body, json!({ "avatar": "/files/avatar.png" }));
    let snapshot = service.backend.current_snapshot().unwrap().unwrap();
    assert_eq!(snapshot.user.avatar.as_deref(), Some("/files/avatar.png"));
    assert_eq!(snapshot.user.avatar_data_url, Some(expected_png_url));
}

#[tokio::test]
async fn password_policy_handles_200_404_and_missing_session() {
    let server = MockServer::start().await;
    let (_dir, service, actor, _session_id) = setup_authed_service(&server).await;

    let policy = service.password_policy(&actor).await.unwrap().unwrap();
    assert_eq!(policy.min_length, 8);
    assert_eq!(policy.max_bytes, 72);

    server.state.lock().unwrap().password_policy_not_found = true;
    let missing = service.password_policy(&actor).await.unwrap();
    assert!(missing.is_none());

    let (_dir2, unauthed, actor2) = setup_unauthed_service();
    let error = unauthed.password_policy(&actor2).await.unwrap_err();
    assert_eq!(error.code(), SESSION_EXPIRED);
}

#[tokio::test]
async fn send_password_sms_code_sends_scene_3_and_maps_errors() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    for bad_session_id in ["", "   ", "0", "abc"] {
        let invalid_err = service
            .send_password_sms_code(
                &actor,
                ProfilePasswordSmsSendInput {
                    session_id: bad_session_id.to_owned(),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(invalid_err.code(), INPUT_INVALID);
        assert_eq!(
            invalid_err.params().get("path").map(String::as_str),
            Some("sessionId")
        );
    }
    assert!(server.requests().is_empty());

    let code_len = service
        .send_password_sms_code(
            &actor,
            ProfilePasswordSmsSendInput {
                session_id: session_id.clone(),
            },
        )
        .await
        .unwrap();
    assert_eq!(code_len, 6);

    let req = server.requests().pop().unwrap();
    assert_eq!(req.method, "POST");
    assert_eq!(req.path, "/app-api/member/auth/send-member-sms-code");
    let body: serde_json::Value = serde_json::from_str(&req.body).unwrap();
    assert_eq!(body, json!({ "scene": 3 }));

    server.state.lock().unwrap().sms_send_error =
        Some((1_003_001_001, "手机号未注册会员".to_owned()));
    let error = service
        .send_password_sms_code(
            &actor,
            ProfilePasswordSmsSendInput {
                session_id: session_id.clone(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(error.code(), MOBILE_NOT_BOUND);
}

#[tokio::test]
async fn send_password_sms_code_rejects_server_switch_user_switch_and_same_user_relogin_with_zero_requests()
 {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_1) = setup_authed_service(&server).await;

    // 1. 同人重登：旧 sessionId 立即返回 SESSION_EXPIRED 且零外呼。
    let session_2 = service
        .backend
        .login(
            &server.base_url,
            "13800138000",
            &SecretString::from("OldPass1!"),
            None,
        )
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_1, session_2);
    server.clear_requests();
    assert_eq!(
        service
            .send_password_sms_code(
                &actor,
                ProfilePasswordSmsSendInput {
                    session_id: session_1,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(server.requests().is_empty());

    // 2. 同服换人：旧 sessionId 立即返回 SESSION_EXPIRED 且零外呼。
    {
        let mut guard = server.state.lock().unwrap();
        guard.login_user_id = "2002".to_owned();
        guard.profile_payload["id"] = json!("2002");
    }
    let session_3 = service
        .backend
        .login(
            &server.base_url,
            "13900139000",
            &SecretString::from("OtherPass1!"),
            None,
        )
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_2, session_3);
    server.clear_requests();
    assert_eq!(
        service
            .send_password_sms_code(
                &actor,
                ProfilePasswordSmsSendInput {
                    session_id: session_2,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(server.requests().is_empty());

    // 3. 换服：旧服的 sessionId 立即返回 SESSION_EXPIRED，且对新旧服务器均零外呼。
    let other_server = MockServer::start().await;
    {
        let mut guard = other_server.state.lock().unwrap();
        guard.login_user_id = "3003".to_owned();
        guard.profile_payload["id"] = json!("3003");
    }
    let session_4 = service
        .backend
        .login(
            &other_server.base_url,
            "13900139000",
            &SecretString::from("Server2Pass1!"),
            None,
        )
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_3, session_4);
    server.clear_requests();
    other_server.clear_requests();
    assert_eq!(
        service
            .send_password_sms_code(
                &actor,
                ProfilePasswordSmsSendInput {
                    session_id: session_3,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(server.requests().is_empty());
    assert!(other_server.requests().is_empty());
}

#[tokio::test]
async fn update_password_validates_sms_code_forwards_payload_and_maps_errors() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    for bad_code in ["", "123", "1234567", "12ab"] {
        let invalid_err = service
            .update_password(
                &actor,
                ProfilePasswordUpdateInput {
                    session_id: session_id.clone(),
                    code: bad_code.to_owned(),
                    password: "NewPass123!".to_owned(),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(invalid_err.code(), INPUT_INVALID);
        assert_eq!(
            invalid_err.params().get("path").map(String::as_str),
            Some("code")
        );
    }

    let empty_pass = service
        .update_password(
            &actor,
            ProfilePasswordUpdateInput {
                session_id: session_id.clone(),
                code: "123456".to_owned(),
                password: String::new(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(empty_pass.code(), INPUT_INVALID);
    assert_eq!(
        empty_pass.params().get("path").map(String::as_str),
        Some("password")
    );
    assert!(server.requests().is_empty());

    service
        .update_password(
            &actor,
            ProfilePasswordUpdateInput {
                session_id: session_id.clone(),
                code: " 123456 ".to_owned(),
                password: "NewPass123!".to_owned(),
            },
        )
        .await
        .unwrap();

    let req = server.requests().pop().unwrap();
    assert_eq!(req.method, "PUT");
    assert_eq!(req.path, "/app-api/member/user/update-password");
    let body: serde_json::Value = serde_json::from_str(&req.body).unwrap();
    assert_eq!(body, json!({ "password": "NewPass123!", "code": "123456" }));

    server.state.lock().unwrap().password_update_error =
        Some((1_002_003_013, "新密码必须包含大小写字母和数字".to_owned()));
    let error = service
        .update_password(
            &actor,
            ProfilePasswordUpdateInput {
                session_id: session_id.clone(),
                code: "123456".to_owned(),
                password: "weak".to_owned(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(error.code(), PASSWORD_INVALID);
    assert_eq!(
        error.params().get("serverCode").map(String::as_str),
        Some("1002003013")
    );
    assert!(!error.params().contains_key("serverMessage"));

    server.state.lock().unwrap().password_update_error =
        Some((1_002_014_006, "验证码不正确".to_owned()));
    let error = service
        .update_password(
            &actor,
            ProfilePasswordUpdateInput {
                session_id,
                code: "654321".to_owned(),
                password: "NewPass123!".to_owned(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(error.code(), SMS_CODE_INVALID);
}

#[tokio::test]
async fn points_and_sign_in_bind_to_member_endpoints_and_reject_stale_writes() {
    let server = MockServer::start().await;
    let (_dir, service, _, session_id) = setup_authed_service(&server).await;
    for (page, page_size) in [(0, 10), (1, 0), (1, 101)] {
        let err = service
            .point_page(ProfilePointPageInput { page, page_size })
            .await
            .unwrap_err();
        assert_eq!(err.code(), INPUT_INVALID);
    }
    let err = service
        .sign_in(ProfileSessionInput {
            session_id: format!("{session_id}0"),
        })
        .await
        .unwrap_err();
    assert_eq!(err.code(), SESSION_EXPIRED);
    assert!(server.requests().is_empty());

    let levels = service.levels().await.unwrap();
    assert_eq!((levels[0].level, levels[0].experience), (5, 2100));
    let page = service
        .point_page(ProfilePointPageInput {
            page: 2,
            page_size: 10,
        })
        .await
        .unwrap();
    assert_eq!(page.total, 11);
    assert_eq!(page.items[0].id, "9007199254740993");
    assert_eq!(page.items[0].point, -8);
    assert_eq!(page.items[0].biz_type, 2);
    assert!(page.items[0].is_default_title);
    assert_eq!(page.items[0].title, "管理员修改");
    let summary = service.sign_in_summary().await.unwrap();
    assert!(!summary.today_sign_in);
    assert_eq!(summary.continuous_day, 0);
    let reward = service
        .sign_in(ProfileSessionInput { session_id })
        .await
        .unwrap();
    assert_eq!((reward.day, reward.point, reward.experience), (1, 0, 9));
    assert_eq!(server.requests().len(), 4);
}

#[tokio::test]
async fn kickout_others_binds_to_session_and_requires_one_confirmed_delete() {
    let server = MockServer::start().await;
    let (_dir, service, _, session_id) = setup_authed_service(&server).await;
    let stale = service
        .kickout_other_devices(ProfileSessionInput {
            session_id: format!("{session_id}0"),
        })
        .await
        .unwrap_err();
    assert_eq!(stale.code(), SESSION_EXPIRED);
    assert!(server.requests().is_empty());

    service
        .kickout_other_devices(ProfileSessionInput {
            session_id: session_id.clone(),
        })
        .await
        .unwrap();
    let requests = server.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].method, "DELETE");
    assert_eq!(
        requests[0].path,
        "/app-api/member/user/online-devices/others"
    );

    server.state.lock().unwrap().kickout_result = false;
    let rejected = service
        .kickout_other_devices(ProfileSessionInput { session_id })
        .await
        .unwrap_err();
    assert_eq!(rejected.code(), PROTOCOL_INVALID);
}

#[tokio::test]
async fn online_devices_and_kickout_call_member_endpoints_and_enforce_guards() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    let devices = service.online_devices(&actor).await.unwrap();
    assert_eq!(devices.len(), 2);
    assert_eq!(devices[0].token_id, "9001");
    assert_eq!(devices[0].device_name.as_deref(), Some("Windows 桌面端"));
    assert!(devices[0].is_current);
    assert!(devices[0].online);
    assert_eq!(devices[1].token_id, "9002");
    assert!(!devices[1].is_current);
    assert_eq!(server.requests().len(), 1);
    assert_eq!(server.requests()[0].method, "GET");
    assert_eq!(
        server.requests()[0].path,
        "/app-api/member/user/online-devices"
    );

    // 非法 tokenId 在本机直接拦截，不发请求
    server.clear_requests();
    for bad in ["", "   ", "9002/../admin", &"1".repeat(33)] {
        let bad_token = service
            .kickout_device(
                &actor,
                KickoutDeviceInput {
                    session_id: session_id.clone(),
                    token_id: bad.to_owned(),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(bad_token.code(), INPUT_INVALID);
        assert_eq!(
            bad_token.params().get("path").map(String::as_str),
            Some("tokenId")
        );
    }
    assert!(server.requests().is_empty());

    // 禁止下线当前设备：查列表后直接拒绝，不发 DELETE
    let current_err = service
        .kickout_device(
            &actor,
            KickoutDeviceInput {
                session_id: session_id.clone(),
                token_id: "9001".to_owned(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(current_err.code(), INPUT_INVALID);
    assert_eq!(
        current_err.params().get("path").map(String::as_str),
        Some("tokenId")
    );
    assert_eq!(server.requests().len(), 1);
    assert_eq!(server.requests()[0].method, "GET");

    // 正常下线其他设备
    server.clear_requests();
    service
        .kickout_device(
            &actor,
            KickoutDeviceInput {
                session_id: session_id.clone(),
                token_id: " 9002 ".to_owned(),
            },
        )
        .await
        .unwrap();
    let reqs = server.requests();
    assert_eq!(reqs.len(), 2);
    assert_eq!(reqs[0].method, "GET");
    assert_eq!(reqs[0].path, "/app-api/member/user/online-devices");
    assert_eq!(reqs[1].method, "DELETE");
    assert_eq!(reqs[1].path, "/app-api/member/user/online-devices/9002");

    // 非本人设备（1_002_003_012）映射为 PERMISSION_DENIED
    server.state.lock().unwrap().kickout_error =
        Some((1_002_003_012, "无权操作他人设备".to_owned()));
    let not_owner = service
        .kickout_device(
            &actor,
            KickoutDeviceInput {
                session_id,
                token_id: "9002".to_owned(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(not_owner.code(), PERMISSION_DENIED);
    assert_eq!(
        not_owner.params().get("serverCode").map(String::as_str),
        Some("1002003012")
    );
    assert!(!not_owner.params().contains_key("serverMessage"));

    // 未登录直接返回 SESSION_EXPIRED
    let (_dir2, unauthed, actor2) = setup_unauthed_service();
    assert_eq!(
        unauthed.online_devices(&actor2).await.unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        unauthed
            .kickout_device(
                &actor2,
                KickoutDeviceInput {
                    session_id: "1".to_owned(),
                    token_id: "9002".to_owned(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
}

#[tokio::test]
async fn upload_avatar_validates_locally_before_sending_any_request() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    let empty_err = service
        .upload_avatar(&actor, &session_id, Vec::new())
        .await
        .unwrap_err();
    assert_eq!(empty_err.code(), FILE_EMPTY);

    let mut oversized = Vec::with_capacity(MAX_AVATAR_BYTES + 1);
    oversized.extend_from_slice(TINY_PNG);
    oversized.resize(MAX_AVATAR_BYTES + 1, 0);
    let size_err = service
        .upload_avatar(&actor, &session_id, oversized)
        .await
        .unwrap_err();
    assert_eq!(size_err.code(), FILE_SIZE_EXCEEDED);

    for bad_bytes in [
        b"plain text".as_slice(),
        b"<svg xmlns='http://www.w3.org/2000/svg'></svg>".as_slice(),
    ] {
        let type_err = service
            .upload_avatar(&actor, &session_id, bad_bytes.to_vec())
            .await
            .unwrap_err();
        assert_eq!(type_err.code(), FILE_TYPE_NOT_ALLOWED);
    }
    assert!(server.requests().is_empty());

    // 支持 PNG/JPEG/GIF/WebP 魔数识别
    assert_eq!(validate_avatar_bytes(TINY_PNG).unwrap(), "image/png");
    assert_eq!(validate_avatar_bytes(TINY_JPEG).unwrap(), "image/jpeg");
    assert_eq!(validate_avatar_bytes(TINY_GIF).unwrap(), "image/gif");
    assert_eq!(validate_avatar_bytes(TINY_WEBP).unwrap(), "image/webp");

    let (_dir2, unauthed, actor2) = setup_unauthed_service();
    let unauthed_err = unauthed
        .upload_avatar(&actor2, "1", TINY_PNG.to_vec())
        .await
        .unwrap_err();
    assert_eq!(unauthed_err.code(), SESSION_EXPIRED);
}

#[tokio::test]
async fn upload_avatar_uploads_multipart_updates_profile_refreshes_session_and_maps_errors() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    let ProfileWriteResult::Synced { profile: updated } = service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap()
    else {
        panic!("expected Synced result after upload_avatar");
    };
    assert_eq!(
        updated.avatar.as_deref(),
        Some("/admin-api/infra/file/10/get/usage/avatar/uploaded.png")
    );
    let expected_data_url = format!("data:image/png;base64,{}", STANDARD.encode(TINY_PNG));
    assert_eq!(
        updated.avatar_data_url.as_deref(),
        Some(expected_data_url.as_str())
    );

    let snapshot = service.backend.current_snapshot().unwrap().unwrap();
    assert_eq!(
        snapshot.user.avatar.as_deref(),
        Some("/admin-api/infra/file/10/get/usage/avatar/uploaded.png")
    );
    assert_eq!(
        snapshot.user.avatar_data_url.as_deref(),
        Some(expected_data_url.as_str())
    );

    let reqs = server.requests();
    assert_eq!(reqs.len(), 4);
    assert_eq!(reqs[0].method, "POST");
    assert_eq!(reqs[0].path, "/app-api/infra/file/avatar-upload");
    assert!(
        reqs[0]
            .content_type
            .as_deref()
            .is_some_and(|ct| ct.starts_with("multipart/form-data; boundary="))
    );
    assert!(reqs[0].body.contains("name=\"file\""));
    assert!(reqs[0].body.contains("filename=\"avatar.png\""));
    assert!(reqs[0].body.contains("Content-Type: image/png"));
    assert!(
        reqs[0]
            .raw_body
            .windows(TINY_PNG.len())
            .any(|window| window == TINY_PNG)
    );

    assert_eq!(reqs[1].method, "PUT");
    assert_eq!(reqs[1].path, "/app-api/member/user/update");
    assert_eq!(
        serde_json::from_str::<serde_json::Value>(&reqs[1].body).unwrap(),
        json!({ "avatar": "/admin-api/infra/file/10/get/usage/avatar/uploaded.png" })
    );
    assert_eq!(reqs[2].method, "GET");
    assert_eq!(reqs[2].path, "/app-api/member/user/get");
    assert_eq!(reqs[3].method, "GET");
    assert_eq!(
        reqs[3].path,
        "/admin-api/infra/file/10/get/usage/avatar/uploaded.png"
    );

    // 上传成功但头像公开下载失败时，资料与会话快照的 avatar_data_url 均安全回退为 None
    server.clear_requests();
    server.state.lock().unwrap().avatar_mode = AvatarMode::NotFound;
    let ProfileWriteResult::Synced {
        profile: missing_avatar,
    } = service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap()
    else {
        panic!("expected Synced result when avatar download returns 404");
    };
    assert_eq!(
        missing_avatar.avatar.as_deref(),
        Some("/admin-api/infra/file/10/get/usage/avatar/uploaded.png")
    );
    assert!(missing_avatar.avatar_data_url.is_none());
    let missing_snapshot = service.backend.current_snapshot().unwrap().unwrap();
    assert!(missing_snapshot.user.avatar_data_url.is_none());
    server.state.lock().unwrap().avatar_mode = AvatarMode::Png;

    // 后端返回异常空地址时拒绝写入会员资料
    server.clear_requests();
    server.state.lock().unwrap().avatar_upload_url = "   ".to_owned();
    let proto_err = service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap_err();
    assert_eq!(proto_err.code(), PROTOCOL_INVALID);
    assert_eq!(server.requests().len(), 1);

    // 后端文件业务码按映射透传
    server.state.lock().unwrap().avatar_upload_error =
        Some((1_001_003_003, "头像格式不支持".to_owned()));
    let backend_type_err = service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap_err();
    assert_eq!(backend_type_err.code(), FILE_TYPE_NOT_ALLOWED);

    server.state.lock().unwrap().avatar_upload_error =
        Some((1_001_003_004, "文件超过大小上限".to_owned()));
    let backend_size_err = service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap_err();
    assert_eq!(backend_size_err.code(), FILE_SIZE_EXCEEDED);
}

#[tokio::test]
async fn upload_avatar_derives_fixed_multipart_filename_from_detected_mime() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap();
    let png_upload = server
        .requests()
        .into_iter()
        .find(|req| req.path == "/app-api/infra/file/avatar-upload")
        .unwrap();
    assert_eq!(
        extract_multipart_filename(&png_upload.body).as_deref(),
        Some("avatar.png")
    );

    server.clear_requests();
    service
        .upload_avatar(&actor, &session_id, TINY_JPEG.to_vec())
        .await
        .unwrap();
    let jpeg_upload = server
        .requests()
        .into_iter()
        .find(|req| req.path == "/app-api/infra/file/avatar-upload")
        .unwrap();
    assert_eq!(
        extract_multipart_filename(&jpeg_upload.body).as_deref(),
        Some("avatar.jpg")
    );
}

#[tokio::test]
async fn get_rejects_mismatched_subject_and_session_switch_during_avatar_download() {
    let server = MockServer::start().await;
    let (_dir, service, actor, _session_id) = setup_authed_service(&server).await;

    server.state.lock().unwrap().profile_payload["id"] = json!("2002");
    assert_eq!(
        service.get(&actor).await.unwrap_err().code(),
        PROTOCOL_INVALID
    );
    server.state.lock().unwrap().profile_payload["id"] = json!("1001");

    // 下载头像期间发生会话切换时，下载使用原请求绑定的服务器地址，并在返回前拒绝过时结果。
    let other_server = MockServer::start().await;
    other_server.state.lock().unwrap().login_user_id = "2002".to_owned();
    other_server.state.lock().unwrap().profile_payload = json!({
        "id": "2002",
        "nickname": "鲍勃",
        "avatar": null,
        "mobile": "13900139000",
        "email": null,
        "sex": 1,
        "point": 0,
        "experience": 0,
        "level": null
    });

    let notify = Arc::new(Notify::new());
    let barrier = Arc::new(Barrier::new(2));
    server.state.lock().unwrap().pause_on = Some((
        "GET".to_owned(),
        "/files/avatar.png".to_owned(),
        notify.clone(),
        barrier.clone(),
    ));

    let service = Arc::new(service);
    let get_service = service.clone();
    let get_actor = ExecutionContext::new(actor.actor, "get-race");
    let get_task = tokio::spawn(async move { get_service.get(&get_actor).await });
    notify.notified().await;

    service
        .backend
        .login(
            &other_server.base_url,
            "13900139000",
            &SecretString::from("OtherPass1!"),
            None,
        )
        .await
        .unwrap();
    barrier.wait().await;

    assert_eq!(get_task.await.unwrap().unwrap_err().code(), SESSION_EXPIRED);
    assert!(
        !other_server
            .requests()
            .iter()
            .any(|req| req.path == "/files/avatar.png")
    );
}

#[tokio::test]
async fn mutation_endpoints_reject_false_boolean_results_as_protocol_invalid() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    server.state.lock().unwrap().update_result = false;
    assert_eq!(
        service
            .update(
                &actor,
                ProfileUpdateInput {
                    session_id: session_id.clone(),
                    nickname: Some("新昵称".to_owned()),
                    avatar: None,
                    sex: None,
                },
            )
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert_eq!(server.requests().len(), 1);
    assert_eq!(server.requests()[0].method, "PUT");

    server.clear_requests();
    assert_eq!(
        service
            .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    assert_eq!(server.requests().len(), 2);
    assert_eq!(
        server.requests()[0].path,
        "/app-api/infra/file/avatar-upload"
    );
    assert_eq!(server.requests()[1].path, "/app-api/member/user/update");
    server.state.lock().unwrap().update_result = true;

    server.state.lock().unwrap().password_update_result = false;
    assert_eq!(
        service
            .update_password(
                &actor,
                ProfilePasswordUpdateInput {
                    session_id: session_id.clone(),
                    code: "123456".to_owned(),
                    password: "NewPass123!".to_owned(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
    server.state.lock().unwrap().password_update_result = true;

    server.state.lock().unwrap().kickout_result = false;
    assert_eq!(
        service
            .kickout_device(
                &actor,
                KickoutDeviceInput {
                    session_id,
                    token_id: "9002".to_owned(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        PROTOCOL_INVALID
    );
}

#[tokio::test]
async fn cross_step_profile_operations_reject_session_switch_and_same_user_relogin() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_1) = setup_authed_service(&server).await;
    let service = Arc::new(service);

    // 1. 头像上传完成后同人重登（同一 userId 但新 session_id），旧步骤不得继续发 PUT /member/user/update。
    let upload_notify = Arc::new(Notify::new());
    let upload_barrier = Arc::new(Barrier::new(2));
    server.state.lock().unwrap().pause_on = Some((
        "POST".to_owned(),
        "/app-api/infra/file/avatar-upload".to_owned(),
        upload_notify.clone(),
        upload_barrier.clone(),
    ));

    let upload_service = service.clone();
    let upload_actor = ExecutionContext::new(actor.actor, "upload-race");
    let upload_sid = session_1.clone();
    let upload_task = tokio::spawn(async move {
        upload_service
            .upload_avatar(&upload_actor, &upload_sid, TINY_PNG.to_vec())
            .await
    });
    upload_notify.notified().await;

    let session_2 = service
        .backend
        .login(
            &server.base_url,
            "13800138000",
            &SecretString::from("OldPass1!"),
            None,
        )
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_1, session_2);
    upload_barrier.wait().await;

    assert_eq!(
        upload_task.await.unwrap().unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert!(
        !server
            .requests()
            .iter()
            .any(|req| req.method == "PUT" && req.path == "/app-api/member/user/update")
    );
    assert_eq!(
        service
            .backend
            .current_snapshot()
            .unwrap()
            .unwrap()
            .session_id,
        session_2
    );

    // 2. 踢出设备查完列表后发生换人，旧步骤不得对新会话发 DELETE。
    server.clear_requests();
    let kick_notify = Arc::new(Notify::new());
    let kick_barrier = Arc::new(Barrier::new(2));
    server.state.lock().unwrap().pause_on = Some((
        "GET".to_owned(),
        "/app-api/member/user/online-devices".to_owned(),
        kick_notify.clone(),
        kick_barrier.clone(),
    ));

    let kick_service = service.clone();
    let kick_actor = ExecutionContext::new(actor.actor, "kick-race");
    let kick_sid = session_2.clone();
    let kick_task = tokio::spawn(async move {
        kick_service
            .kickout_device(
                &kick_actor,
                KickoutDeviceInput {
                    session_id: kick_sid,
                    token_id: "9002".to_owned(),
                },
            )
            .await
    });
    kick_notify.notified().await;

    {
        let mut guard = server.state.lock().unwrap();
        guard.login_user_id = "2002".to_owned();
        guard.profile_payload["id"] = json!("2002");
    }
    let session_3 = service
        .backend
        .login(
            &server.base_url,
            "13900139000",
            &SecretString::from("OtherPass1!"),
            None,
        )
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_2, session_3);
    kick_barrier.wait().await;

    assert_eq!(
        kick_task.await.unwrap().unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert!(!server.requests().iter().any(|req| req.method == "DELETE"
        && req.path.starts_with("/app-api/member/user/online-devices/")));

    // 3. 过时的 session_id 在 verify_session_id / update / update_password 均立即拦截。
    server.clear_requests();
    assert_eq!(
        service.verify_session_id(&session_1).unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service
            .update(
                &actor,
                ProfileUpdateInput {
                    session_id: session_1.clone(),
                    nickname: Some("陈旧写入".to_owned()),
                    avatar: None,
                    sex: None,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service
            .update_password(
                &actor,
                ProfilePasswordUpdateInput {
                    session_id: session_1,
                    code: "123456".to_owned(),
                    password: "NewPass123!".to_owned(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(server.requests().is_empty());
}

fn extract_multipart_filename(body: &str) -> Option<String> {
    let marker = "filename=\"";
    let start = body.find(marker)? + marker.len();
    let rest = &body[start..];
    let end = rest.find('"')?;
    Some(rest[..end].to_owned())
}

#[tokio::test]
async fn get_rejects_out_of_range_sex_as_protocol_invalid() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    server.state.lock().unwrap().profile_payload["sex"] = json!(9);
    let err = service.get(&actor).await.unwrap_err();
    assert_eq!(err.code(), PROTOCOL_INVALID);
    let get_reqs = server.requests();
    assert_eq!(
        get_reqs.len(),
        1,
        "非法 sex 必须在发起头像下载前即拒绝，不得发多余外呼"
    );
    assert_eq!(get_reqs[0].path, "/app-api/member/user/get");

    // 写后单次 GET 刷新返回非法 sex 同样在头像下载前即报错。
    server.clear_requests();
    let write_res = service
        .update(
            &actor,
            ProfileUpdateInput {
                session_id,
                nickname: Some("新昵称".to_owned()),
                avatar: None,
                sex: None,
            },
        )
        .await
        .unwrap();
    let ProfileWriteResult::RefreshFailed { error } = write_res else {
        panic!("expected RefreshFailed when post-write GET returns invalid sex");
    };
    assert_eq!(error.code, PROTOCOL_INVALID.as_str());
    let update_reqs = server.requests();
    assert_eq!(update_reqs.len(), 2);
    assert_eq!(update_reqs[0].path, "/app-api/member/user/update");
    assert_eq!(update_reqs[1].path, "/app-api/member/user/get");
}

#[tokio::test]
async fn refresh_failed_writes_trace_id_and_redacted_error_to_persistent_log() {
    let server = MockServer::start().await;
    let (dir, service, actor, session_id) = setup_authed_service(&server).await;

    server.state.lock().unwrap().profile_get_error =
        Some((500, "RAW_REFRESH_FAILURE_SENTINEL".to_owned()));
    let (update_res, update_log) =
        deskbase_framework::logging::capture_test_logs(dir.path(), || {
            service.update(
                &actor,
                ProfileUpdateInput {
                    session_id: session_id.clone(),
                    nickname: Some("写后日志校验".to_owned()),
                    avatar: None,
                    sex: None,
                },
            )
        })
        .await
        .unwrap();
    let ProfileWriteResult::RefreshFailed { error } = update_res.unwrap() else {
        panic!("expected RefreshFailed");
    };
    assert_eq!(error.trace_id, actor.trace_id);
    assert!(
        update_log.contains(&actor.trace_id),
        "持久日志必须包含 RefreshFailed 的 trace_id，实际：{update_log}"
    );
    assert!(update_log.contains("backend.server.error"));
    assert!(update_log.contains("500"));
    assert!(!update_log.contains("RAW_REFRESH_FAILURE_SENTINEL"));

    let avatar_dir = tempfile::tempdir().unwrap();
    let avatar_actor = ExecutionContext::new(actor.actor, "avatar-refresh-log-trace");
    let (avatar_res, avatar_log) =
        deskbase_framework::logging::capture_test_logs(avatar_dir.path(), || {
            service.upload_avatar(&avatar_actor, &session_id, TINY_PNG.to_vec())
        })
        .await
        .unwrap();
    let ProfileWriteResult::RefreshFailed { error: avatar_err } = avatar_res.unwrap() else {
        panic!("expected RefreshFailed");
    };
    assert_eq!(avatar_err.trace_id, avatar_actor.trace_id);
    assert!(
        avatar_log.contains(&avatar_actor.trace_id),
        "持久日志必须包含头像刷新失败的 trace_id，实际：{avatar_log}"
    );
    assert!(avatar_log.contains("backend.server.error"));
    assert!(!avatar_log.contains("RAW_REFRESH_FAILURE_SENTINEL"));
}

#[tokio::test]
async fn update_rejects_empty_payload_before_sending_request() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    let err = service
        .update(
            &actor,
            ProfileUpdateInput {
                session_id,
                nickname: None,
                avatar: None,
                sex: None,
            },
        )
        .await
        .unwrap_err();
    assert_eq!(err.code(), INPUT_INVALID);
    assert!(server.requests().is_empty());
}

#[tokio::test]
async fn update_and_upload_avatar_distinguish_committed_write_from_post_write_refresh_failure() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;

    server.state.lock().unwrap().profile_get_error =
        Some((500, "RAW_REFRESH_FAILURE_TEXT".to_owned()));
    let update_result = service
        .update(
            &actor,
            ProfileUpdateInput {
                session_id: session_id.clone(),
                nickname: Some("已提交昵称".to_owned()),
                avatar: None,
                sex: None,
            },
        )
        .await
        .unwrap();
    let ProfileWriteResult::RefreshFailed { error } = update_result else {
        panic!("expected RefreshFailed when post-update GET fails");
    };
    assert_eq!(error.code, "backend.server.error");
    assert_eq!(error.trace_id, actor.trace_id);
    assert_eq!(
        error.params.get("serverCode").map(String::as_str),
        Some("500")
    );
    assert!(!error.params.contains_key("serverMessage"));
    let reqs = server.requests();
    assert_eq!(reqs.len(), 2);
    assert_eq!(reqs[0].method, "PUT");
    assert_eq!(reqs[1].method, "GET");

    server.clear_requests();
    let avatar_result = service
        .upload_avatar(&actor, &session_id, TINY_PNG.to_vec())
        .await
        .unwrap();
    let ProfileWriteResult::RefreshFailed { error: avatar_err } = avatar_result else {
        panic!("expected RefreshFailed when post-avatar GET fails");
    };
    assert_eq!(avatar_err.code, "backend.server.error");
    assert_eq!(avatar_err.trace_id, actor.trace_id);
    assert!(!avatar_err.params.contains_key("serverMessage"));
    let avatar_reqs = server.requests();
    assert_eq!(avatar_reqs.len(), 3);
    assert_eq!(avatar_reqs[0].method, "POST");
    assert_eq!(avatar_reqs[1].method, "PUT");
    assert_eq!(avatar_reqs[2].method, "GET");

    // 恢复 GET 后再次调用 get，不仅返回最新资料，也同步更新活动会话快照。
    server.state.lock().unwrap().profile_get_error = None;
    server.state.lock().unwrap().profile_payload["nickname"] = json!("已提交昵称");
    let healed = service.get(&actor).await.unwrap();
    assert_eq!(healed.nickname.as_deref(), Some("已提交昵称"));
    let snapshot = service.backend.current_snapshot().unwrap().unwrap();
    assert_eq!(snapshot.user.nickname.as_deref(), Some("已提交昵称"));
}

#[tokio::test]
async fn password_policy_read_finishing_during_logout_is_discarded() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;
    let started = Arc::new(Notify::new());
    let release = Arc::new(Barrier::new(2));
    server.state.lock().unwrap().pause_on = Some((
        "GET".to_owned(),
        "/app-api/member/auth/password-policy".to_owned(),
        started.clone(),
        release.clone(),
    ));
    let (policy, ()) = tokio::time::timeout(std::time::Duration::from_secs(5), async {
        tokio::join!(service.password_policy(&actor), async {
            started.notified().await;
            service
                .backend
                .begin_logout_intent(Some(BackendClient::parse_session_id(&session_id).unwrap()))
                .unwrap();
            release.wait().await;
        })
    })
    .await
    .unwrap();
    assert_eq!(policy.unwrap_err().code(), SESSION_EXPIRED);
    assert_eq!(server.requests().len(), 1);
}

#[tokio::test]
async fn deletion_uses_member_scene_and_only_sends_code_for_current_session() {
    let server = MockServer::start().await;
    let (_dir, service, actor, session_id) = setup_authed_service(&server).await;
    server.clear_requests();
    let send = ProfileDeletionSmsSendInput {
        session_id: session_id.clone(),
    };
    assert_eq!(
        service.send_deletion_sms_code(&actor, send).await.unwrap(),
        6
    );
    let input = ProfileDeletionRequestInput {
        session_id,
        code: "123456".to_owned(),
    };
    service.request_deletion(&actor, input).await.unwrap();
    let requests = server.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(
        requests[0].path,
        "/app-api/member/auth/send-member-sms-code"
    );
    assert_eq!(
        serde_json::from_str::<serde_json::Value>(&requests[0].body).unwrap(),
        json!({"scene":5})
    );
    assert_eq!(requests[1].path, "/app-api/member/user/request-deletion");
    assert_eq!(
        serde_json::from_str::<serde_json::Value>(&requests[1].body).unwrap(),
        json!({"code":"123456"})
    );
}
