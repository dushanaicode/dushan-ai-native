use std::{collections::BTreeMap, sync::Mutex};

use deskbase_backend::{NOT_FOUND, PROTOCOL_INVALID, SESSION_EXPIRED};
use deskbase_framework::{
    actor::Actor,
    i18n::{Language, render},
    id::Id,
    secret::{MemoryCredentials, SecretStore},
    time::Timestamp,
};
use secrecy::SecretString;
use serde_json::json;
use tempfile::TempDir;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    task::JoinHandle,
};
use ts_rs::{Config, TS};

use super::*;

#[derive(Clone, Debug)]
struct RecordedRequest {
    method: String,
    path: String,
    headers: BTreeMap<String, String>,
    body: String,
}

struct MockBackendState {
    requests: Vec<RecordedRequest>,
    login_user_id: String,
    unread_count: u32,
    page_override: Option<Value>,
    get_override: Option<Value>,
    update_read_result: bool,
    update_all_read_result: bool,
}

impl Default for MockBackendState {
    fn default() -> Self {
        Self {
            requests: Vec::new(),
            login_user_id: "1024".to_owned(),
            unread_count: 7,
            page_override: None,
            get_override: None,
            update_read_result: true,
            update_all_read_result: true,
        }
    }
}

struct MockServer {
    base_url: String,
    state: Arc<Mutex<MockBackendState>>,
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
        let state = Arc::new(Mutex::new(MockBackendState::default()));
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

    fn set_page_override(&self, payload: Option<Value>) {
        self.state.lock().unwrap().page_override = payload;
    }

    fn set_get_override(&self, payload: Option<Value>) {
        self.state.lock().unwrap().get_override = payload;
    }

    fn set_update_read_result(&self, value: bool) {
        self.state.lock().unwrap().update_read_result = value;
    }

    fn set_update_all_read_result(&self, value: bool) {
        self.state.lock().unwrap().update_all_read_result = value;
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
    let body_end = (body_start + content_length).min(buffer.len());
    let body = String::from_utf8_lossy(&buffer[body_start..body_end]).into();
    Some(RecordedRequest {
        method,
        path,
        headers,
        body,
    })
}

async fn write_json_response(
    stream: &mut TcpStream,
    status: &str,
    extra_headers: &[String],
    body: Value,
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

fn sample_message_json(id: &str, read_status: bool) -> Value {
    json!({
        "id": id,
        "userId": "1024",
        "userType": 1,
        "noticeId": "5001",
        "noticeTitle": "系统升级 & 维护通知",
        "noticeContent": "今晚 22:00 进行例行维护，请提前保存数据。",
        "noticeType": 1,
        "readStatus": read_status,
        "readTime": if read_status { Value::from("2026-12-09T11:30:00Z") } else { Value::Null },
        "createTime": "2026-12-09T10:00:00Z",
        "publisherInfo": {
            "nickname": "运维管理员",
            "avatar": "https://example.test/ops.png"
        }
    })
}

async fn handle_connection(mut stream: TcpStream, state: Arc<Mutex<MockBackendState>>) {
    let Some(request) = read_http_request(&mut stream).await else {
        return;
    };
    let (
        login_user_id,
        unread_count,
        page_override,
        get_override,
        update_read_result,
        update_all_read_result,
    ) = {
        let mut guard = state.lock().unwrap();
        guard.requests.push(request.clone());
        (
            guard.login_user_id.clone(),
            guard.unread_count,
            guard.page_override.clone(),
            guard.get_override.clone(),
            guard.update_read_result,
            guard.update_all_read_result,
        )
    };
    let (route_path, query) = request
        .path
        .split_once('?')
        .map_or((request.path.as_str(), ""), |(path, query)| (path, query));
    let expires_time = Timestamp::now().as_millis() + 3_600_000;

    match (request.method.as_str(), route_path) {
        ("POST", "/app-api/member/auth/login") => {
            let cookie = "Set-Cookie: member_refresh=refresh-1; HttpOnly; Path=/app-api/member/auth; SameSite=Lax".to_owned();
            write_json_response(
                &mut stream,
                "200 OK",
                &[cookie],
                json!({
                    "code": 0,
                    "data": {
                        "userId": login_user_id,
                        "accessToken": "access-inbox",
                        "deletionCancelled": false,
                        "expiresTime": expires_time
                    },
                    "message": "ok"
                }),
            )
            .await;
        }
        ("GET", "/app-api/member/user/get") => {
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0,
                    "data": {
                        "id": login_user_id,
                        "mobile": "13800138000",
                        "nickname": "测试会员",
                        "avatar": null
                    },
                    "message": "ok"
                }),
            )
            .await;
        }
        ("GET", "/app-api/system/notification/message/my-page") => {
            let data = page_override.unwrap_or_else(|| {
                json!({
                    "items": [sample_message_json("1001", false)],
                    "total": 25
                })
            });
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({
                    "code": 0,
                    "data": data,
                    "message": "ok"
                }),
            )
            .await;
        }
        ("GET", "/app-api/system/notification/message/get") => {
            if let Some(override_data) = get_override {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": override_data, "message": "ok" }),
                )
                .await;
            } else if query == "id=1001" {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 0, "data": sample_message_json("1001", true), "message": "ok" }),
                )
                .await;
            } else {
                write_json_response(
                    &mut stream,
                    "200 OK",
                    &[],
                    json!({ "code": 1_002_008_020, "data": null, "message": "站内信不存在" }),
                )
                .await;
            }
        }
        ("GET", "/app-api/system/notification/message/get-unread-count") => {
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({ "code": 0, "data": unread_count, "message": "ok" }),
            )
            .await;
        }
        ("PUT", "/app-api/system/notification/message/update-read") => {
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({ "code": 0, "data": update_read_result, "message": "ok" }),
            )
            .await;
        }
        ("PUT", "/app-api/system/notification/message/update-all-read") => {
            write_json_response(
                &mut stream,
                "200 OK",
                &[],
                json!({ "code": 0, "data": update_all_read_result, "message": "ok" }),
            )
            .await;
        }
        _ => {
            write_json_response(
                &mut stream,
                "404 Not Found",
                &[],
                json!({ "code": 404, "data": null, "message": "not found" }),
            )
            .await;
        }
    }
}

