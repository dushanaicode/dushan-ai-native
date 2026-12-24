use std::{
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::Duration,
};

use redis::{
    AsyncConnectionConfig, Client, IntoConnectionInfo, ProtocolVersion, PushInfo, PushKind, Value,
    aio::MultiplexedConnection,
};
use tokio::{
    sync::mpsc,
    time::{Instant, interval, sleep, timeout},
};

use crate::{
    App,
    metrics::Metrics,
    protocol::{self, APP, CHANNEL},
};

pub fn client(password: &str) -> Result<Client, &'static str> {
    let info = ("redis", 6379)
        .into_connection_info()
        .map_err(|_| "redis")?;
    let settings = info
        .redis_settings()
        .clone()
        .set_username("im-gateway")
        .set_password(password)
        .set_protocol(ProtocolVersion::RESP3)
        .set_skip_set_lib_name();
    Client::open(info.set_redis_settings(settings)).map_err(|_| "redis")
}

struct Subscription {
    epoch: u64,
    connection: MultiplexedConnection,
    input: mpsc::Receiver<Vec<u8>>,
}

async fn verify(
    connection: &mut MultiplexedConnection,
    app: &App,
    epoch: u64,
) -> Result<(), &'static str> {
    let ping = async {
        let pong: String = redis::cmd("PING")
            .query_async(connection)
            .await
            .map_err(|_| "redis_ping")?;
        if pong != "PONG" {
            return Err("redis_ping");
        }
        Ok(())
    };
    tokio::try_join!(ping, app.check_ready())?;
    if !app.status.send_if_modified(|status| {
        if status.epoch != epoch || status.stopping {
            return false;
        }
        status.checked = Some(Instant::now());
        true
    }) {
        return Err("subscription_lost");
    }
    Ok(())
}

fn accept(msg: PushInfo, ack: &AtomicBool, tx: &mpsc::Sender<Vec<u8>>, metrics: &Metrics) -> bool {
    match (msg.kind, msg.data.as_slice()) {
        (PushKind::Subscribe, [Value::BulkString(name), Value::Int(1)])
            if name == CHANNEL.as_bytes() =>
        {
            ack.store(true, Ordering::Release);
            true
        }
        (PushKind::Message, [Value::BulkString(name), Value::BulkString(packet)])
            if name == CHANNEL.as_bytes() && ack.load(Ordering::Acquire) =>
        {
            // Discard oversized packets before allocating queue space.
            if packet.len() > 4096 {
                metrics.invalid.fetch_add(1, Ordering::Relaxed);
                return true;
            }
            match tx.try_reserve() {
                Ok(slot) => {
                    metrics
                        .ingress_peak
                        .fetch_max(tx.max_capacity() - tx.capacity(), Ordering::Relaxed);
                    slot.send(packet.clone());
                    true
                }
                Err(mpsc::error::TrySendError::Full(_)) => {
                    metrics.ingress_full.fetch_add(1, Ordering::Relaxed);
                    false
                }
                Err(mpsc::error::TrySendError::Closed(_)) => false,
            }
        }
        _ => false,
    }
}

async fn subscribe(app: &App, epoch: u64) -> Result<Subscription, &'static str> {
    let (tx, input) = mpsc::channel(1024);
    let status = app.status.clone();
    let confirmed = Arc::new(AtomicBool::new(false));
    let ack = confirmed.clone();
    let metrics = app.metrics.clone();
    let config = AsyncConnectionConfig::new()
        .set_connection_timeout(Some(Duration::from_secs(2)))
        .set_response_timeout(Some(Duration::from_secs(2)))
        .set_push_sender(move |msg: PushInfo| {
            if accept(msg, &ack, &tx, &metrics) {
                return Ok(());
            }
            // Disconnects and overflow must bypass the data queue, including during initial validation.
            crate::invalidate(&status, epoch);
            Err(redis::aio::SendError)
        });
    let mut connection = app
        .redis
        .get_multiplexed_async_connection_with_config(&config)
        .await
        .map_err(|_| "redis_connect")?;
    connection
        .subscribe(CHANNEL)
        .await
        .map_err(|_| "redis_subscribe")?;
    if !confirmed.load(Ordering::Acquire) {
        return Err("redis_confirmation");
    }
    verify(&mut connection, app, epoch).await?;
    Ok(Subscription {
        epoch,
        connection,
        input,
    })
}

