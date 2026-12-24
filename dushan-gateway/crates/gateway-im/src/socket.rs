use std::{
    sync::{Arc, atomic::Ordering::Relaxed},
    time::Duration,
};

use axum::{
    extract::{
        RawQuery, State, WebSocketUpgrade,
        ws::{CloseFrame, Message, WebSocket},
    },
    http::{HeaderMap, StatusCode},
    response::Response,
};
use gateway_core::{Inbox, Stop};
use serde_json::json;
use tokio::{
    sync::{mpsc, watch},
    time::{Instant, interval_at, sleep, sleep_until, timeout},
};

use crate::{
    App, Status,
    internal::{Binding, Failure},
    protocol::{self, AUDIENCES, Decision, Hint},
    routes::Registration,
};

const BUSY: StatusCode = StatusCode::SERVICE_UNAVAILABLE;
const REJECT: StatusCode = StatusCode::FORBIDDEN;

fn query(raw: &str) -> Option<(&str, &str)> {
    let (first, second) = raw.split_once('&')?;
    let (ticket, audience) = match (first.split_once('=')?, second.split_once('=')?) {
        (("ticket", t), ("audience", a)) | (("audience", a), ("ticket", t)) => (t, a),
        _ => return None,
    };
    ((16..=512).contains(&ticket.len()) && protocol::token(ticket) && AUDIENCES.contains(&audience))
        .then_some((ticket, audience))
}

fn forbidden(headers: &HeaderMap) -> bool {
    headers.keys().any(|k| {
        matches!(
            k.as_str().replace(['-', '_'], "").as_str(),
            "secwebsocketprotocol"
                | "authorization"
                | "ximgatewaytoken"
                | "xauthorization"
                | "proxyauthorization"
                | "xforwardedauthorization"
                | "xauthtoken"
                | "authtoken"
                | "refreshtoken"
                | "xrefreshtoken"
                | "token"
                | "accesstoken"
                | "xtoken"
                | "xaccesstoken"
        )
    })
}

impl App {
    // Only an ambiguous denial needs a second, identity-only check. Never consume a ticket twice.
    async fn user_denied(&self, epoch: u64, failure: Failure) -> bool {
        match failure {
            Failure::Denied => true,
            Failure::Unavailable => false,
            Failure::AmbiguousDenial if self.check_ready().await.is_ok() => true,
            Failure::AmbiguousDenial => {
                crate::invalidate(&self.status, epoch);
                false
            }
        }
    }

    async fn consume(
        &self,
        epoch: u64,
        ticket: &str,
        audience: &str,
        origin: &str,
    ) -> Result<Binding, StatusCode> {
        let start = Instant::now();
        let result = self.api.consume(ticket, audience, origin).await;
        self.metrics
            .consume
            .record(start.elapsed(), result.is_err());
        match result {
            Ok(binding) => Ok(binding),
            Err(failure) => Err(if self.user_denied(epoch, failure).await {
                REJECT
            } else {
                BUSY
            }),
        }
    }
}

pub async fn upgrade(
    State(app): State<Arc<App>>,
    RawQuery(raw): RawQuery,
    headers: HeaderMap,
    ws: WebSocketUpgrade,
) -> Result<Response, StatusCode> {
    let started = Instant::now();
    let generation = *app.status.borrow();
    if !generation.ready() {
        return Err(BUSY);
    }
    let pending = app.capacity.handshake().map_err(|_| BUSY)?;
    let (ticket, audience) = query(raw.as_deref().ok_or(REJECT)?).ok_or(REJECT)?;
    let mut origins = headers.get_all("origin").iter();
    let origin = origins.next().ok_or(REJECT)?.to_str().map_err(|_| REJECT)?;
    if forbidden(&headers)
        || origins.next().is_some()
        || !match audience {
            "im-member" => matches!(origin, "http://tauri.localhost" | "tauri://localhost"),
            _ => origin == app.origin,
        }
    {
        return Err(REJECT);
    }
    let chinese = headers
        .get("accept-language")
        .is_some_and(|v| v.as_bytes().starts_with(b"zh"));
    let binding = app
        .consume(generation.epoch, ticket, audience, origin)
        .await?;
    let connection = app.capacity.reserve(&binding.client_id).map_err(|_| BUSY)?;
    let (registration, inbox) = Registration::new(
        &app.routes,
        binding.target(),
        &binding.family_tag,
        connection,
    )
    .map_err(|_| BUSY)?;
    let current = *app.status.borrow();
    if !current.ready()
        || current.epoch != generation.epoch
        || started.elapsed() >= Duration::from_secs(10)
    {
        return Err(BUSY);
    }
    Ok(ws
        // Consume a bounded frame before rejecting an oversized message. Dropping a
        // partially read TCP frame can reset the connection before 1009 arrives.
        .max_frame_size(128 * 1024)
        .max_message_size(65_536)
        .on_upgrade(move |socket| async move {
            drop(pending);
            let _registration = registration;
            let peer = Peer {
                app,
                binding,
                epoch: generation.epoch,
                chinese,
            };
            peer.run(socket, inbox).await;
        }))
}