#[derive(Clone)]
enum NotifierOutcome {
    Delivered(bool),
    Failed,
}

struct RecordingNotifier {
    outcome: Mutex<NotifierOutcome>,
    sent: Mutex<Vec<(String, String)>>,
}

impl RecordingNotifier {
    fn new(outcome: NotifierOutcome) -> Self {
        Self {
            outcome: Mutex::new(outcome),
            sent: Mutex::new(Vec::new()),
        }
    }

    fn set_outcome(&self, outcome: NotifierOutcome) {
        *self.outcome.lock().unwrap() = outcome;
    }

    fn sent(&self) -> Vec<(String, String)> {
        self.sent.lock().unwrap().clone()
    }
}

impl InboxDesktopNotifier for RecordingNotifier {
    fn send_if_enabled<'a>(&'a self, title: &'a str, body: &'a str) -> InboxDesktopFuture<'a> {
        let title = title.to_owned();
        let body = body.to_owned();
        Box::pin(async move {
            self.sent.lock().unwrap().push((title, body));
            match self.outcome.lock().unwrap().clone() {
                NotifierOutcome::Delivered(delivered) => Ok(delivered),
                NotifierOutcome::Failed => Err(AppError::new(INTERNAL_UNEXPECTED)),
            }
        })
    }
}

struct StubTranslator;

impl Translator for StubTranslator {
    fn text(&self, key: &str, params: &Map<String, Value>) -> Result<String, AppError> {
        render(key, params, &|lookup_key| match lookup_key {
            "inbox.desktop.title" => Some("新站内信".to_owned()),
            "inbox.desktop.body" => {
                Some("新增 {{added}} 条站内信，当前共有 {{count}} 条未读。".to_owned())
            }
            _ => None,
        })
    }

    fn text_in(
        &self,
        _language: Language,
        key: &str,
        params: &Map<String, Value>,
    ) -> Result<String, AppError> {
        self.text(key, params)
    }
}

struct TestHarness {
    _root: TempDir,
    server: MockServer,
    backend: Arc<BackendClient>,
    session_id: String,
    notifier: Arc<RecordingNotifier>,
    service: InboxService,
    actor: ExecutionContext,
}

