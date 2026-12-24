use super::*;
use deskbase_framework::secret::{MemoryCredentials, SecretStore};
use secrecy::SecretString;
use serde_json::{Value, json};
use tempfile::TempDir;
use tokio::{
    io::{AsyncReadExt, AsyncWriteExt},
    net::TcpListener,
};

fn delivery() -> Value {
    json!({"sessionId":"1","requestKey":"A1".repeat(16),"spuId":"11","skuId":"22","spuVersion":1,
    "expectedUnitPriceFen":1250,"quantity":2,"fulfillmentType":"EXPRESS","deliveryTarget":null,
    "receiver":{"name":"测试","mobile":"00000000000","fullAddress":"示例省示例市"}})
}

#[test]
fn delivery_and_amount_are_checked_before_submit() {
    let parse = |v| serde_json::from_value::<TradeCreateInput>(v).unwrap();
    for (field, bad) in [
        ("quantity", json!(100)),
        ("quantity", json!(0)),
        ("expectedUnitPriceFen", json!(5_000_000_000_u64)),
        ("spuId", json!("01")),
        ("skuId", json!("0")),
        ("spuVersion", json!(0)),
        ("requestKey", json!("aa".repeat(16))),
        ("deliveryTarget", json!("a")),
        ("receiver", Value::Null),
    ] {
        let mut value = delivery();
        value[field] = bad;
        assert!(parse(value).validate().is_err(), "{field}");
    }
    let mut manual = delivery();
    manual["fulfillmentType"] = json!("MANUAL");
    manual["deliveryTarget"] = json!("account");
    manual["receiver"] = Value::Null;
    assert!(parse(manual.clone()).validate().is_err());
    manual["quantity"] = json!(1);
    parse(manual.clone()).validate().unwrap();
    manual.as_object_mut().unwrap().remove("receiver");
    assert!(serde_json::from_value::<TradeCreateInput>(manual).is_err());
}

#[tokio::test]
async fn create_binds_member_and_order_and_keeps_the_original_key() {
    let dir = TempDir::new().unwrap();
    let secrets = SecretStore::with_backend(dir.path(), MemoryCredentials::default())
        .unwrap()
        .boxed();
    let backend = Arc::new(BackendClient::new(Arc::new(secrets)).unwrap());
    let service = TradeService::new(backend.clone());
    let request = || serde_json::from_value::<TradeCreateInput>(delivery()).unwrap();
    assert_eq!(
        service.order_create(request()).await.err().unwrap().code(),
        SESSION_EXPIRED
    );
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let base = format!("http://{}", listener.local_addr().unwrap());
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

        let mut expected = delivery();
        expected.as_object_mut().unwrap().remove("sessionId");
        let key = &expected["requestKey"];
        let order = json!({"id":"123","orderNo":key,"version":1,"payOrderId":"456","amountFen":2500,
            "currency":"CNY","expiresAt":"2026-12-22T01:00:00","state":"WAIT_PAY"});
        let mut wrong = order.clone();
        wrong["orderNo"] = json!("F0".repeat(16));
        for (code, data) in [(0, order), (0, wrong), (1_008_002_001, Value::Null)] {
            let (mut stream, _) = listener.accept().await.unwrap();
            let raw = read(&mut stream).await;
            assert!(raw.starts_with("POST /app-api/trade/order/create "));
            assert!(
                raw.to_ascii_lowercase()
                    .contains("authorization: bearer test")
            );
            let body: Value = serde_json::from_str(raw.split_once("\r\n\r\n").unwrap().1).unwrap();
            assert_eq!(body, expected);
            respond(&mut stream, code, data).await;
        }
        let (mut stream, _) = listener.accept().await.unwrap();
        assert!(read(&mut stream).await.starts_with(&format!(
            "GET /app-api/trade/order/page?page=1&pageSize=1&orderNo={} ",
            "A1".repeat(16)
        )));
        respond(&mut stream, 0, json!({"items":[],"total":1})).await;
    });
    backend
        .login(
            &base,
            "13800000001",
            &SecretString::from("test-only".to_owned()),
            None,
        )
        .await
        .unwrap();
    let mut wrong_session = request();
    wrong_session.session_id = "2".to_string();
    assert_eq!(
        service
            .order_create(wrong_session)
            .await
            .err()
            .unwrap()
            .code(),
        SESSION_EXPIRED
    );
    assert_eq!(
        service.order_create(request()).await.unwrap().pay_order_id,
        "456"
    );
    assert_eq!(
        service.order_create(request()).await.err().unwrap().code(),
        PROTOCOL_INVALID
    );
    assert_eq!(
        service
            .order_create(request())
            .await
            .err()
            .unwrap()
            .params()["serverCode"],
        "1008002001"
    );
    let page = TradeOrderPageInput {
        session_id: "1".into(),
        page: 1,
        page_size: 1,
        order_no: Some("A1".repeat(16)),
    };
    assert_eq!(
        service.order_page(page).await.err().unwrap().code(),
        PROTOCOL_INVALID
    );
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

#[test]
fn rejects_shifted_or_invalid_member_timeline_times() {
    for invalid in [
        "2026-12-22T10:00:00Z",
        "2026-12-22 10:00:00",
        "2026-02-29T10:00:00",
        "2026-12-22T10:00:00.1",
    ] {
        assert!(!valid_utc(invalid));
    }
    assert!(valid_utc("2026-12-22T10:00:00"));
}