struct Peer {
    app: Arc<App>,
    binding: Binding,
    epoch: u64,
    chinese: bool,
}

fn at() -> Result<u64, u16> {
    protocol::now().map_err(|_| 1013u16)
}

impl Peer {
    async fn run(&self, ws: WebSocket, mut inbox: Inbox<Hint>) {
        let mut ws = Some(ws);
        let mut state = self.app.status.subscribe();
        let expires = match at() {
            Ok(now) => self.binding.expires_at_ms.saturating_sub(now),
            Err(code) => {
                tracing::error!(code, "clock");
                return;
            }
        };
        let mut signal = inbox.stop.clone();
        let code = tokio::select! {
            biased;
            _ = signal.wait_for(Option::is_some) => match *inbox.stop.borrow() {
                Some(Stop::Revoked) => 4001,
                Some(Stop::Overloaded) => {
                    self.app.metrics.window_peak.fetch_max(inbox.data.max_capacity(), Relaxed);
                    self.app.metrics.window_full.fetch_add(1, Relaxed);
                    1013
                }
                None => 1013,
            },
            _ = state.wait_for(|s| s.epoch != self.epoch) => {
                if self.app.status.borrow().stopping { 1001 } else { 1013 }
            },
            _ = sleep(Duration::from_millis(expires)) => 4001,
            result = self.session(&mut ws, &mut inbox.data, &inbox.stop) => match result {
                Err(code) => code,
                Ok(()) => {
                    tracing::info!(reason = "peer", "close");
                    return;
                },
            }
        };
        inbox.data.close();
        drop(inbox);
        let Some(mut ws) = ws else {
            tracing::warn!(code, "interrupted_write");
            return;
        };
        tracing::info!(code, "close");
        if !matches!(
            timeout(
                gateway_core::WRITE_LIMIT,
                ws.send(Message::Close(Some(CloseFrame {
                    code,
                    reason: "".into(),
                })))
            )
            .await,
            Ok(Ok(()))
        ) {
            tracing::warn!(reason = "close_write");
        }
    }

    fn current(&self, stop: &watch::Receiver<Option<Stop>>) -> Result<(), u16> {
        let Status {
            epoch,
            stopping,
            checked,
        } = *self.app.status.borrow();
        if stopping {
            return Err(1001);
        }
        if epoch != self.epoch || checked.is_none_or(|t| t.elapsed() >= Duration::from_secs(10)) {
            return Err(1013);
        }
        if self.binding.expires_at_ms <= at()? || *stop.borrow() == Some(Stop::Revoked) {
            return Err(4001);
        }
        if stop.borrow().is_some() {
            return Err(1013);
        }
        Ok(())
    }

    async fn send(
        &self,
        ws: &mut Option<WebSocket>,
        stop: &watch::Receiver<Option<Stop>>,
        value: impl serde::Serialize,
    ) -> Result<(), u16> {
        let text = serde_json::to_string(&value).map_err(|_| 1013u16)?;
        self.current(stop)?;
        gateway_core::write(ws, async move |socket| {
            socket.send(Message::Text(text.into())).await
        })
        .await
        .map_err(|_| {
            self.app.metrics.write_failed.fetch_add(1, Relaxed);
            1013u16
        })
    }

    async fn check(&self, hint: Option<&Hint>) -> Result<Decision, u16> {
        let start = Instant::now();
        let result = self.app.api.check(&self.binding, hint).await;
        let timing = if hint.is_some() {
            &self.app.metrics.delivery
        } else {
            &self.app.metrics.session
        };
        timing.record(start.elapsed(), result.is_err());
        match result {
            Ok(Decision::Close {}) => Err(4001),
            Ok(d) => Ok(d),
            Err(failure) => Err(if self.app.user_denied(self.epoch, failure).await {
                4001
            } else {
                1013
            }),
        }
    }

