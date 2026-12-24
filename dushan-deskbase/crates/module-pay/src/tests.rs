use std::sync::atomic::{AtomicUsize, Ordering};

use deskbase_backend::PERMISSION_DENIED;
use deskbase_framework::secret::{MemoryCredentials, SecretStore};
use secrecy::SecretString;
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
    sync::oneshot,
};

use super::*;

const GATEWAY: &str = "https://openapi.alipay.com/gateway.do";
const QUERY: &str = "method=alipay.trade.page.pay&sign_type=RSA2&sign=test%2B%2F%3D";

fn input() -> PaySubmitInput {
    PaySubmitInput {
        session_id: "1".into(),
        order_id: "9223372036854775805".into(),
        product: PayProduct::AliPc,
        version: 1,
    }
}

fn response(url: &str) -> Value {
    json!({
        "orderId": input().order_id, "attemptId": "9223372036854775804", "version": 2,
        "product": "ALI_PC", "state": "OPEN", "attemptState": "WAITING",
        "expiresAt": "2099-01-01T00:00:00", "action": "URL", "payload": url,
    })
}

fn submit(data: Value) -> action::Submit {
    serde_json::from_value(data).unwrap()
}

#[test]
fn only_opens_original_signed_query_and_never_serializes_it() {
    for raw in [
        format!("{GATEWAY}?{QUERY}"),
        format!(
            "{GATEWAY}?biz_content=%7B%22subject%22%3A%22%E8%AF%BE+%2B%25%22%7D&{QUERY}&notify_url=https%3A%2F%2Fexample.invalid"
        ),
    ] {
        let mut opened = false;
        let result = submit(response(&raw))
            .consume(&input(), |url| {
                assert_eq!(url, raw);
                opened = true;
                Ok(true)
            })
            .unwrap();
        assert!(opened);
        assert_eq!(
            serde_json::to_value(result).unwrap(),
            json!({
                "action":"URL","attemptId":"9223372036854775804","version":2,
                "expiresAt":"2099-01-01T00:00:00"
            })
        );
        let failure = submit(response(&raw))
            .consume(&input(), |_| Ok(false))
            .err()
            .unwrap();
        assert_eq!(failure.code(), OPEN_FAILED);
        assert!(failure.params().is_empty());
    }
}

#[test]
fn rejects_ambiguous_gateway_before_opening() {
    for base in [
        "http://openapi.alipay.com/gateway.do",
        "//openapi.alipay.com/gateway.do",
        "https://evil.invalid/gateway.do",
        "https://openapi.alipay.com.evil.invalid/gateway.do",
        "https://sub.openapi.alipay.com/gateway.do",
        "https://OPENAPI.alipay.com/gateway.do",
        "https://openapi.alipay.com./gateway.do",
        "https://openapi%2ealipay.com/gateway.do",
        "https://openapi.alipay.com:443/gateway.do",
        "https://openapi.alipay.com:80/gateway.do",
        "https://user:pass@openapi.alipay.com/gateway.do",
        "https://@openapi.alipay.com/gateway.do",
        "https://openapi.alipay.com@evil.invalid/gateway.do",
        "https://openapi.alipay.com/gateway.do/",
        "https://openapi.alipay.com/../gateway.do",
        "https://openapi.alipay.com/%67ateway.do",
        "https://openapi.alipay.com/other",
        "https://openapi.alipay.com\\gateway.do",
        "\nhttps://openapi.alipay.com/gateway.do",
        "https://openapi.ali\tpay.com/gateway.do",
    ] {
        rejected(&format!("{base}?{QUERY}"));
    }
    for tail in [
        "#",
        "#fragment",
        " ",
        "\n",
        "\r",
        "\0",
        "\u{7f}",
        "%0D",
        "%09",
        "%00",
        "%ff",
        "&sign=x",
        "&%73ign=x",
        "&sign_type=RSA2",
        "&method=alipay.trade.page.pay",
        "&a=x&a=y",
        "&return_url=x",
        "&%71uit_url=x",
        "&redirect_url=x",
        "&bad",
        "&",
    ] {
        rejected(&format!("{GATEWAY}?{QUERY}{tail}"));
    }
    for query in [
        "",
        "sign=x",
        "method=alipay.trade.page.pay&sign_type=RSA2",
        "method=alipay.trade.page.pay&sign_type=RSA2&sign=",
        "method=alipay.trade.page.pay&sign_type=RSA2&sign=+%20",
        "method=alipay.trade.page.pay&sign=x",
        "sign_type=RSA2&sign=x",
        "method=alipay.trade.page.pay&sign_type=RSA&sign=x",
        "method=alipay.trade.query&sign_type=RSA2&sign=x",
    ] {
        rejected(&format!("{GATEWAY}?{query}"));
    }
}