impl TestHarness {
    async fn connected() -> Self {
        let root = tempfile::tempdir().unwrap();
        let secrets = Arc::new(
            SecretStore::with_backend(root.path(), MemoryCredentials::default())
                .unwrap()
                .boxed(),
        );
        let backend = Arc::new(BackendClient::new(secrets).unwrap());
        let server = MockServer::start().await;
        let password = SecretString::from("test-password");
        let snapshot = backend
            .login(&server.base_url, "13800138000", &password, None)
            .await
            .unwrap();
        server.clear_requests();

        let notifier = Arc::new(RecordingNotifier::new(NotifierOutcome::Delivered(true)));
        let service = InboxService::new(backend.clone(), notifier.clone());
        assert!(service.translator.set(Arc::new(StubTranslator)).is_ok());

        Self {
            _root: root,
            server,
            backend,
            session_id: snapshot.session_id,
            notifier,
            service,
            actor: ExecutionContext::new(Actor::User(Id::new()), "trace-inbox"),
        }
    }
}

#[tokio::test]
async fn list_fetches_page_with_chinese_title_encoding_and_read_status_filter() {
    let harness = TestHarness::connected().await;

    let page = harness
        .service
        .list(
            &harness.actor,
            InboxListInput {
                page: 2,
                page_size: 15,
                read_status: Some(false),
                notice_title: Some("  系统升级 & 维护  ".to_owned()),
            },
        )
        .await
        .unwrap();

    assert_eq!(page.page, 2);
    assert_eq!(page.page_size, 15);
    assert_eq!(page.total, 25);
    assert_eq!(page.items.len(), 1);
    let item = &page.items[0];
    assert_eq!(item.id, "1001");
    assert_eq!(item.user_type, 1);
    assert_eq!(item.notice_title, "系统升级 & 维护通知");
    assert_eq!(item.notice_type, 1);
    assert!(!item.read_status);
    assert!(item.read_time.is_none());
    assert_eq!(
        item.publisher_info
            .as_ref()
            .and_then(|info| info.nickname.as_deref()),
        Some("运维管理员")
    );

    let requests = harness.server.requests();
    assert_eq!(requests.len(), 1);
    let request = &requests[0];
    assert_eq!(request.method, "GET");
    assert_eq!(
        request.headers.get("authorization").map(String::as_str),
        Some("Bearer access-inbox")
    );
    assert!(request.path.contains("%E7%B3%BB%E7%BB%9F"));
    assert!(request.path.contains("%26"));
    let parsed = reqwest::Url::parse(&format!("http://localhost{}", request.path)).unwrap();
    assert_eq!(
        parsed.path(),
        "/app-api/system/notification/message/my-page"
    );
    let query_map: BTreeMap<String, String> = parsed.query_pairs().into_owned().collect();
    assert_eq!(query_map.get("page").map(String::as_str), Some("2"));
    assert_eq!(query_map.get("pageSize").map(String::as_str), Some("15"));
    assert_eq!(
        query_map.get("readStatus").map(String::as_str),
        Some("false")
    );
    assert_eq!(
        query_map.get("noticeTitle").map(String::as_str),
        Some("系统升级 & 维护")
    );

    harness.server.clear_requests();
    let _ = harness
        .service
        .list(
            &harness.actor,
            InboxListInput {
                page: 1,
                page_size: 20,
                read_status: None,
                notice_title: Some("   ".to_owned()),
            },
        )
        .await
        .unwrap();
    let bare = &harness.server.requests()[0];
    assert_eq!(
        bare.path,
        "/app-api/system/notification/message/my-page?page=1&pageSize=20"
    );
}

