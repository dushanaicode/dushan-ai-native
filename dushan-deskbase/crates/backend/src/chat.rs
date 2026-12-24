//! 只在 Rust 中签发、消费一次票。实时帧只能提示刷新，正文一律由会员 HTTP 接口读取。
use std::time::Duration;

use deskbase_framework::error::AppError;
use futures_util::{SinkExt, StreamExt};
use reqwest::Method;
use serde::{Deserialize, Serialize};
use tokio::time::{Instant, sleep, timeout, timeout_at};
use tokio_tungstenite::{
    connect_async_with_config,
    tungstenite::{
        Message, client::IntoClientRequest, handshake::client::Request, http::HeaderValue,
        protocol::WebSocketConfig,
    },
};
use ts_rs::TS;

use crate::{
    BackendClient, NETWORK_TIMEOUT, NETWORK_UNREACHABLE, PROTOCOL_INVALID, ServerUrl,
    webview_origin,
};

const AUDIENCE: &str = "im-member";
const OPEN: Duration = Duration::from_secs(10);
const HEARTBEAT: Duration = Duration::from_secs(30);
const PONG: Duration = Duration::from_secs(15);

#[derive(Serialize, TS)]
#[serde(
    tag = "type",
    rename_all = "camelCase",
    rename_all_fields = "camelCase"
)]
pub enum ChatHint {
    Connected,
    Disconnected,
    Refresh,
    Message {
        conversation_id: String,
        seq: String,
    },
}

fn invalid() -> AppError {
    AppError::new(PROTOCOL_INVALID)
}

fn upgrade(server: &ServerUrl, ticket: &str) -> Result<Request, AppError> {
    if !(16..=512).contains(&ticket.len())
        || !ticket
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
    {
        return Err(invalid());
    }
    let mut url =
        reqwest::Url::parse(&format!("{}/api/ws", server.as_str())).map_err(|_| invalid())?;
    // ServerUrl 已限制明文为回环。保留部署路径和端口，不跟随重定向。
    let scheme = match url.scheme() {
        "https" => "wss",
        "http" => "ws",
        _ => return Err(invalid()),
    };
    url.set_scheme(scheme).map_err(|_| invalid())?;
    url.query_pairs_mut()
        .append_pair("ticket", ticket)
        .append_pair("audience", AUDIENCE);
    let mut request = url.as_str().into_client_request().map_err(|_| invalid())?;
    request
        .headers_mut()
        .insert("Origin", HeaderValue::from_static(webview_origin()));
    Ok(request)
}

fn positive(value: &str) -> bool {
    !value.starts_with('0')
        && value.bytes().all(|b| b.is_ascii_digit())
        && value.parse::<i64>().is_ok()
}

fn decode(text: &str) -> Result<ChatHint, AppError> {
    #[derive(Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Envelope<'a> {
        #[serde(rename = "type")]
        kind: &'a str,
        timestamp: u64,
        payload: serde_json::Value,
    }
    #[derive(Deserialize)]
    #[serde(rename_all = "camelCase", deny_unknown_fields)]
    struct Watermark {
        conversation_id: String,
        seq: String,
    }
    #[derive(Deserialize)]
    #[serde(rename_all = "camelCase", deny_unknown_fields)]
    struct Connected {
        client_id: String,
        audience: String,
    }

    let envelope: Envelope = serde_json::from_str(text).map_err(|_| invalid())?;
    if envelope.timestamp > 9_007_199_254_740_991 {
        return Err(invalid());
    }
    match envelope.kind {
        "connect" => {
            let data: Connected =
                serde_json::from_value(envelope.payload).map_err(|_| invalid())?;
            if data.client_id.is_empty() || data.audience != AUDIENCE {
                return Err(invalid());
            }
            Ok(ChatHint::Connected)
        }
        "im-service-refresh" if envelope.payload == serde_json::json!({}) => Ok(ChatHint::Refresh),
        "im-service-message" => {
            let Watermark {
                conversation_id,
                seq,
            } = serde_json::from_value(envelope.payload).map_err(|_| invalid())?;
            if !positive(&conversation_id) || !positive(&seq) {
                return Err(invalid());
            }
            Ok(ChatHint::Message {
                conversation_id,
                seq,
            })
        }
        _ => Err(invalid()),
    }
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
struct Control {
    #[serde(rename = "type")]
    kind: String,
    timestamp: u64,
    request_id: Option<String>,
}

