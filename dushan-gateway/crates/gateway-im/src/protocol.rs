use std::time::{SystemTime, UNIX_EPOCH};

use ring::hmac;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

pub const AUDIENCES: [&str; 3] = ["im", "im-service", "im-member"];
pub const APP: &str = "dushan-ai-native";
pub const CHANNEL: &str = "dushan-ai-native:im:down:v1";

pub fn now() -> Result<u64, &'static str> {
    let time = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| "clock")?;
    u64::try_from(time.as_millis()).map_err(|_| "clock")
}

pub fn token(value: &str) -> bool {
    value
        .bytes()
        .all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
}

pub fn hex(value: &str, len: usize) -> bool {
    value.len() == len
        && value
            .bytes()
            .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c))
}

fn id(value: &str) -> bool {
    !value.starts_with('0')
        && value.bytes().all(|c| c.is_ascii_digit())
        && value.parse::<i64>().is_ok()
}

#[derive(Clone, Debug, Deserialize, Eq, PartialEq, Hash)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Target {
    pub domain: String,
    pub account_id: String,
    pub audience: String,
}

impl Target {
    pub fn valid(&self) -> bool {
        id(&self.account_id)
            && matches!(
                (self.domain.as_str(), self.audience.as_str()),
                ("admin", "im" | "im-service") | ("member", "im-member")
            )
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Watermark {
    pub conversation_id: String,
    pub seq: String,
}

#[derive(Deserialize)]
#[serde(
    deny_unknown_fields,
    tag = "action",
    rename_all = "lowercase",
    rename_all_fields = "camelCase"
)]
enum Envelope {
    Deliver {
        v: u8,
        app: String,
        issued_at_ms: u64,
        target: Target,
        conversation_id: String,
        seq: String,
    },
    Refresh {
        v: u8,
        app: String,
        issued_at_ms: u64,
        target: Target,
    },
    Invalidate {
        v: u8,
        app: String,
        issued_at_ms: u64,
        family_tag: String,
    },
}

#[derive(Clone)]
pub struct Hint {
    pub issued: u64,
    // Refresh hints carry no watermark.
    pub watermark: Option<Watermark>,
}

pub enum Event {
    Notify(Target, Hint),
    Revoke(String),
}

pub fn decode(
    key: &hmac::Key,
    app_id: &str,
    packet: &[u8],
    at: u64,
) -> Result<Event, &'static str> {
    if !(33..=4096).contains(&packet.len()) {
        return Err("size");
    }
    let (tag, body) = packet.split_at(32);
    hmac::verify(key, body, tag).map_err(|_| "signature")?;
    let envelope: Envelope = serde_json::from_slice(body).map_err(|_| "schema")?;
    let valid = |app: &str, issued: u64| app == app_id && issued.abs_diff(at) <= 10_000;
    match envelope {
        Envelope::Deliver {
            v: 1,
            app,
            issued_at_ms,
            target,
            conversation_id,
            seq,
        } if valid(&app, issued_at_ms) && target.valid() && id(&conversation_id) && id(&seq) => {
            Ok(Event::Notify(
                target,
                Hint {
                    issued: issued_at_ms,
                    watermark: Some(Watermark {
                        conversation_id,
                        seq,
                    }),
                },
            ))
        }
        Envelope::Refresh {
            v: 1,
            app,
            issued_at_ms,
            target,
        } if valid(&app, issued_at_ms) && target.valid() && target.audience != "im" => {
            Ok(Event::Notify(
                target,
                Hint {
                    issued: issued_at_ms,
                    watermark: None,
                },
            ))
        }
        Envelope::Invalidate {
            v: 1,
            app,
            issued_at_ms,
            family_tag,
        } if valid(&app, issued_at_ms) && hex(&family_tag, 64) => Ok(Event::Revoke(family_tag)),
        _ => Err("invalid"),
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, tag = "decision", rename_all = "lowercase")]
pub enum Decision {
    Keep {},
    Close {},
    Drop {},
    Deliver { frame: Frame },
}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct Empty {}

#[derive(Deserialize, Serialize)]
#[serde(deny_unknown_fields, tag = "type", rename_all_fields = "camelCase")]
pub enum Frame {
    #[serde(rename = "im-message")]
    Employee {
        timestamp: u64,
        sender_id: String,
        payload: Watermark,
    },
    #[serde(rename = "im-service-message")]
    Service { timestamp: u64, payload: Watermark },
    #[serde(rename = "im-service-refresh")]
    Refresh { timestamp: u64, payload: Empty },
}