#[tokio::test]
async fn get_returns_message_when_found_and_not_found_when_missing() {
    let harness = TestHarness::connected().await;

    let found = harness
        .service
        .get(
            &harness.actor,
            InboxIdInput {
                id: "1001".to_owned(),
            },
        )
        .await
        .unwrap();
    assert_eq!(found.id, "1001");
    assert!(found.read_status);
    assert_eq!(found.read_time.as_deref(), Some("2026-12-09T11:30:00Z"));
    assert_eq!(
        found.notice_content.as_deref(),
        Some("今晚 22:00 进行例行维护，请提前保存数据。")
    );

    let missing = harness
        .service
        .get(
            &harness.actor,
            InboxIdInput {
                id: "9999".to_owned(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(missing.code(), NOT_FOUND);
    assert_eq!(
        missing.params().get("serverCode").map(String::as_str),
        Some("1002008020")
    );
    assert!(!missing.params().contains_key("serverMessage"));

    let paths: Vec<_> = harness
        .server
        .requests()
        .into_iter()
        .map(|req| (req.method, req.path))
        .collect();
    assert_eq!(
        paths,
        [
            (
                "GET".to_owned(),
                "/app-api/system/notification/message/get?id=1001".to_owned()
            ),
            (
                "GET".to_owned(),
                "/app-api/system/notification/message/get?id=9999".to_owned()
            ),
        ]
    );
}

#[tokio::test]
async fn unread_count_returns_backend_count() {
    let harness = TestHarness::connected().await;

    let count = harness.service.unread_count(&harness.actor).await.unwrap();
    assert_eq!(count, 7);

    let requests = harness.server.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].method, "GET");
    assert_eq!(
        requests[0].path,
        "/app-api/system/notification/message/get-unread-count"
    );
}

#[tokio::test]
async fn mark_read_sends_single_and_batch_ids() {
    let harness = TestHarness::connected().await;

    harness
        .service
        .mark_read(
            &harness.actor,
            InboxReadInput {
                session_id: harness.session_id.clone(),
                ids: vec!["1001".to_owned()],
            },
        )
        .await
        .unwrap();
    harness
        .service
        .mark_read(
            &harness.actor,
            InboxReadInput {
                session_id: harness.session_id.clone(),
                ids: vec!["1001".to_owned(), "1002".to_owned()],
            },
        )
        .await
        .unwrap();

    let requests = harness.server.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(requests[0].method, "PUT");
    assert_eq!(
        requests[0].path,
        "/app-api/system/notification/message/update-read"
    );
    assert_eq!(
        serde_json::from_str::<Value>(&requests[0].body).unwrap(),
        json!({ "ids": ["1001"] })
    );
    assert_eq!(requests[1].method, "PUT");
    assert_eq!(
        serde_json::from_str::<Value>(&requests[1].body).unwrap(),
        json!({ "ids": ["1001", "1002"] })
    );
}

#[tokio::test]
async fn mark_all_read_calls_update_all_read_without_body() {
    let harness = TestHarness::connected().await;

    harness
        .service
        .mark_all_read(
            &harness.actor,
            InboxMarkAllReadInput {
                session_id: harness.session_id.clone(),
            },
        )
        .await
        .unwrap();

    let requests = harness.server.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].method, "PUT");
    assert_eq!(
        requests[0].path,
        "/app-api/system/notification/message/update-all-read"
    );
    assert!(requests[0].body.is_empty());
}