fn rejected(raw: &str) {
    let failure = submit(response(raw))
        .consume(&input(), |_| panic!("unexpected open"))
        .err()
        .unwrap();
    assert_eq!(failure.code(), GATEWAY_REJECTED);
    assert!(failure.params().is_empty());
}

#[test]
fn binds_action_to_order_attempt_product_and_expiry() {
    let raw = format!("{GATEWAY}?{QUERY}");
    let mut data = response(&raw);
    for (key, value) in [
        ("orderId", "7"),
        ("attemptId", "01"),
        ("state", "PAID"),
        ("attemptState", "UNKNOWN"),
        ("product", "WX_NATIVE"),
        ("action", "NONE"),
    ] {
        let mut invalid = data.clone();
        invalid[key] = json!(value);
        assert!(
            submit(invalid)
                .consume(&input(), |_| panic!("unexpected open"))
                .is_err()
        );
    }
    data["expiresAt"] = json!("2000-01-01T00:00:00");
    let expired = submit(data.clone())
        .consume(&input(), |_| panic!("expired"))
        .unwrap();
    assert!(matches!(expired.action, PayAction::None));
    data["action"] = json!("NONE");
    data["payload"] = Value::Null;
    assert!(
        submit(data.clone())
            .consume(&input(), |_| panic!("replay"))
            .is_ok()
    );
    data.as_object_mut().unwrap().remove("payload");
    assert!(serde_json::from_value::<action::Submit>(data).is_err());
    for (product, action, payload) in [
        ("MOCK", "MOCK", "mockpay:9223372036854775804"),
        ("WX_NATIVE", "QR", "weixin://test"),
    ] {
        let mut data = response(payload);
        data["product"] = json!(product);
        data["action"] = json!(action);
        let mut request = input();
        request.product = serde_json::from_value(json!(product)).unwrap();
        let result = submit(data.clone())
            .consume(&request, |_| panic!("not a link"))
            .unwrap();
        assert_eq!(serde_json::to_value(result).unwrap()["payload"], payload);
        data["payload"] = json!(if action == "MOCK" { "mockpay:7" } else { " " });
        assert!(
            submit(data)
                .consume(&request, |_| panic!("invalid"))
                .is_err()
        );
    }
}

fn service() -> (TempDir, PayService) {
    let dir = TempDir::new().unwrap();
    let secrets = SecretStore::with_backend(dir.path(), MemoryCredentials::default())
        .unwrap()
        .boxed();
    let backend = Arc::new(BackendClient::new(Arc::new(secrets)).unwrap());
    (dir, PayService::new(backend))
}

#[tokio::test]
async fn rejects_invalid_input_and_inactive_sessions_before_network() {
    let (_dir, service) = service();
    for id in [
        "",
        "0",
        "01",
        "+1",
        "-1",
        "1.0",
        "9223372036854775808",
        "1&memberId=2",
    ] {
        let err = service
            .get(PayGetInput {
                session_id: "1".into(),
                id: id.into(),
            })
            .await
            .err()
            .unwrap();
        assert_eq!(err.code(), INPUT_INVALID);
    }
    let mut request = input();
    request.version = 0;
    assert_eq!(
        service
            .submit(request, |_| panic!())
            .await
            .err()
            .unwrap()
            .code(),
        INPUT_INVALID
    );
    assert_eq!(
        service
            .submit(input(), |_| panic!())
            .await
            .err()
            .unwrap()
            .code(),
        SESSION_EXPIRED
    );
    assert!(serde_json::from_value::<PaySubmitInput>(json!({
        "sessionId":"1","orderId":"1","product":"ALI_PC","version":1,"url":"https://example.invalid"
    })).is_err());
}

