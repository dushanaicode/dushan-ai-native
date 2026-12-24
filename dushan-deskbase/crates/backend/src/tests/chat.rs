use super::*;
use crate::{chat::ChatHint, error::request_not_sent};
use futures_util::SinkExt;
use tokio_tungstenite::{
    WebSocketStream,
    tungstenite::{
        Message,
        handshake::derive_accept_key,
        protocol::{CloseFrame, Role},
    },
};

/// HTTP 夹具已读完握手请求。升级后走真实 WS 编解码，模拟到期关闭。
pub(super) async fn expire_socket(mut stream: TcpStream, request: &MockRequest) {
    let key = derive_accept_key(request.header("sec-websocket-key").unwrap().as_bytes());
    let response = format!(
        "HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Accept: {key}\r\n\r\n"
    );
    stream.write_all(response.as_bytes()).await.unwrap();
    let mut socket = WebSocketStream::from_raw_socket(stream, Role::Server, None).await;
    socket
        .send(Message::text(
            r#"{"type":"connect","timestamp":1,"payload":{"clientId":"c","audience":"im-member"}}"#,
        ))
        .await
        .unwrap();
    socket
        .close(Some(CloseFrame {
            code: if request.path.contains("ticket=renewed") {
                1000
            } else {
                4001
            }
            .into(),
            reason: "".into(),
        }))
        .await
        .unwrap();
}

async fn login(client: &BackendClient, server: &MockServer) -> u64 {
    let session = client
        .login(
            server.url(),
            "13800138000",
            &SecretString::from("pass"),
            None,
        )
        .await
        .unwrap();
    BackendClient::parse_session_id(&session.session_id).unwrap()
}

fn respond(req: &MockRequest) -> MockResponse {
    match req.path.as_str() {
        "/app-api/member/auth/login" => {
            MockResponse::ok_json(login_payload("at-1", future_millis())).with_header(
                "Set-Cookie",
                "member_rt=rt-1; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
            )
        }
        "/app-api/member/user/get" => MockResponse::ok_json(member_user_payload("13800138000")),
        "/app-api/im/websocket-ticket" => {
            MockResponse::ok_json(json!({"code":0,"message":"ok","data":"test123456789012"}))
        }
        path if path.starts_with("/api/ws?") => {
            MockResponse::bytes(101, "application/octet-stream", vec![])
        }
        "/app-api/im/service/message/send" => MockResponse::status_json(401, json!({})),
        "/app-api/member/demo/other" => MockResponse::ok_json(
            json!({"code":0,"message":"ok","data":req.header("authorization")==Some("Bearer at-2")}),
        ),
        _ => panic!("unexpected path"),
    }
}