#[tokio::test]
async fn unauthenticated_remote_calls_return_session_expired() {
    let root = tempfile::tempdir().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(root.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let backend = Arc::new(BackendClient::new(secrets).unwrap());
    let notifier = Arc::new(RecordingNotifier::new(NotifierOutcome::Delivered(true)));
    let service = InboxService::new(backend, notifier);
    let actor = ExecutionContext::new(Actor::User(Id::new()), "trace-unauth");

    assert_eq!(
        service
            .list(
                &actor,
                InboxListInput {
                    page: 1,
                    page_size: 20,
                    read_status: None,
                    notice_title: None,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service
            .get(
                &actor,
                InboxIdInput {
                    id: "1001".to_owned(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service.unread_count(&actor).await.unwrap_err().code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service
            .mark_read(
                &actor,
                InboxReadInput {
                    session_id: "1".to_owned(),
                    ids: vec!["1001".to_owned()],
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service
            .mark_all_read(
                &actor,
                InboxMarkAllReadInput {
                    session_id: "1".to_owned(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
}

#[tokio::test]
async fn notify_new_translates_and_distinguishes_delivered_skipped_and_error() {
    let harness = TestHarness::connected().await;

    let delivered = harness
        .service
        .notify_new(
            &harness.actor,
            InboxNotifyInput {
                added_count: 2,
                unread_count: 5,
            },
        )
        .await
        .unwrap();
    assert!(delivered);
    assert_eq!(
        harness.notifier.sent(),
        [(
            "新站内信".to_owned(),
            "新增 2 条站内信，当前共有 5 条未读。".to_owned()
        )]
    );

    harness
        .notifier
        .set_outcome(NotifierOutcome::Delivered(false));
    let skipped = harness
        .service
        .notify_new(
            &harness.actor,
            InboxNotifyInput {
                added_count: 1,
                unread_count: 1,
            },
        )
        .await
        .unwrap();
    assert!(!skipped);

    harness.notifier.set_outcome(NotifierOutcome::Failed);
    let failed = harness
        .service
        .notify_new(
            &harness.actor,
            InboxNotifyInput {
                added_count: 3,
                unread_count: 8,
            },
        )
        .await
        .unwrap_err();
    assert_eq!(failed.code(), INTERNAL_UNEXPECTED);
    assert_eq!(harness.notifier.sent().len(), 3);
}

#[tokio::test]
async fn invalid_inputs_are_rejected_before_hitting_backend() {
    let harness = TestHarness::connected().await;

    let list_cases = [
        (
            InboxListInput {
                page: 0,
                page_size: 20,
                read_status: None,
                notice_title: None,
            },
            "page",
        ),
        (
            InboxListInput {
                page: 1,
                page_size: 0,
                read_status: None,
                notice_title: None,
            },
            "pageSize",
        ),
        (
            InboxListInput {
                page: 1,
                page_size: 101,
                read_status: None,
                notice_title: None,
            },
            "pageSize",
        ),
        (
            InboxListInput {
                page: 1,
                page_size: 20,
                read_status: None,
                notice_title: Some("含换行\n标题".to_owned()),
            },
            "noticeTitle",
        ),
        (
            InboxListInput {
                page: 1,
                page_size: 20,
                read_status: None,
                notice_title: Some("测".repeat(101)),
            },
            "noticeTitle",
        ),
    ];
    for (input, expected_path) in list_cases {
        let error = harness
            .service
            .list(&harness.actor, input)
            .await
            .unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(
            error.params().get("path").map(String::as_str),
            Some(expected_path)
        );
    }

    for bad_id in ["", "abc", "12 34", "1001&x=1", &"9".repeat(65)] {
        let error = harness
            .service
            .get(
                &harness.actor,
                InboxIdInput {
                    id: bad_id.to_owned(),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(error.params().get("path").map(String::as_str), Some("id"));
    }

    for bad_session_id in ["", "   ", "0", "abc"] {
        let read_err = harness
            .service
            .mark_read(
                &harness.actor,
                InboxReadInput {
                    session_id: bad_session_id.to_owned(),
                    ids: vec!["1001".to_owned()],
                },
            )
            .await
            .unwrap_err();
        assert_eq!(read_err.code(), INPUT_INVALID);
        assert_eq!(
            read_err.params().get("path").map(String::as_str),
            Some("sessionId")
        );

        let all_err = harness
            .service
            .mark_all_read(
                &harness.actor,
                InboxMarkAllReadInput {
                    session_id: bad_session_id.to_owned(),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(all_err.code(), INPUT_INVALID);
        assert_eq!(
            all_err.params().get("path").map(String::as_str),
            Some("sessionId")
        );
    }

    let too_many_ids: Vec<String> = (1..=101).map(|index| index.to_string()).collect();
    for bad_ids in [
        Vec::new(),
        too_many_ids,
        vec!["1001".to_owned(), "bad-id".to_owned()],
        vec![String::new()],
    ] {
        let error = harness
            .service
            .mark_read(
                &harness.actor,
                InboxReadInput {
                    session_id: harness.session_id.clone(),
                    ids: bad_ids,
                },
            )
            .await
            .unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(error.params().get("path").map(String::as_str), Some("ids"));
    }

    for (input, expected_path) in [
        (
            InboxNotifyInput {
                added_count: 0,
                unread_count: 1,
            },
            "addedCount",
        ),
        (
            InboxNotifyInput {
                added_count: 1,
                unread_count: 0,
            },
            "unreadCount",
        ),
    ] {
        let error = harness
            .service
            .notify_new(&harness.actor, input)
            .await
            .unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(
            error.params().get("path").map(String::as_str),
            Some(expected_path)
        );
    }

    assert!(harness.server.requests().is_empty());
    assert!(harness.notifier.sent().is_empty());
}

#[test]
fn declaration_and_typescript_contracts_match_expectations() {
    assert_eq!(DECLARATION.id, "inbox");
    assert_eq!(DECLARATION.dependencies, ["account", "server"]);
    const { assert!(!DECLARATION.core) };
    assert_eq!(
        DECLARATION.message_keys,
        ["inbox.desktop.title", "inbox.desktop.body"]
    );

    let config = Config::default();
    let page_decl = InboxPage::decl(&config);
    assert!(page_decl.contains("total: number"));
    assert!(!page_decl.contains("bigint"));

    let publisher_decl = InboxPublisherInfo::decl(&config);
    assert!(publisher_decl.contains("nickname"));
    assert!(publisher_decl.contains("avatar"));
    assert!(!publisher_decl.contains("username"));

    let list_input_decl = InboxListInput::decl(&config);
    assert!(list_input_decl.contains("readStatus?: boolean"));
    assert!(list_input_decl.contains("noticeTitle?: string"));

    let unknown_field =
        serde_json::from_str::<InboxListInput>(r#"{"page":1,"pageSize":20,"unexpected":true}"#);
    assert!(unknown_field.is_err());

    let root = tempfile::tempdir().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(root.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    let backend = Arc::new(BackendClient::new(secrets).unwrap());
    let notifier = Arc::new(RecordingNotifier::new(NotifierOutcome::Delivered(false)));
    let service = InboxService::new(backend, notifier);
    assert_eq!(service.declaration().id, "inbox");
}

#[test]
fn remote_inbox_page_requires_items_and_total_while_allowing_explicit_empty() {
    let empty: RemoteInboxPage = serde_json::from_str(r#"{"items":[],"total":0}"#).unwrap();
    assert!(empty.items.is_empty());
    assert_eq!(empty.total, 0);

    for malformed in [
        r#"{}"#,
        r#"{"items":[]}"#,
        r#"{"total":0}"#,
        r#"{"items":null,"total":0}"#,
        r#"{"items":[],"total":null}"#,
    ] {
        assert!(
            serde_json::from_str::<RemoteInboxPage>(malformed).is_err(),
            "malformed page should fail decoding: {malformed}"
        );
    }
}

#[tokio::test]
async fn list_rejects_malformed_short_page_with_protocol_invalid_while_allowing_explicit_empty() {
    let harness = TestHarness::connected().await;
    let query = InboxListInput {
        page: 1,
        page_size: 20,
        read_status: None,
        notice_title: None,
    };

    for malformed in [
        json!({}),
        json!({ "items": [] }),
        json!({ "total": 0 }),
        json!({ "items": null, "total": 0 }),
        json!({ "items": [], "total": null }),
    ] {
        harness.server.set_page_override(Some(malformed.clone()));
        let error = harness
            .service
            .list(&harness.actor, query.clone())
            .await
            .unwrap_err();
        assert_eq!(
            error.code(),
            PROTOCOL_INVALID,
            "malformed page should return PROTOCOL_INVALID: {malformed}"
        );
    }

    harness
        .server
        .set_page_override(Some(json!({ "items": [], "total": 0 })));
    let empty_page = harness.service.list(&harness.actor, query).await.unwrap();
    assert!(empty_page.items.is_empty());
    assert_eq!(empty_page.total, 0);
}

#[tokio::test]
async fn mark_read_and_mark_all_read_reject_false_boolean_results_as_protocol_invalid() {
    let harness = TestHarness::connected().await;

    harness.server.set_update_read_result(false);
    let read_err = harness
        .service
        .mark_read(
            &harness.actor,
            InboxReadInput {
                session_id: harness.session_id.clone(),
                ids: vec!["1001".to_owned()],
            },
        )
        .await
        .unwrap_err();
    assert_eq!(read_err.code(), PROTOCOL_INVALID);

    harness.server.set_update_all_read_result(false);
    let all_read_err = harness
        .service
        .mark_all_read(
            &harness.actor,
            InboxMarkAllReadInput {
                session_id: harness.session_id.clone(),
            },
        )
        .await
        .unwrap_err();
    assert_eq!(all_read_err.code(), PROTOCOL_INVALID);
}

#[tokio::test]
async fn notify_new_propagates_desktop_delivery_error_without_hiding_as_false() {
    let harness = TestHarness::connected().await;
    harness.notifier.set_outcome(NotifierOutcome::Failed);
    let error = harness
        .service
        .notify_new(
            &harness.actor,
            InboxNotifyInput {
                added_count: 2,
                unread_count: 5,
            },
        )
        .await
        .unwrap_err();
    assert_eq!(error.code(), INTERNAL_UNEXPECTED);
}

#[tokio::test]
async fn list_and_get_reject_invalid_create_time_as_protocol_invalid() {
    let harness = TestHarness::connected().await;
    for bad_time in ["", "not-a-timestamp", "2026-02-30T10:00:00Z", "2026-12-09"] {
        let mut msg = sample_message_json("1001", false);
        msg["createTime"] = Value::from(bad_time);
        harness
            .server
            .set_page_override(Some(json!({ "items": [msg.clone()], "total": 1 })));
        let list_err = harness
            .service
            .list(
                &harness.actor,
                InboxListInput {
                    page: 1,
                    page_size: 20,
                    read_status: None,
                    notice_title: None,
                },
            )
            .await
            .unwrap_err();
        assert_eq!(
            list_err.code(),
            PROTOCOL_INVALID,
            "list should reject invalid createTime: {bad_time}"
        );

        harness.server.set_get_override(Some(msg));
        let get_err = harness
            .service
            .get(
                &harness.actor,
                InboxIdInput {
                    id: "1001".to_owned(),
                },
            )
            .await
            .unwrap_err();
        assert_eq!(
            get_err.code(),
            PROTOCOL_INVALID,
            "get should reject invalid createTime: {bad_time}"
        );
    }
}

#[tokio::test]
async fn mark_read_and_mark_all_read_reject_server_switch_user_switch_and_same_user_relogin_with_zero_requests()
 {
    let harness = TestHarness::connected().await;
    let password = SecretString::from("test-password");

    // 1. 同人重登：旧 sessionId 立即返回 SESSION_EXPIRED 且零外呼。
    let session_after_relogin = harness
        .backend
        .login(&harness.server.base_url, "13800138000", &password, None)
        .await
        .unwrap()
        .session_id;
    assert_ne!(harness.session_id, session_after_relogin);
    harness.server.clear_requests();

    assert_eq!(
        harness
            .service
            .mark_read(
                &harness.actor,
                InboxReadInput {
                    session_id: harness.session_id.clone(),
                    ids: vec!["1001".to_owned()],
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        harness
            .service
            .mark_all_read(
                &harness.actor,
                InboxMarkAllReadInput {
                    session_id: harness.session_id.clone(),
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(harness.server.requests().is_empty());

    // 2. 同服换人：上一个会话的 sessionId 立即返回 SESSION_EXPIRED 且零外呼。
    harness.server.state.lock().unwrap().login_user_id = "2048".to_owned();
    let session_after_user_switch = harness
        .backend
        .login(&harness.server.base_url, "13900139000", &password, None)
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_after_relogin, session_after_user_switch);
    harness.server.clear_requests();

    assert_eq!(
        harness
            .service
            .mark_read(
                &harness.actor,
                InboxReadInput {
                    session_id: session_after_relogin.clone(),
                    ids: vec!["1001".to_owned()],
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        harness
            .service
            .mark_all_read(
                &harness.actor,
                InboxMarkAllReadInput {
                    session_id: session_after_relogin,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(harness.server.requests().is_empty());

    // 3. 换服：旧服的 sessionId 立即返回 SESSION_EXPIRED，且对新旧服务器均零外呼。
    let other_server = MockServer::start().await;
    other_server.state.lock().unwrap().login_user_id = "3072".to_owned();
    let session_after_server_switch = harness
        .backend
        .login(&other_server.base_url, "13900139000", &password, None)
        .await
        .unwrap()
        .session_id;
    assert_ne!(session_after_user_switch, session_after_server_switch);
    harness.server.clear_requests();
    other_server.clear_requests();

    assert_eq!(
        harness
            .service
            .mark_read(
                &harness.actor,
                InboxReadInput {
                    session_id: session_after_user_switch.clone(),
                    ids: vec!["1001".to_owned()],
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        harness
            .service
            .mark_all_read(
                &harness.actor,
                InboxMarkAllReadInput {
                    session_id: session_after_user_switch,
                },
            )
            .await
            .unwrap_err()
            .code(),
        SESSION_EXPIRED
    );
    assert!(harness.server.requests().is_empty());
    assert!(other_server.requests().is_empty());
}