    async fn session(
        &self,
        ws: &mut Option<WebSocket>,
        input: &mut mpsc::Receiver<Hint>,
        stop: &watch::Receiver<Option<Stop>>,
    ) -> Result<(), u16> {
        let b = &self.binding;
        let connect = json!({
            "type": "connect",
            "payload": {"clientId": b.client_id, "audience": b.audience},
            "timestamp": at()?,
        });
        self.send(ws, stop, connect).await?;
        let spread = u64::from_str_radix(&b.client_id[..4], 16).map_err(|_| 1013u16)? % 10_000;
        let mut validate = interval_at(
            Instant::now() + Duration::from_millis(spread),
            Duration::from_secs(10),
        );
        let mut validations = 0;
        let mut idle = Instant::now() + Duration::from_secs(90);
        loop {
            tokio::select! {
                _ = sleep_until(idle) => return Err(4002),
                _ = validate.tick() => {
                    self.check(None).await?;
                    validations += 1;
                    if validations == 3 {
                        self.send(ws, stop, json!({"type": "ping", "timestamp": at()?})).await?;
                        validations = 0;
                    }
                }
                msg = input.recv() => {
                    let hint = msg.ok_or(1013u16)?;
                    let metrics = &self.app.metrics;
                    // A concurrent offer can already have reused the slot just released.
                    let depth = (input.len() + 1).min(input.max_capacity());
                    metrics.window_peak.fetch_max(depth, Relaxed);
                    if at()?.abs_diff(hint.issued) > 10_000 {
                        metrics.expired.fetch_add(1, Relaxed);
                        continue;
                    }
                    if let Decision::Deliver { frame } = self.check(Some(&hint)).await? {
                        if at()?.abs_diff(hint.issued) > 10_000 {
                            metrics.expired.fetch_add(1, Relaxed);
                            continue;
                        }
                        self.send(ws, stop, frame).await?;
                        metrics.delivered.fetch_add(1, Relaxed);
                    } else {
                        metrics.denied.fetch_add(1, Relaxed);
                    }
                }
                incoming = ws.as_mut().ok_or(1013u16)?.recv() => match incoming {
                    None | Some(Ok(Message::Close(_))) => return Ok(()),
                    Some(Err(error)) => {
                        // Axum erases tungstenite's capacity error at the transport boundary.
                        let capacity = error.to_string().contains("Space limit exceeded");
                        return Err(if capacity { 1009 } else { 1002 });
                    }
                    Some(Ok(Message::Binary(_))) => return Err(1003),
                    Some(Ok(Message::Text(text))) => {
                        self.current(stop)?;
                        idle = Instant::now() + Duration::from_secs(90);
                        if let Some(reply) = protocol::control(&text, at()?, self.chinese) {
                            self.send(ws, stop, reply).await?;
                        }
                    }
                    Some(Ok(Message::Ping(_) | Message::Pong(_))) => {}
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        internal::Api,
        protocol::{Event, Frame, Watermark},
    };

    fn window(app: &Arc<App>, account: &str, client_id: &str) -> Peer {
        let binding = serde_json::from_value(json!({
            "v": 1, "clientId": client_id, "ref": "r".repeat(64), "app": protocol::APP,
            "domain": "admin", "accountId": account, "audience": "im",
            "familyTag": client_id.repeat(2), "expiresAtMs": at().unwrap() + 60_000,
        }))
        .unwrap();
        Peer {
            app: app.clone(),
            binding,
            epoch: 7,
            chinese: false,
        }
    }

    fn online() -> Arc<App> {
        Arc::new(App {
            api: Api::saturated(),
            redis: crate::subscription::client("test").unwrap(),
            status: watch::Sender::new(Status {
                epoch: 7,
                checked: Some(Instant::now()),
                stopping: false,
            }),
            key: ring::hmac::Key::new(ring::hmac::HMAC_SHA256, &[0; 32]),
            origin: "https://example.com".to_owned(),
            routes: Arc::default(),
            capacity: gateway_core::Capacity::default(),
            metrics: Arc::default(),
        })
    }

    fn register(peer: &Peer) -> (Registration, Inbox<Hint>) {
        Registration::new(
            &peer.app.routes,
            peer.binding.target(),
            &peer.binding.family_tag,
            peer.app.capacity.reserve(&peer.binding.client_id).unwrap(),
        )
        .unwrap()
    }

    fn assert_unaffected(peer: &Peer, mut inbox: Inbox<Hint>) {
        let app = &peer.app;
        assert_eq!(app.status.borrow().epoch, 7);
        assert!(app.status.borrow().ready());
        let payload = Watermark {
            conversation_id: "3".into(),
            seq: "4".into(),
        };
        app.routes.lock().unwrap().dispatch(Event::Notify(
            peer.binding.target(),
            Hint {
                issued: at().unwrap(),
                watermark: Some(payload.clone()),
            },
        ));
        let hint = inbox.data.try_recv().unwrap();
        let frame = Frame::Employee {
            timestamp: at().unwrap(),
            sender_id: "1".into(),
            payload,
        };
        assert!(frame.matches(&peer.binding.audience, &hint));
        peer.current(&inbox.stop).unwrap();
    }

    #[test]
    fn two_replicas_dispatch_only_to_local_matching_windows() {
        let a = online();
        let b = online();
        let first = window(&a, "1", &"a".repeat(32));
        let second = window(&b, "1", &"b".repeat(32));
        let unrelated = window(&b, "2", &"c".repeat(32));
        let (registration, left) = register(&first);
        let (_second, right) = register(&second);
        let (_other, other) = register(&unrelated);
        let publish = || {
            for app in [&a, &b] {
                app.routes.lock().unwrap().dispatch(Event::Notify(
                    first.binding.target(),
                    Hint {
                        issued: at().unwrap(),
                        watermark: None,
                    },
                ));
            }
        };
        publish();
        assert_eq!(
            (left.data.len(), right.data.len(), other.data.len()),
            (1, 1, 0)
        );
        drop(registration);
        publish();
        assert_eq!(
            (left.data.len(), right.data.len(), other.data.len()),
            (1, 2, 0)
        );
        assert_eq!(a.capacity.counts(), (0, 0));
        assert_eq!(b.capacity.counts(), (0, 2));
    }

    #[tokio::test]
    async fn consume_timeout_preserves_other_window_and_subscription() {
        let app = online();
        let other = window(&app, "2", &"b".repeat(32));
        let (_route, inbox) = register(&other);
        assert!(matches!(
            app.consume(7, &"x".repeat(64), "im", &app.origin).await,
            Err(BUSY)
        ));
        assert_unaffected(&other, inbox);
    }

    #[tokio::test]
    async fn delivery_timeout_preserves_other_window_and_subscription() {
        let app = online();
        let other = window(&app, "2", &"b".repeat(32));
        let (_route, inbox) = register(&other);
        let peer = window(&app, "1", &"a".repeat(32));
        let hint = Hint {
            issued: at().unwrap(),
            watermark: Some(Watermark {
                conversation_id: "1".into(),
                seq: "2".into(),
            }),
        };
        assert!(matches!(peer.check(Some(&hint)).await, Err(1013)));
        assert_unaffected(&other, inbox);
    }

    #[tokio::test]
    async fn failed_identity_probe_invalidates_only_its_epoch() {
        let app = online();
        assert!(app.user_denied(7, Failure::Denied).await);
        assert_eq!(app.status.borrow().epoch, 7);
        assert!(!app.user_denied(7, Failure::AmbiguousDenial).await);
        assert!(!app.status.borrow().ready());
        assert_eq!(app.status.borrow().epoch, 8);
    }

    #[test]
    fn raw_two_key_query_and_credential_headers() {
        let ticket = "A".repeat(16);
        for raw in [
            format!("ticket={ticket}&audience=im"),
            format!("audience=im&ticket={ticket}"),
        ] {
            assert!(query(&raw).is_some());
            for extra in ["&ticket=b", "&audience=im", "&", "&token=a"] {
                assert!(query(&format!("{raw}{extra}")).is_none());
            }
            assert!(query(&raw.replace("ticket", "%74icket")).is_none());
        }
        for name in [
            "authorization",
            "x_access-token",
            "sec-websocket-protocol",
            "x-im-gateway-token",
        ] {
            let mut headers = HeaderMap::new();
            headers.insert(name, "blocked".parse().unwrap());
            assert!(forbidden(&headers));
        }
    }
}