#[tokio::test]
async fn only_connect_failure_is_proof_that_the_write_was_not_sent() {
    let (_dir, secrets, _) = test_client();
    let client =
        BackendClient::with_timeout(secrets, Duration::from_secs(4), Duration::from_secs(5))
            .unwrap();
    let server = MockServer::start(|req| {
        if req.path.ends_with("/message/send") {
            return MockResponse::ok_json(json!({"code":0,"message":"ok","data":true}))
                .with_delay(Duration::from_secs(8));
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    let write = || {
        client.request_json_for_session::<(), bool>(
            id,
            Method::POST,
            "/im/service/message/send",
            None,
        )
    };
    let lost = write().await.unwrap_err();
    assert_eq!(lost.code(), crate::NETWORK_TIMEOUT);
    assert!(!request_not_sent(&lost));
    assert_eq!(
        server
            .requests()
            .iter()
            .filter(|r| r.path.ends_with("/message/send"))
            .count(),
        1
    );
    server.handle.abort();
    tokio::time::timeout(TEST_SYNC_TIMEOUT, async {
        while !server.handle.is_finished() {
            tokio::task::yield_now().await;
        }
    })
    .await
    .unwrap();
    let refused = write().await.unwrap_err();
    assert_eq!(refused.code(), NETWORK_UNREACHABLE);
    assert!(request_not_sent(&refused));
}

#[tokio::test]
async fn closing_http_or_socket_waiter_finishes_rotation_without_replaying_chat() {
    for socket in [false, true] {
        let (_dir, secrets, client) = test_client();
        let started = Arc::new(Notify::new());
        let release = Arc::new(Barrier::new(2));
        let signal = started.clone();
        let ready = release.clone();
        let server = MockServer::start(move |request| {
            if request.path.ends_with("/auth/refresh-token") {
                signal.notify_one();
                return MockResponse::ok_json(login_payload("at-2", future_millis()))
                    .with_header(
                        "Set-Cookie",
                        "member_rt=rt-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                    )
                    .with_barrier(ready.clone());
            }
            respond(request)
        })
        .await;
        let id = login(&client, &server).await;
        let chat = client.clone();
        let mut task = tokio::spawn(async move {
            if socket {
                chat.watch_chat(id, |_| async { Ok(()) }).await
            } else {
                chat.request_json_for_session::<(), bool>(
                    id,
                    Method::POST,
                    "/im/service/message/send",
                    None,
                )
                .await
                .map(|_| ())
            }
        });
        wait_or_abort(&mut task, started.notified(), "refresh started").await;
        task.abort();
        assert!(
            tokio::time::timeout(TEST_SYNC_TIMEOUT, task)
                .await
                .unwrap()
                .unwrap_err()
                .is_cancelled()
        );
        tokio::time::timeout(TEST_SYNC_TIMEOUT, release.wait())
            .await
            .unwrap();
        tokio::time::timeout(TEST_SYNC_TIMEOUT, async {
            while client.current_snapshot().unwrap().unwrap().refresh_count == 0 {
                tokio::task::yield_now().await;
            }
        })
        .await
        .unwrap();
        let key = refresh_secret_key(server.url(), "13800138000");
        assert_eq!(
            decode_cookie(&secrets.get(&key).unwrap())
                .unwrap()
                .cookie
                .value
                .expose_secret(),
            "rt-2"
        );
        assert!(
            client
                .request_json::<(), bool>(Method::GET, "/member/demo/other", None)
                .await
                .unwrap()
        );
        for path in [
            "/auth/refresh-token",
            if socket {
                "/websocket-ticket"
            } else {
                "/message/send"
            },
        ] {
            assert_eq!(
                server
                    .requests()
                    .iter()
                    .filter(|req| req.path.ends_with(path))
                    .count(),
                1
            );
        }
    }
}

#[tokio::test]
async fn expired_socket_backs_off_only_for_unexecuted_refresh_and_expires_on_rejection() {
    for status in [429, 503, 401] {
        let (_dir, _secrets, client) = test_client();
        let tickets = Arc::new(AtomicUsize::new(0));
        let seen = tickets.clone();
        let refreshes = AtomicUsize::new(0);
        let server = MockServer::start(move |req| {
            if req.path.ends_with("/websocket-ticket") && seen.fetch_add(1, Ordering::SeqCst) > 0 {
                assert_eq!(req.header("authorization"), Some("Bearer at-2"));
                return MockResponse::ok_json(
                    json!({"code":0,"message":"ok","data":"renewed123456789"}),
                );
            }
            if req.path.ends_with("/refresh-token") {
                if status == 429 && refreshes.fetch_add(1, Ordering::SeqCst) == 1 {
                    return MockResponse::ok_json(login_payload("at-2", future_millis()))
                        .with_header(
                            "Set-Cookie",
                            "member_rt=rt-2; Path=/app-api/member/auth; HttpOnly; Max-Age=86400",
                        );
                }
                return MockResponse::status_json(status, json!({}));
            }
            respond(req)
        })
        .await;
        let id = login(&client, &server).await;
        let connections = AtomicUsize::new(0);
        let disconnected = AtomicBool::new(false);
        let result = tokio::time::timeout(
            Duration::from_secs(8),
            client.watch_chat(id, |hint| {
                if matches!(hint, ChatHint::Connected) {
                    connections.fetch_add(1, Ordering::SeqCst);
                }
                if matches!(hint, ChatHint::Disconnected) {
                    disconnected.store(true, Ordering::SeqCst);
                }
                std::future::ready(Ok(()))
            }),
        )
        .await
        .unwrap();
        assert!(disconnected.load(Ordering::SeqCst));
        if status == 401 {
            assert_eq!(result.unwrap_err().code(), SESSION_EXPIRED);
            assert!(client.current_snapshot().unwrap().is_none());
        } else {
            result.unwrap();
            client.require_session(id).unwrap();
            if status == 503 {
                let later = client
                    .request_json_for_session::<(), bool>(
                        id,
                        Method::POST,
                        "/im/service/message/send",
                        None,
                    )
                    .await
                    .unwrap_err();
                assert_eq!(later.code(), crate::SERVER_ERROR);
            }
        }
        let expected = if status == 429 { 2 } else { 1 };
        assert_eq!(connections.load(Ordering::SeqCst), expected);
        assert_eq!(tickets.load(Ordering::SeqCst), expected);
        assert_eq!(
            server
                .requests()
                .iter()
                .filter(|r| r.path.ends_with("/refresh-token"))
                .count(),
            expected
        );
    }
}

fn rotated(access: &str) -> MockResponse {
    MockResponse::ok_json(login_payload(access, future_millis())).with_header(
        "Set-Cookie",
        format!("member_rt=rt-{access}; Path=/app-api/member/auth; HttpOnly; Max-Age=86400"),
    )
}

fn renewed_ticket() -> MockResponse {
    MockResponse::ok_json(json!({"code":0,"message":"ok","data":"renewed123456789"}))
}

#[tokio::test]
async fn http_uncertain_rotation_during_socket_backoff_blocks_the_old_generation() {
    let (_dir, _secrets, client) = test_client();
    let limited = Arc::new(Notify::new());
    let signal = limited.clone();
    let calls = AtomicUsize::new(0);
    let server = MockServer::start(move |req| {
        if req.path.ends_with("/refresh-token") {
            let status = match calls.fetch_add(1, Ordering::SeqCst) {
                0 => {
                    signal.notify_one();
                    429
                }
                1 => 503,
                _ => 401,
            };
            return MockResponse::status_json(status, json!({}));
        }
        if req.path.ends_with("/service/current") {
            return MockResponse::status_json(401, json!({}));
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    let ws = client.clone();
    let mut socket = tokio::spawn(async move { ws.watch_chat(id, |_| async { Ok(()) }).await });
    wait_or_abort(&mut socket, limited.notified(), "socket refresh limited").await;
    let error = client
        .request_json_for_session::<(), bool>(id, Method::GET, "/im/service/current", None)
        .await
        .unwrap_err();
    assert_eq!(error.code(), crate::SERVER_ERROR);
    let result = join_with_timeout(socket, "socket backoff").await;
    let requests = server.requests();
    let refreshes: Vec<_> = requests
        .iter()
        .filter(|r| r.path.ends_with("/refresh-token"))
        .collect();
    assert_eq!(refreshes.len(), 2);
    assert_eq!(refreshes[0].header("cookie"), refreshes[1].header("cookie"));
    result.unwrap();
    client.require_session(id).unwrap();
}

#[tokio::test]
async fn old_socket_expiry_must_not_rotate_while_http_replay_is_in_flight() {
    let (_dir, _secrets, client) = test_client();
    let disconnected = Arc::new(Notify::new());
    let resume = Arc::new(Notify::new());
    let replaying = Arc::new(Notify::new());
    let release = Arc::new(Barrier::new(2));
    let (sent, gate) = (replaying.clone(), release.clone());
    let attempts = AtomicUsize::new(0);
    let server = MockServer::start(move |req| {
        if req.path.ends_with("/refresh-token") {
            return rotated(if attempts.fetch_add(1, Ordering::SeqCst) == 0 {
                "at-2"
            } else {
                "at-3"
            });
        }
        if req.path.ends_with("/message/send") && req.header("authorization") == Some("Bearer at-2")
        {
            sent.notify_one();
            return MockResponse::ok_json(json!({"code":0,"message":"ok","data":true}))
                .with_barrier(gate.clone());
        }
        if req.path.ends_with("/websocket-ticket")
            && req.header("authorization") != Some("Bearer at-1")
        {
            return renewed_ticket();
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    let ws = client.clone();
    let (signal, proceed) = (disconnected.clone(), resume.clone());
    let mut socket = tokio::spawn(async move {
        let first = AtomicBool::new(true);
        let (first, signal, proceed) = (&first, &signal, &proceed);
        ws.watch_chat(id, |event| async move {
            if matches!(event, ChatHint::Disconnected) && first.swap(false, Ordering::SeqCst) {
                signal.notify_one();
                proceed.notified().await;
            }
            Ok(())
        })
        .await
    });
    wait_or_abort(&mut socket, disconnected.notified(), "4001 before refresh").await;
    let mut write = tokio::spawn(async move {
        client
            .request_json_for_session::<(), bool>(
                id,
                Method::POST,
                "/im/service/message/send",
                None,
            )
            .await
    });
    wait_or_abort(&mut write, replaying.notified(), "HTTP replay").await;
    resume.notify_one();
    join_with_timeout(socket, "re-sign").await.unwrap();
    wait_or_abort(&mut write, release.wait(), "release replay").await;
    assert!(join_with_timeout(write, "HTTP replay").await.unwrap().1);
    let reqs = server.requests();
    assert_eq!(
        reqs.iter()
            .filter(|r| r.path.ends_with("/refresh-token"))
            .count(),
        1
    );
    assert_eq!(
        reqs.iter()
            .filter(|r| r.path.ends_with("/websocket-ticket"))
            .map(|r| r.header("authorization"))
            .collect::<Vec<_>>(),
        [Some("Bearer at-1"), Some("Bearer at-2")]
    );
}

#[tokio::test]
async fn ticket_replayed_after_401_binds_the_successful_generation() {
    let (_dir, _secrets, client) = test_client();
    let server = MockServer::start(move |req| {
        if req.path.ends_with("/refresh-token") {
            return match req.header("cookie") {
                Some("member_rt=rt-1") => rotated("at-2"),
                Some("member_rt=rt-at-2") => rotated("at-3"),
                _ => panic!("unexpected extra rotation"),
            };
        }
        if req.path.ends_with("/websocket-ticket") {
            return match req.header("authorization") {
                Some("Bearer at-1") => MockResponse::status_json(401, json!({})),
                Some("Bearer at-2") => respond(req),
                Some("Bearer at-3") => renewed_ticket(),
                _ => panic!("unexpected ticket generation"),
            };
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    tokio::time::timeout(
        TEST_SYNC_TIMEOUT,
        client.watch_chat(id, |_| async { Ok(()) }),
    )
    .await
    .unwrap()
    .unwrap();
    let reqs = server.requests();
    assert_eq!(
        reqs.iter()
            .filter(|r| r.path.ends_with("/websocket-ticket"))
            .count(),
        3
    );
    assert_eq!(
        reqs.iter()
            .filter(|r| r.path.starts_with("/api/ws?"))
            .count(),
        2
    );
    assert_eq!(client.current_snapshot().unwrap().unwrap().refresh_count, 2);
}

#[tokio::test]
async fn rejected_write_does_not_inherit_refresh_connect_failure() {
    let (_dir, _secrets, client) = test_client();
    let received = Arc::new(Notify::new());
    let release = Arc::new(Barrier::new(2));
    let (signal, gate) = (received.clone(), release.clone());
    let server = MockServer::start(move |req| {
        if req.path.ends_with("/message/send") {
            signal.notify_one();
            return respond(req).with_barrier(gate.clone());
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    let mut task = tokio::spawn(async move {
        client
            .request_json_for_session::<(), bool>(
                id,
                Method::POST,
                "/im/service/message/send",
                None,
            )
            .await
    });
    wait_or_abort(&mut task, received.notified(), "POST received").await;
    // 先关闭监听，再让已接收的 POST 返回 401，只有下一次续期会被拒连。
    server.handle.abort();
    wait_or_abort(
        &mut task,
        async {
            while !server.handle.is_finished() {
                tokio::task::yield_now().await;
            }
        },
        "listener shutdown",
    )
    .await;
    wait_or_abort(&mut task, release.wait(), "release 401").await;
    let error = join_with_timeout(task, "refresh refused")
        .await
        .unwrap_err();
    assert_eq!(
        server
            .requests()
            .iter()
            .filter(|r| r.path.ends_with("/message/send"))
            .count(),
        1
    );
    assert_eq!(error.code(), NETWORK_UNREACHABLE);
    assert!(!request_not_sent(&error));
    assert_eq!(
        error.params().get("delivery").map(String::as_str),
        Some("authRejected")
    );
}

#[tokio::test]
async fn rejected_write_before_uncertain_refresh_is_not_an_uncertain_message() {
    let (_dir, _secrets, client) = test_client();
    let server = MockServer::start(|req| {
        if req.path.ends_with("/refresh-token") {
            return MockResponse::status_json(503, json!({}));
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    let error = client
        .request_json_for_session::<(), bool>(id, Method::POST, "/im/service/message/send", None)
        .await
        .unwrap_err();
    assert_eq!(
        server
            .requests()
            .iter()
            .filter(|r| r.path.ends_with("/message/send"))
            .count(),
        1
    );
    assert_eq!(error.code(), crate::SERVER_ERROR);
    assert_eq!(
        error.params().get("delivery").map(String::as_str),
        Some("authRejected")
    );
}

#[tokio::test]
async fn response_lost_after_write_replay_is_never_a_manual_retry() {
    let (_dir, secrets, _) = test_client();
    let client =
        BackendClient::with_timeout(secrets, Duration::from_secs(2), Duration::from_secs(1))
            .unwrap();
    let server = MockServer::start(|req| {
        if req.path.ends_with("/refresh-token") {
            return rotated("at-2");
        }
        if req.path.ends_with("/message/send") && req.header("authorization") == Some("Bearer at-2")
        {
            return MockResponse::ok_json(json!({"code":0,"message":"ok","data":true}))
                .with_delay(Duration::from_secs(2));
        }
        respond(req)
    })
    .await;
    let id = login(&client, &server).await;
    let error = client
        .request_json_for_session::<_, bool>(
            id,
            Method::POST,
            "/im/service/message/send",
            Some(&json!({"requestId":"k1","expectedVersion":3,"text":"test"})),
        )
        .await
        .unwrap_err();
    assert_eq!(error.code(), crate::NETWORK_TIMEOUT);
    assert!(!error.params().contains_key("delivery"));
    let reqs = server.requests();
    let writes: Vec<_> = reqs
        .iter()
        .filter(|r| r.path.ends_with("/message/send"))
        .collect();
    assert_eq!(writes.len(), 2);
    assert_eq!(writes[0].body, writes[1].body);
}