impl Frame {
    pub fn matches(&self, audience: &str, hint: &Hint) -> bool {
        const MAX: u64 = 9_007_199_254_740_991;
        match (self, audience, &hint.watermark) {
            (
                Self::Employee {
                    timestamp,
                    sender_id,
                    payload,
                },
                "im",
                Some(mark),
            ) => *timestamp <= MAX && id(sender_id) && payload == mark,
            (Self::Service { timestamp, payload }, "im-service" | "im-member", Some(mark)) => {
                *timestamp <= MAX && payload == mark
            }
            (Self::Refresh { timestamp, .. }, "im-service" | "im-member", None) => {
                *timestamp <= MAX
            }
            _ => false,
        }
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
struct Control {
    #[serde(rename = "type")]
    kind: String,
    request_id: Option<String>,
    sender_id: Option<String>,
    timestamp: Option<f64>,
    #[serde(rename = "payload")]
    _payload: Option<serde::de::IgnoredAny>,
}

fn identifier(s: &str) -> bool {
    s.len() <= 128
        && s.as_bytes().first().is_some_and(u8::is_ascii_alphanumeric)
        && s.bytes()
            .all(|c| c.is_ascii_alphanumeric() || b"_.:-".contains(&c))
}

fn valid_message(c: &Control) -> bool {
    c.kind.len() <= 128
        && c.kind.starts_with(|t: char| t.is_ascii_lowercase())
        && c.kind.split('-').all(|s| {
            !s.is_empty()
                && s.bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        })
        && c.request_id.as_deref().is_none_or(identifier)
        && c.sender_id.as_deref().is_none_or(identifier)
        && c.timestamp.is_none_or(|v| v >= 0.)
}

pub fn control(text: &str, at: u64, chinese: bool) -> Option<Value> {
    let message = serde_json::from_str::<Control>(text);
    let (mut reply, request_id) = match message {
        Ok(c) if valid_message(&c) => match c.kind.as_str() {
            "pong" => return None,
            "ping" => (json!({"type":"pong","timestamp":at}), c.request_id),
            _ => (
                json!({"type":"error","timestamp":at,"payload":{"code":1021022,
                "message": if chinese {"WebSocket 消息类型未登记"} else {"Unknown WebSocket message type"}}}),
                c.request_id,
            ),
        },
        _ => (
            json!({"type":"error","timestamp":at,"payload":{"code":1021021,
            "message": if chinese {"WebSocket 消息不符合协议"} else {"Invalid WebSocket message"}}}),
            None,
        ),
    };
    if let Some(req) = request_id {
        reply["requestId"] = Value::String(req);
    }
    Some(reply)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shared_g1_packets() {
        let v: Value = serde_json::from_str(include_str!(
            "../../../../dushan-test/module_im/im_down_v1.json"
        ))
        .unwrap();
        let bytes: Vec<u8> = serde_json::from_value(v["testKeyBytes"].clone()).unwrap();
        let key = hmac::Key::new(hmac::HMAC_SHA256, &bytes);
        for s in v["samples"].as_array().unwrap() {
            let hex = s["tagHex"].as_str().unwrap();
            let mut packet: Vec<_> = (0..64)
                .step_by(2)
                .map(|i| u8::from_str_radix(&hex[i..i + 2], 16).unwrap())
                .collect();
            packet.extend_from_slice(s["utf8"].as_str().unwrap().as_bytes());
            assert_eq!(
                decode(
                    &key,
                    v["app"].as_str().unwrap(),
                    &packet,
                    v["nowMs"].as_u64().unwrap()
                )
                .is_ok(),
                s["expected"] == "accept",
                "{}",
                s["name"]
            );
        }
        assert!(decode(&key, APP, &[0; 4097], 0).is_err());
    }

    #[test]
    fn strict_frames_and_heartbeat() {
        let hint = Hint {
            issued: 1,
            watermark: Some(Watermark {
                conversation_id: "9".into(),
                seq: "3".into(),
            }),
        };
        let mut raw = json!({"type":"im-message","senderId":"1","payload":{"conversationId":"9","seq":"4"},"timestamp":1});
        let frame: Frame = serde_json::from_value(raw.clone()).unwrap();
        assert!(!frame.matches("im", &hint));
        raw["payload"]["text"] = json!("private");
        assert!(serde_json::from_value::<Frame>(raw).is_err());
        assert!(serde_json::from_str::<Decision>(r#"{"decision":"drop","frame":{}}"#).is_err());
        assert_eq!(
            control(r#"{"type":"ping","requestId":"p1"}"#, 1, false).unwrap()["requestId"],
            "p1"
        );
        assert_eq!(control("{}", 1, false).unwrap()["payload"]["code"], 1021021);
        assert_eq!(
            control(r#"{"type":"send"}"#, 1, false).unwrap()["payload"]["code"],
            1021022
        );
    }
}