#[tokio::test]
async fn authenticated_submit_is_single_flight_and_errors_keep_only_codes() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
    let (started, arrived) = oneshot::channel();
    let (release, wait) = oneshot::channel();
    let (received, pending) = oneshot::channel();
    let server = tokio::spawn(async move {
        for (path, data) in [
            (
                "member/auth/login",
                json!({"userId":"1","accessToken":"test","deletionCancelled":false,"expiresTime":4102444800000_i64}),
            ),
            (
                "member/user/get",
                json!({"id":"1","mobile":null,"nickname":"Test","avatar":null}),
            ),
        ] {
            let (mut stream, _) = listener.accept().await.unwrap();
            let req = read(&mut stream).await;
            assert!(req.contains(&format!("/app-api/{path} ")));
            respond(&mut stream, 0, data).await;
        }
        let (mut stream, _) = listener.accept().await.unwrap();
        let req = read(&mut stream).await;
        assert!(req.starts_with("POST /app-api/pay/order/submit "));
        assert!(
            req.to_ascii_lowercase()
                .contains("authorization: bearer test")
        );
        let body: Value = serde_json::from_str(req.split_once("\r\n\r\n").unwrap().1).unwrap();
        let key = body["requestKey"].as_str().unwrap();
        assert_eq!(key.len(), 32);
        assert!(
            key.bytes()
                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_lowercase())
        );
        assert_eq!(
            body,
            json!({"orderId":input().order_id,"product":"ALI_PC","version":1,"requestKey":key})
        );
        started.send(()).unwrap();
        wait.await.unwrap();
        respond(&mut stream, 0, response(&format!("{GATEWAY}?{QUERY}"))).await;
        for code in [1_006_001_001, 403] {
            let (mut stream, _) = listener.accept().await.unwrap();
            let req = read(&mut stream).await;
            assert!(req.starts_with("POST /app-api/pay/order/sync "));
            let body: Value = serde_json::from_str(req.split_once("\r\n\r\n").unwrap().1).unwrap();
            assert_eq!(body, json!({"id":"9","version":2}));
            respond(&mut stream, code, Value::Null).await;
        }
        let (mut delayed, _) = listener.accept().await.unwrap();
        assert!(
            read(&mut delayed)
                .await
                .starts_with("POST /app-api/pay/order/submit ")
        );
        received.send(()).unwrap();
        let (mut logout, _) = listener.accept().await.unwrap();
        assert!(
            read(&mut logout)
                .await
                .starts_with("POST /app-api/member/auth/logout ")
        );
        respond(&mut logout, 0, json!(true)).await;
        // 提交请求仍未得到响应，退出必须自行终止等待。
        let mut end = [0; 1];
        assert_eq!(delayed.read(&mut end).await.unwrap(), 0);
    });
    let (_dir, service) = service();
    service
        .backend
        .login(
            &base,
            "13800000001",
            &SecretString::from("test-only".to_owned()),
            None,
        )
        .await
        .unwrap();
    let opens = AtomicUsize::new(0);
    let first = service.submit(input(), |_| {
        opens.fetch_add(1, Ordering::Relaxed);
        true
    });
    let concurrent = async {
        arrived.await.unwrap();
        let err = service
            .submit(input(), |_| panic!("duplicate"))
            .await
            .err()
            .unwrap();
        assert_eq!(err.code(), SUBMIT_BUSY);
        release.send(()).unwrap();
    };
    let (result, ()) = tokio::join!(first, concurrent);
    assert!(matches!(result.unwrap().action, PayAction::Url));
    assert_eq!(opens.load(Ordering::Relaxed), 1);
    let version = || PayVersionInput {
        session_id: "1".into(),
        id: "9".into(),
        version: 2,
    };
    let conflict = service.sync(version()).await.err().unwrap();
    assert_eq!(conflict.params()["serverCode"], "1006001001");
    assert_eq!(
        service.sync(version()).await.err().unwrap().code(),
        PERMISSION_DENIED
    );
    let (stale, ()) = tokio::join!(service.submit(input(), |_| panic!("old session")), async {
        pending.await.unwrap();
        service.backend.logout().await.unwrap();
    });
    assert_eq!(stale.err().unwrap().code(), SESSION_EXPIRED);
    server.await.unwrap();
}

async fn read(stream: &mut tokio::net::TcpStream) -> String {
    let mut bytes = Vec::new();
    loop {
        assert!(stream.read_buf(&mut bytes).await.unwrap() > 0);
        let text = std::str::from_utf8(&bytes).unwrap();
        if let Some((header, body)) = text.split_once("\r\n\r\n") {
            let size = header
                .lines()
                .find_map(|line| line.strip_prefix("content-length: "));
            if size.is_none_or(|n| n.parse::<usize>().unwrap() == body.len()) {
                return text.to_owned();
            }
        }
    }
}

async fn respond(stream: &mut tokio::net::TcpStream, code: i64, data: Value) {
    let body = json!({"code":code,"data":data,"message":"test","error":null}).to_string();
    let cookie = if data.get("accessToken").is_some() {
        "Set-Cookie: member_refresh=test; HttpOnly; Path=/app-api/member/auth; SameSite=Lax\r\n"
    } else {
        ""
    };
    let header = format!(
        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n{cookie}Content-Length: {}\r\nConnection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(header.as_bytes()).await.unwrap();
    stream.write_all(body.as_bytes()).await.unwrap();
}
