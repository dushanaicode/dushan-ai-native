mod internal;
mod metrics;
mod protocol;
mod routes;
mod socket;
mod subscription;

use std::{
    env, fs,
    process::ExitCode,
    sync::{Arc, Mutex},
    time::Duration,
};

use axum::{Router, extract::State, http::StatusCode, routing::get};
use gateway_core::Capacity;
use ring::hmac;
use tokio::{
    net::TcpListener,
    sync::{oneshot, watch},
    time::Instant,
};

use tracing_subscriber::{filter::Targets, prelude::*};

use internal::Api;
use routes::Routes;

#[derive(Clone, Copy)]
struct Status {
    epoch: u64,
    checked: Option<Instant>,
    stopping: bool,
}

impl Status {
    fn ready(&self) -> bool {
        !self.stopping
            && self
                .checked
                .is_some_and(|at| at.elapsed() < Duration::from_secs(10))
    }
}

fn invalidate(status: &watch::Sender<Status>, epoch: u64) {
    status.send_if_modified(|s| {
        if s.epoch != epoch {
            return false;
        }
        s.checked = None;
        s.epoch += 1;
        true
    });
}

struct App {
    api: Api,
    redis: redis::Client,
    status: watch::Sender<Status>,
    key: hmac::Key,
    origin: String,
    routes: Arc<Mutex<Routes>>,
    capacity: Capacity,
    metrics: Arc<metrics::Metrics>,
}

fn secret(name: &'static str) -> Result<String, &'static str> {
    let raw = fs::read_to_string(format!("/run/secrets/{name}")).map_err(|_| name)?;
    if raw.len() < 32 || !raw.bytes().all(|c| c.is_ascii_graphic()) {
        return Err(name);
    }
    Ok(raw)
}

impl App {
    async fn check_ready(&self) -> Result<(), &'static str> {
        let start = Instant::now();
        let result = self.api.ready().await;
        self.metrics.ready.record(start.elapsed(), result.is_err());
        result
    }

    fn load() -> Result<Self, &'static str> {
        if env::var("NATIVE_IM_WS_MODE").as_deref() != Ok("gateway") {
            return Err("NATIVE_IM_WS_MODE");
        }
        let origin = env::var("NATIVE_PUBLIC_ORIGIN").map_err(|_| "NATIVE_PUBLIC_ORIGIN")?;
        let url = reqwest::Url::parse(&origin).map_err(|_| "NATIVE_PUBLIC_ORIGIN")?;
        if url.scheme() != "https" || url.origin().ascii_serialization() != origin {
            return Err("NATIVE_PUBLIC_ORIGIN");
        }
        let token = secret("im-token")?;
        let signing = secret("im-signing")?;
        let password = secret("im-redis")?;
        if token == signing || password == token || password == signing {
            return Err("independent_credentials");
        }
        Ok(Self {
            api: Api::new(&token)?,
            redis: subscription::client(&password)?,
            status: watch::Sender::new(Status {
                epoch: 0,
                checked: None,
                stopping: false,
            }),
            key: hmac::Key::new(hmac::HMAC_SHA256, signing.as_bytes()),
            origin,
            routes: Arc::default(),
            capacity: Capacity::default(),
            metrics: Arc::default(),
        })
    }
}

async fn health() -> StatusCode {
    StatusCode::OK
}
async fn ready(State(app): State<Arc<App>>) -> StatusCode {
    if app.status.borrow().ready() {
        StatusCode::OK
    } else {
        StatusCode::SERVICE_UNAVAILABLE
    }
}

async fn probe() -> Result<(), &'static str> {
    let status = reqwest::Client::builder()
        .tls_certs_only([internal::ca()?])
        .no_proxy()
        .timeout(Duration::from_secs(2))
        .retry(reqwest::retry::never())
        .redirect(reqwest::redirect::Policy::none())
        .build()
        .map_err(|_| "probe")?
        .get("http://127.0.0.1:9090/ready")
        .send()
        .await
        .map_err(|_| "probe")?
        .status();
    if status != StatusCode::OK {
        return Err("unready");
    }
    Ok(())
}

async fn signal() -> Result<(), &'static str> {
    #[cfg(unix)]
    {
        use tokio::signal::unix::{SignalKind, signal};
        let mut term = signal(SignalKind::terminate()).map_err(|_| "signal")?;
        tokio::select! {
            _ = term.recv() => Ok(()),
            result = tokio::signal::ctrl_c() => result.map_err(|_| "signal"),
        }
    }
    #[cfg(not(unix))]
    tokio::signal::ctrl_c().await.map_err(|_| "signal")
}

async fn run() -> Result<(), &'static str> {
    rustls::crypto::ring::default_provider()
        .install_default()
        .map_err(|_| "rustls_provider")?;
    match env::args().skip(1).collect::<Vec<_>>().as_slice() {
        [] => {}
        [command] if command == "probe" => return probe().await,
        _ => return Err("command"),
    }
    let app = Arc::new(App::load()?);
    let (tx, rx) = oneshot::channel();
    let monitor = subscription::monitor(app.clone(), tx);
    tokio::pin!(monitor);
    tokio::select! {
        biased;
        result = &mut monitor => return result,
        result = rx => result.map_err(|_| "startup")?,
    }
    let ws = TcpListener::bind(("0.0.0.0", 8080))
        .await
        .map_err(|_| "ws_bind")?;
    let admin = TcpListener::bind(("0.0.0.0", 9090))
        .await
        .map_err(|_| "probe_bind")?;
    let public = Router::new()
        .route("/api/ws", get(socket::upgrade))
        .with_state(app.clone());
    let probes = Router::new()
        .route("/health", get(health))
        .route("/ready", get(ready))
        .route("/metrics", get(metrics::scrape))
        .with_state(app.clone());
    let result = tokio::select! {
        r = &mut monitor => r,
        r = axum::serve(ws, public) => r.map_err(|_| "ws_serve"),
        r = axum::serve(admin, probes) => r.map_err(|_| "probe_serve"),
        r = signal() => r,
    };
    app.capacity.stop();
    app.status.send_modify(|s| {
        s.stopping = true;
        s.epoch += 1;
        s.checked = None;
    });
    app.capacity.drain().await.map_err(|_| "shutdown_timeout")?;
    result
}

#[tokio::main]
async fn main() -> ExitCode {
    tracing_subscriber::registry()
        .with(Targets::new().with_target("dushan_gateway", tracing::Level::INFO))
        .with(tracing_subscriber::fmt::layer().json().with_target(false))
        .init();
    match run().await {
        Ok(()) => ExitCode::SUCCESS,
        Err(reason) => {
            tracing::error!(reason, "gateway_failed");
            ExitCode::FAILURE
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stale_check_and_old_subscription_cannot_restore_or_break_new_epoch() {
        let state = watch::Sender::new(Status {
            epoch: 1,
            checked: Some(Instant::now() - Duration::from_secs(10)),
            stopping: false,
        });
        assert!(!state.borrow().ready());
        invalidate(&state, 1);
        assert_eq!(state.borrow().epoch, 2);
        assert!(state.borrow().checked.is_none());
        state.send_modify(|s| s.checked = Some(Instant::now()));
        invalidate(&state, 1);
        assert!(state.borrow().ready());
        state.send_modify(|s| s.stopping = true);
        assert!(!state.borrow().ready());
    }
}