fn control(text: &str) -> Result<Control, AppError> {
    let frame: Control = serde_json::from_str(text).map_err(|_| invalid())?;
    if frame.timestamp > 9_007_199_254_740_991
        || !matches!(frame.kind.as_str(), "ping" | "pong")
        || frame.request_id.as_ref().is_some_and(|id| {
            !(1..=128).contains(&id.len())
                || !id.as_bytes()[0].is_ascii_alphanumeric()
                || !id
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b':' | b'-'))
        })
    {
        return Err(invalid());
    }
    Ok(frame)
}

#[derive(PartialEq)]
enum Closed {
    Stop,
    Retry,
    Refresh(u64),
}

fn closed(code: u16, generation: u64) -> Closed {
    match code {
        1000 | 1003 | 1008 | 1009 | 4002 => Closed::Stop,
        4001 => Closed::Refresh(generation),
        _ => Closed::Retry,
    }
}

pub(crate) async fn backoff(retries: &mut u32) -> bool {
    if *retries >= 5 {
        return false;
    }
    sleep(Duration::from_secs(3 << *retries)).await;
    *retries += 1;
    true
}

impl BackendClient {
    async fn chat_connection<F: Future<Output = Result<(), AppError>> + Send>(
        &self,
        id: u64,
        notify: &(impl Fn(ChatHint) -> F + Sync),
    ) -> Result<Closed, AppError> {
        let (server, generation, ticket) = self
            .request_json_with_generation::<_, String>(
                id,
                Method::POST,
                "/im/websocket-ticket",
                Some(&serde_json::json!({"audience":AUDIENCE})),
            )
            .await?;
        self.require_session(id)?;
        let request = upgrade(&server, &ticket)?;
        let config = WebSocketConfig::default()
            .max_message_size(Some(16 * 1024))
            .max_frame_size(Some(16 * 1024));
        let (mut socket, _) = timeout(
            OPEN,
            connect_async_with_config(request, Some(config), false),
        )
        .await
        .map_err(|_| AppError::new(NETWORK_TIMEOUT))?
        .map_err(|_| AppError::new(NETWORK_UNREACHABLE))?;
        let mut connected = false;
        let mut waiting = false;
        let mut deadline = Instant::now() + OPEN;
        loop {
            let reply = match timeout_at(deadline, socket.next()).await {
                Err(_) if !connected || waiting => return Ok(Closed::Retry),
                Err(_) => {
                    waiting = true;
                    deadline = Instant::now() + PONG;
                    Message::text(r#"{"type":"ping"}"#)
                }
                Ok(Some(Ok(Message::Text(text)))) => {
                    if connected && let Ok(frame) = control(&text) {
                        if frame.kind == "pong" {
                            if waiting && frame.request_id.is_none() {
                                waiting = false;
                                deadline = Instant::now() + HEARTBEAT;
                            }
                            continue;
                        }
                        let mut pong = serde_json::json!({"type":"pong"});
                        if let Some(key) = frame.request_id {
                            pong["requestId"] = key.into();
                        }
                        Message::text(pong.to_string())
                    } else {
                        let hint = decode(&text)?;
                        match (&hint, connected) {
                            (ChatHint::Connected, false) => {
                                connected = true;
                                deadline = Instant::now() + HEARTBEAT;
                            }
                            (ChatHint::Connected, true) | (_, false) => return Err(invalid()),
                            (_, true) => {}
                        }
                        self.require_session(id)?;
                        notify(hint).await?;
                        continue;
                    }
                }
                Ok(Some(Ok(Message::Ping(_) | Message::Pong(_)))) => continue,
                Ok(Some(Ok(Message::Close(Some(frame))))) => {
                    return Ok(closed(frame.code.into(), generation));
                }
                Ok(Some(Ok(Message::Close(None))) | Some(Err(_)) | None) => {
                    return Ok(Closed::Retry);
                }
                Ok(Some(Ok(_))) => return Err(invalid()),
            };
            self.require_session(id)?;
            if !matches!(timeout(OPEN, socket.send(reply)).await, Ok(Ok(()))) {
                return Ok(Closed::Retry);
            }
        }
    }

    /// 仅重试原地址，每次单独签票。停止重连时仍允许窗口核对 HTTP 历史。
    pub async fn watch_chat<F: Future<Output = Result<(), AppError>> + Send>(
        &self,
        id: u64,
        notify: impl Fn(ChatHint) -> F + Sync,
    ) -> Result<(), AppError> {
        let mut retries = 0;
        let mut auth = 0;
        loop {
            let started = Instant::now();
            let outcome = self.chat_connection(id, &notify).await;
            self.require_session(id)?;
            notify(ChatHint::Disconnected).await?;
            if started.elapsed() >= HEARTBEAT {
                retries = 0;
                auth = 0;
            }
            match outcome {
                Ok(Closed::Stop) => return Ok(()),
                Err(error) if error.code() == PROTOCOL_INVALID => return Ok(()),
                Ok(Closed::Refresh(generation)) if auth < 3 => {
                    auth += 1;
                    if self
                        .refresh_chat_session(id, generation, &mut retries)
                        .await
                        .is_err()
                    {
                        // 只有已撤销的会话终止流。其余情况保留窗口和 HTTP 核对进度。
                        return self.require_session(id).map(|_| ());
                    }
                    sleep(Duration::from_millis(500)).await;
                    continue;
                }
                Ok(Closed::Refresh(_)) => return Ok(()),
                Err(error)
                    if !matches!(
                        error.code(),
                        NETWORK_TIMEOUT
                            | NETWORK_UNREACHABLE
                            | crate::RATE_LIMITED
                            | crate::SERVER_ERROR
                    ) =>
                {
                    return Err(error);
                }
                _ => {}
            }
            if !backoff(&mut retries).await {
                return Ok(());
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn chat_upgrade_is_same_origin_and_ticket_only() {
        for (base, expected) in [
            ("https://example.org:8443/sub", "wss://example.org:8443/sub"),
            ("http://127.0.0.1:1234", "ws://127.0.0.1:1234"),
        ] {
            let server = ServerUrl::parse(base).unwrap();
            let req = upgrade(&server, "abcdefghijk123_-").unwrap();
            assert_eq!(
                req.uri().to_string(),
                format!("{expected}/api/ws?ticket=abcdefghijk123_-&audience=im-member")
            );
            assert_eq!(req.headers()["origin"], webview_origin());
            for header in ["cookie", "authorization", "sec-websocket-protocol"] {
                assert!(!req.headers().contains_key(header));
            }
            for bad in [
                "short",
                "abcdefghijklmnop&",
                "abcdefghijklmnop?",
                &"a".repeat(513),
            ] {
                assert!(upgrade(&server, bad).is_err());
            }
        }
    }

    #[test]
    fn chat_hint_rejects_extra_data_and_wrong_audience() {
        assert!(matches!(
            decode(
                r#"{"type":"connect","timestamp":1,"payload":{"clientId":"c","audience":"im-member"}}"#
            ),
            Ok(ChatHint::Connected)
        ));
        assert!(matches!(
            decode(r#"{"type":"im-service-refresh","timestamp":1,"payload":{}}"#),
            Ok(ChatHint::Refresh)
        ));
        assert!(matches!(
            decode(
                r#"{"type":"im-service-message","timestamp":1,"payload":{"conversationId":"3","seq":"9223372036854775807"}}"#
            ),
            Ok(ChatHint::Message { .. })
        ));
        for bad in [
            r#"{"type":"connect","timestamp":1,"payload":{"clientId":"c","audience":"im-service"}}"#,
            r#"{"type":"im-service-refresh","timestamp":1,"payload":{"text":"x"}}"#,
            r#"{"type":"im-service-message","timestamp":1,"senderId":"1","payload":{"conversationId":"1","seq":"2"}}"#,
            r#"{"type":"im-service-message","timestamp":1,"payload":{"conversationId":"1","seq":"9223372036854775808"}}"#,
            r#"{"type":"im-service-message","timestamp":1,"payload":{"conversationId":"1","seq":"01"}}"#,
            r#"{"type":"im-service-message","timestamp":1,"payload":{"conversationId":"1","seq":"1","text":"x"}}"#,
            r#"{"type":"im-service-refresh","timestamp":9007199254740992,"payload":{}}"#,
        ] {
            assert!(decode(bad).is_err());
        }
        assert!(control(r#"{"type":"ping","requestId":"control-1","timestamp":2}"#).is_ok());
        assert!(control(r#"{"type":"pong","timestamp":2,"text":"x"}"#).is_err());
        for code in [1000, 1003, 1008, 1009, 4002] {
            assert!(closed(code, 7) == Closed::Stop);
        }
        for code in [1001, 1013, 4003] {
            assert!(closed(code, 7) == Closed::Retry);
        }
        assert!(closed(4001, 7) == Closed::Refresh(7));
    }
}
