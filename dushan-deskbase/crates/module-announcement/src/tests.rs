use std::{
    collections::BTreeMap,
    sync::{Arc, Mutex},
};

use deskbase_backend::{BackendClient, NOT_FOUND, PERMISSION_DENIED, SESSION_EXPIRED};
use deskbase_framework::{
    error::INPUT_INVALID,
    secret::{MemoryCredentials, SecretStore},
};
use secrecy::SecretString;
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::{TcpListener, TcpStream},
    task::JoinHandle,
};

use super::*;

#[derive(Clone, Debug)]
struct RecordedRequest {
    method: String,
    path: String,
    authorization: Option<String>,
}

type MockHandler = Arc<dyn Fn(&RecordedRequest) -> (u16, Value) + Send + Sync>;

struct MockServer {
    base_url: String,
    requests: Arc<Mutex<Vec<RecordedRequest>>>,
    handle: JoinHandle<()>,
}

impl Drop for MockServer {
    fn drop(&mut self) {
        self.handle.abort();
    }
}

impl MockServer {
    async fn start<F>(handler: F) -> Self
    where
        F: Fn(&RecordedRequest) -> (u16, Value) + Send + Sync + 'static,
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
                    serve_once(stream, recorded, handler).await;
                });
            }
        });

        Self {
            base_url: format!("http://{addr}"),
            requests,
            handle,
        }
    }

    fn requests(&self) -> Vec<RecordedRequest> {
        self.requests.lock().unwrap().clone()
    }
}