async fn open(app: &App) -> Result<Subscription, &'static str> {
    let epoch = app.status.borrow().epoch;
    timeout(Duration::from_secs(10), subscribe(app, epoch))
        .await
        .map_err(|_| "subscribe_timeout")?
}

async fn serve(app: &App, sub: Subscription) -> Result<(), &'static str> {
    let Subscription {
        epoch,
        mut connection,
        mut input,
    } = sub;
    let mut state = app.status.subscribe();
    let probe = async {
        let mut ticks = interval(Duration::from_secs(5));
        ticks.tick().await;
        loop {
            ticks.tick().await;
            verify(&mut connection, app, epoch).await?;
        }
    };
    tokio::pin!(probe);
    loop {
        tokio::select! {
            biased;
            _ = state.wait_for(|s| s.epoch != epoch) => return Err("subscription_lost"),
            result = &mut probe => return result,
            item = input.recv() => {
                let packet = item.ok_or("redis_closed")?;
                match protocol::decode(&app.key, APP, &packet, protocol::now()?) {
                    Ok(event) => app.routes.lock().map_err(|_| "routes")?.dispatch(event),
                    Err(reason) => {
                        let counter = match reason {
                            "signature" => &app.metrics.signature,
                            _ => &app.metrics.invalid,
                        };
                        counter.fetch_add(1, Ordering::Relaxed);
                        tracing::warn!(reason, "discard");
                    }
                }
            }
        }
    }
}

pub async fn monitor(
    app: Arc<App>,
    started: tokio::sync::oneshot::Sender<()>,
) -> Result<(), &'static str> {
    let mut sub = open(&app).await?;
    started.send(()).map_err(|_| "startup")?;
    loop {
        let epoch = sub.epoch;
        tracing::info!(mode = "gateway", audiences = ?crate::protocol::AUDIENCES, "ready");
        if let Err(reason) = serve(&app, sub).await {
            crate::invalidate(&app.status, epoch);
            tracing::warn!(reason, "unready");
        }
        let mut delay = 1000;
        sub = loop {
            if app.status.borrow().stopping {
                return Ok(());
            }
            let jitter = protocol::now()? % 501;
            sleep(Duration::from_millis((delay + jitter).min(30000))).await;
            app.metrics.reconnects.fetch_add(1, Ordering::Relaxed);
            match open(&app).await {
                Ok(current) => break current,
                Err(reason) => tracing::warn!(reason, "resubscribe"),
            }
            delay = (delay * 2).min(30000);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_confirmation_and_bounded_ingress() {
        let (tx, input) = mpsc::channel(1024);
        let ack = AtomicBool::new(false);
        let metrics = Metrics::default();
        let push = |kind, channel: &str, value| {
            accept(
                PushInfo {
                    kind,
                    data: vec![Value::BulkString(channel.as_bytes().into()), value],
                },
                &ack,
                &tx,
                &metrics,
            )
        };
        let message = || push(PushKind::Message, CHANNEL, Value::BulkString(vec![1; 40]));
        assert!(!message());
        assert!(!push(PushKind::Subscribe, "other", Value::Int(1)));
        assert!(!push(PushKind::Subscribe, CHANNEL, Value::Int(2)));
        assert!(!ack.load(Ordering::Acquire));
        assert!(push(PushKind::Subscribe, CHANNEL, Value::Int(1)));
        assert!(push(
            PushKind::Message,
            CHANNEL,
            Value::BulkString(vec![0; 4097])
        ));
        assert!(input.is_empty());
        for _ in 0..1024 {
            assert!(message());
        }
        assert!(!message());
        assert_eq!(input.len(), 1024);
        assert_eq!(metrics.invalid.load(Ordering::Relaxed), 1);
        assert_eq!(metrics.ingress_peak.load(Ordering::Relaxed), 1024);
        assert_eq!(metrics.ingress_full.load(Ordering::Relaxed), 1);
    }
}
