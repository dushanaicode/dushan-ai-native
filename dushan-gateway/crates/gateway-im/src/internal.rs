use std::{fs, time::Duration};

use reqwest::{Certificate, Client, Identity, StatusCode, header::HeaderValue};
use serde::{Deserialize, de::DeserializeOwned};
use serde_json::{Value, json};
use tokio::{sync::Semaphore, time::timeout};

use crate::protocol::{self, APP, AUDIENCES, Decision, Hint, Target};

const INTERNAL: &str = "https://https:8443/internal/im/ws";
const LIMIT: Duration = Duration::from_secs(2);

pub struct Api {
    client: Client,
    token: HeaderValue,
    calls: Semaphore,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Reply<T> {
    code: u32,
    data: Option<T>,
    #[serde(rename = "message")]
    _message: String,
    error: Option<serde::de::IgnoredAny>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Ready {
    v: u8,
    mode: String,
    audiences: Vec<String>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields, rename_all = "camelCase")]
pub struct Binding {
    v: u8,
    app: String,
    pub client_id: String,
    #[serde(rename = "ref")]
    reference: String,
    pub family_tag: String,
    domain: String,
    account_id: String,
    pub audience: String,
    pub expires_at_ms: u64,
}

impl Binding {
    pub fn target(&self) -> Target {
        Target {
            domain: self.domain.clone(),
            account_id: self.account_id.clone(),
            audience: self.audience.clone(),
        }
    }
}

#[derive(Debug, PartialEq)]
pub enum Failure {
    Denied,
    Unavailable,
    // G1 uses the same denial for a forbidden account and an invalid gateway credential.
    AmbiguousDenial,
}

pub fn ca() -> Result<Certificate, &'static str> {
    Certificate::from_pem(&fs::read("/run/secrets/im-ca").map_err(|_| "im-ca")?)
        .map_err(|_| "im-ca")
}

impl Api {
    #[cfg(test)]
    pub fn saturated() -> Self {
        static TLS: std::sync::Once = std::sync::Once::new();
        TLS.call_once(|| {
            rustls::crypto::ring::default_provider()
                .install_default()
                .unwrap()
        });
        // Exhaust the shared call budget without opening a network connection.
        Self {
            client: Client::builder()
                .no_proxy()
                .tls_certs_only([] as [Certificate; 0])
                .build()
                .unwrap(),
            token: HeaderValue::from_static("test"),
            calls: Semaphore::new(0),
        }
    }

    pub fn new(secret: &str) -> Result<Self, &'static str> {
        let mut token = HeaderValue::from_str(secret).map_err(|_| "gateway_token")?;
        token.set_sensitive(true);
        let mut identity = fs::read("/run/secrets/im-client-cert").map_err(|_| "im-client-cert")?;
        identity.push(b'\n');
        identity.extend(fs::read("/run/secrets/im-client-key").map_err(|_| "im-client-key")?);
        let client = Client::builder()
            .https_only(true)
            .no_proxy()
            .http1_only()
            .tls_certs_only([ca()?])
            .identity(Identity::from_pem(&identity).map_err(|_| "client_identity")?)
            .retry(reqwest::retry::never())
            .redirect(reqwest::redirect::Policy::none())
            .timeout(LIMIT)
            .build()
            .map_err(|_| "internal_tls")?;
        Ok(Self {
            client,
            token,
            calls: Semaphore::new(256),
        })
    }

    async fn post<T: DeserializeOwned>(&self, path: &str, body: Value) -> Result<T, Failure> {
        timeout(LIMIT, async {
            let _permit = self
                .calls
                .acquire()
                .await
                .map_err(|_| Failure::Unavailable)?;
            let mut response = self
                .client
                .post(format!("{INTERNAL}/{path}"))
                .header("X-IM-Gateway-Token", self.token.clone())
                .json(&body)
                .send()
                .await
                .map_err(|_| Failure::Unavailable)?;
            match response.status() {
                StatusCode::OK => {}
                StatusCode::UNAUTHORIZED | StatusCode::FORBIDDEN => {
                    return Err(Failure::AmbiguousDenial);
                }
                _ => return Err(Failure::Unavailable),
            }
            let mut bytes = Vec::new();
            while let Some(chunk) = response.chunk().await.map_err(|_| Failure::Unavailable)? {
                if bytes.len() + chunk.len() > 65_536 {
                    return Err(Failure::Unavailable);
                }
                bytes.extend_from_slice(&chunk);
            }
            let reply: Reply<T> =
                serde_json::from_slice(&bytes).map_err(|_| Failure::Unavailable)?;
            match reply.code {
                0 if reply.error.is_none() => reply.data.ok_or(Failure::Unavailable),
                1_004_007 => Err(Failure::AmbiguousDenial),
                1_004_001..=1_004_006 | 1_004_008 | 1_021_011 | 1_021_012 if path == "consume" => {
                    Err(Failure::Denied)
                }
                _ => Err(Failure::Unavailable),
            }
        })
        .await
        .map_err(|_| Failure::Unavailable)?
    }

    pub async fn ready(&self) -> Result<(), &'static str> {
        let reply: Ready = self
            .post("check", json!({"v":1,"op":"ready"}))
            .await
            .map_err(|_| "check_ready")?;
        if reply.v != 1 || reply.mode != "gateway" || reply.audiences != AUDIENCES {
            return Err("mode_or_audiences");
        }
        Ok(())
    }

    pub async fn consume(
        &self,
        ticket: &str,
        audience: &str,
        origin: &str,
    ) -> Result<Binding, Failure> {
        let b: Binding = self
            .post(
                "consume",
                json!({"v":1,"ticket":ticket,"audience":audience,"origin":origin}),
            )
            .await?;
        if b.v != 1
            || b.app != APP
            || b.audience != audience
            || !b.target().valid()
            || !protocol::hex(&b.client_id, 32)
            || !protocol::hex(&b.family_tag, 64)
            || b.reference.len() != 64
            || !protocol::token(&b.reference)
        {
            return Err(Failure::Unavailable);
        }
        if b.expires_at_ms <= protocol::now().map_err(|_| Failure::Unavailable)? {
            return Err(Failure::Denied);
        }
        Ok(b)
    }

    pub async fn check(&self, b: &Binding, hint: Option<&Hint>) -> Result<Decision, Failure> {
        let mut body =
            json!({"v":1,"clientId":b.client_id,"ref":b.reference,"audience":b.audience});
        body["op"] = match hint {
            None => json!("session"),
            Some(Hint {
                watermark: None, ..
            }) => json!("refresh"),
            Some(Hint {
                watermark: Some(mark),
                ..
            }) => {
                body["conversationId"] = json!(mark.conversation_id);
                body["seq"] = json!(mark.seq);
                json!("delivery")
            }
        };
        let decision = self.post("check", body).await?;
        match (&decision, hint) {
            (Decision::Close {}, _) | (Decision::Keep {}, None) | (Decision::Drop {}, Some(_)) => {
                Ok(decision)
            }
            (Decision::Deliver { frame }, Some(h)) if frame.matches(&b.audience, h) => Ok(decision),
            _ => Err(Failure::Unavailable),
        }
    }
}