async fn serve_once(
    mut stream: TcpStream,
    recorded: Arc<Mutex<Vec<RecordedRequest>>>,
    handler: MockHandler,
) {
    let Some(request) = read_request(&mut stream).await else {
        return;
    };
    let (status, payload) = match request.path.as_str() {
        "/app-api/member/auth/login" => (
            200,
            json!({
                "code": 0,
                "data": {
                    "userId": "1",
                    "accessToken": "test-access-token",
                    "deletionCancelled": false,
                    "expiresTime": 4_102_444_800_000_i64,
                },
                "message": "ok",
            }),
        ),
        "/app-api/member/user/get" => (
            200,
            json!({
                "code": 0,
                "data": {
                    "id": "1",
                    "mobile": "13800138000",
                    "nickname": "Alice",
                    "avatar": null,
                },
                "message": "ok",
            }),
        ),
        _ => {
            recorded.lock().unwrap().push(request.clone());
            handler(&request)
        }
    };

    let body = payload.to_string();
    let extra_header = if request.path == "/app-api/member/auth/login" {
        "Set-Cookie: member_refresh=refresh-1; HttpOnly; Path=/app-api/member/auth; SameSite=Lax\r\n"
    } else {
        ""
    };
    let response = format!(
        "HTTP/1.1 {status} OK\r\nContent-Type: application/json\r\n{extra_header}Content-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(response.as_bytes()).await;
    let _ = stream.shutdown().await;
}

async fn read_request(stream: &mut TcpStream) -> Option<RecordedRequest> {
    let mut buffer = Vec::new();
    let mut chunk = [0_u8; 1024];
    let header_end = loop {
        let read = stream.read(&mut chunk).await.ok()?;
        if read == 0 {
            return None;
        }
        buffer.extend_from_slice(&chunk[..read]);
        if let Some(pos) = buffer.windows(4).position(|window| window == b"\r\n\r\n") {
            break pos;
        }
    };

    let head = std::str::from_utf8(&buffer[..header_end]).ok()?;
    let mut lines = head.split("\r\n");
    let mut first = lines.next()?.split_whitespace();
    let method = first.next()?.to_owned();
    let path = first.next()?.to_owned();

    let mut content_length = 0usize;
    let mut authorization = None;
    for line in lines {
        if let Some((name, value)) = line.split_once(':') {
            if name.eq_ignore_ascii_case("content-length") {
                content_length = value.trim().parse().unwrap_or(0);
            } else if name.eq_ignore_ascii_case("authorization") {
                authorization = Some(value.trim().to_owned());
            }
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
        authorization,
    })
}

fn new_client() -> (TempDir, Arc<BackendClient>) {
    let dir = TempDir::new().unwrap();
    let secrets = Arc::new(
        SecretStore::with_backend(dir.path(), MemoryCredentials::default())
            .unwrap()
            .boxed(),
    );
    (dir, Arc::new(BackendClient::new(secrets).unwrap()))
}

async fn connected_service(server: &MockServer) -> (TempDir, AnnouncementService) {
    let (dir, client) = new_client();
    client
        .login(
            &server.base_url,
            "13800138000",
            &SecretString::from("secret-pass".to_owned()),
            None,
        )
        .await
        .unwrap();
    (dir, AnnouncementService::new(client))
}

fn sample_item_json() -> Value {
    json!({
        "id": "1024",
        "title": "系统升级维护通知",
        "content": "系统将于周日凌晨进行例行维护。",
        "status": 2,
        "isTop": true,
        "sort": 1,
        "category": 1,
        "publishTime": "2026-12-09T10:00:00Z",
        "expireTime": null,
        "publisher": "运营团队",
        "createTime": "2026-12-09T09:00:00Z",
    })
}

#[tokio::test]
async fn page_fetches_items_and_encodes_title_query() {
    let server = MockServer::start(|_| {
        (
            200,
            json!({
                "code": 0,
                "data": {
                    "items": [sample_item_json()],
                    "total": 1,
                },
                "message": "ok",
            }),
        )
    })
    .await;
    let (_dir, service) = connected_service(&server).await;

    let first = service
        .page(AnnouncementPageInput {
            page: 1,
            page_size: 20,
            title: Some("   ".to_owned()),
        })
        .await
        .unwrap();
    assert_eq!(first.total, 1);
    assert_eq!(first.items.len(), 1);
    assert_eq!(first.items[0].id, "1024");
    assert!(first.items[0].is_top);
    assert_eq!(first.items[0].category, 1);
    assert_eq!(first.items[0].status, 2);

    service
        .page(AnnouncementPageInput {
            page: 2,
            page_size: 10,
            title: Some("  维护 & 升级?  ".to_owned()),
        })
        .await
        .unwrap();

    let requests = server.requests();
    assert_eq!(requests.len(), 2);
    assert_eq!(requests[0].method, "GET");
    assert_eq!(
        requests[0].authorization.as_deref(),
        Some("Bearer test-access-token")
    );
    assert_eq!(
        requests[0].path,
        "/app-api/system/announcement/page?page=1&pageSize=20"
    );

    let parsed = reqwest::Url::parse(&format!("http://localhost{}", requests[1].path)).unwrap();
    assert_eq!(parsed.path(), "/app-api/system/announcement/page");
    let query: BTreeMap<String, String> = parsed.query_pairs().into_owned().collect();
    assert_eq!(query.get("page").map(String::as_str), Some("2"));
    assert_eq!(query.get("pageSize").map(String::as_str), Some("10"));
    assert_eq!(query.get("title").map(String::as_str), Some("维护 & 升级?"));
}

#[tokio::test]
async fn get_fetches_announcement_detail() {
    let server = MockServer::start(|_| {
        (
            200,
            json!({
                "code": 0,
                "data": sample_item_json(),
                "message": "ok",
            }),
        )
    })
    .await;
    let (_dir, service) = connected_service(&server).await;

    let detail = service
        .get(AnnouncementGetInput {
            id: "1024".to_owned(),
        })
        .await
        .unwrap();
    assert_eq!(detail.id, "1024");
    assert_eq!(detail.title, "系统升级维护通知");
    assert_eq!(detail.content, "系统将于周日凌晨进行例行维护。");

    let requests = server.requests();
    assert_eq!(requests.len(), 1);
    assert_eq!(requests[0].path, "/app-api/system/announcement/get?id=1024");
}

#[tokio::test]
async fn backend_errors_pass_through() {
    let server = MockServer::start(|request| {
        if request.path.contains("/page") {
            (
                200,
                json!({
                    "code": 403,
                    "data": null,
                    "message": "没有公告查询权限",
                }),
            )
        } else {
            (
                200,
                json!({
                    "code": 1_002_008_010,
                    "data": null,
                    "message": "公告不存在",
                }),
            )
        }
    })
    .await;
    let (_dir, service) = connected_service(&server).await;

    let denied = service
        .page(AnnouncementPageInput {
            page: 1,
            page_size: 20,
            title: None,
        })
        .await
        .unwrap_err();
    assert_eq!(denied.code(), PERMISSION_DENIED);
    assert_eq!(
        denied.params().get("serverCode").map(String::as_str),
        Some("403")
    );
    assert!(!denied.params().contains_key("serverMessage"));

    let missing = service
        .get(AnnouncementGetInput {
            id: "9999".to_owned(),
        })
        .await
        .unwrap_err();
    assert_eq!(missing.code(), NOT_FOUND);
    assert_eq!(
        missing.params().get("serverCode").map(String::as_str),
        Some("1002008010")
    );
    assert!(!missing.params().contains_key("serverMessage"));

    let (_unauth_dir, unauth_client) = new_client();
    let unauthenticated = AnnouncementService::new(unauth_client)
        .get(AnnouncementGetInput {
            id: "1024".to_owned(),
        })
        .await
        .unwrap_err();
    assert_eq!(unauthenticated.code(), SESSION_EXPIRED);
}

#[tokio::test]
async fn rejects_invalid_inputs_before_sending_request() {
    let server = MockServer::start(|_| panic!("invalid input should not hit backend")).await;
    let (_dir, service) = connected_service(&server).await;

    for (input, expected_path) in [
        (
            AnnouncementPageInput {
                page: 0,
                page_size: 20,
                title: None,
            },
            "page",
        ),
        (
            AnnouncementPageInput {
                page: 1,
                page_size: 0,
                title: None,
            },
            "pageSize",
        ),
        (
            AnnouncementPageInput {
                page: 1,
                page_size: 101,
                title: None,
            },
            "pageSize",
        ),
        (
            AnnouncementPageInput {
                page: 1,
                page_size: 20,
                title: Some("含换行\n标题".to_owned()),
            },
            "title",
        ),
        (
            AnnouncementPageInput {
                page: 1,
                page_size: 20,
                title: Some("告".repeat(101)),
            },
            "title",
        ),
    ] {
        let error = service.page(input).await.unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(
            error.params().get("path").map(String::as_str),
            Some(expected_path)
        );
    }

    for bad_id in ["", "   ", "abc", "12a", "12 34", "1024&x=1"] {
        let error = service
            .get(AnnouncementGetInput {
                id: bad_id.to_owned(),
            })
            .await
            .unwrap_err();
        assert_eq!(error.code(), INPUT_INVALID);
        assert_eq!(error.params().get("path").map(String::as_str), Some("id"));
    }

    assert!(server.requests().is_empty());
}

#[tokio::test]
async fn page_rejects_missing_required_fields_while_allowing_explicit_empty_page() {
    use deskbase_backend::PROTOCOL_INVALID;
    use std::sync::atomic::{AtomicUsize, Ordering};

    let payloads = Arc::new(vec![
        json!({ "code": 0, "data": { "items": [], "total": 0 }, "message": "ok" }),
        json!({ "code": 0, "data": {}, "message": "ok" }),
        json!({ "code": 0, "data": { "items": [] }, "message": "ok" }),
        json!({ "code": 0, "data": { "total": 0 }, "message": "ok" }),
        json!({ "code": 0, "data": { "items": null, "total": 0 }, "message": "ok" }),
        json!({ "code": 0, "data": { "items": [], "total": null }, "message": "ok" }),
    ]);
    let index = Arc::new(AtomicUsize::new(0));
    let server_payloads = payloads.clone();
    let server_index = index.clone();
    let server = MockServer::start(move |_| {
        let next = server_index.fetch_add(1, Ordering::SeqCst);
        (200, server_payloads[next].clone())
    })
    .await;
    let (_dir, service) = connected_service(&server).await;

    let empty = service
        .page(AnnouncementPageInput {
            page: 1,
            page_size: 20,
            title: None,
        })
        .await
        .unwrap();
    assert!(empty.items.is_empty());
    assert_eq!(empty.total, 0);

    for case in 1..payloads.len() {
        let error = service
            .page(AnnouncementPageInput {
                page: 1,
                page_size: 20,
                title: None,
            })
            .await
            .unwrap_err();
        assert_eq!(error.code(), PROTOCOL_INVALID, "case {case}");
    }
}
