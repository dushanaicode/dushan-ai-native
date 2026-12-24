use std::{
    fmt::Write,
    sync::{
        Arc,
        atomic::{AtomicU64, AtomicUsize, Ordering::Relaxed},
    },
    time::Duration,
};

use axum::{
    extract::State,
    http::{StatusCode, header},
};

use crate::App;

#[derive(Default)]
pub struct Timing {
    count: AtomicU64,
    micros: AtomicU64,
    failures: AtomicU64,
}

impl Timing {
    pub fn record(&self, elapsed: Duration, failed: bool) {
        self.micros.fetch_add(elapsed.as_micros() as u64, Relaxed);
        self.count.fetch_add(1, Relaxed);
        if failed {
            self.failures.fetch_add(1, Relaxed);
        }
    }
}

#[derive(Default)]
pub struct Metrics {
    pub consume: Timing,
    pub ready: Timing,
    pub session: Timing,
    pub delivery: Timing,
    pub reconnects: AtomicU64,
    pub ingress_peak: AtomicUsize,
    pub window_peak: AtomicUsize,
    pub signature: AtomicU64,
    pub invalid: AtomicU64,
    pub expired: AtomicU64,
    pub denied: AtomicU64,
    pub ingress_full: AtomicU64,
    pub window_full: AtomicU64,
    pub write_failed: AtomicU64,
    pub delivered: AtomicU64,
}

// Each scrape targets one process. Only fixed classifications enter the exposition.
impl Metrics {
    fn render(&self, pending: usize, active: usize, up: bool) -> Result<String, std::fmt::Error> {
        let mut text = format!(
            "# TYPE gateway_connections gauge\ngateway_connections {active}\n\
             # TYPE gateway_pending_handshakes gauge\ngateway_pending_handshakes {pending}\n\
             # TYPE gateway_subscription_up gauge\ngateway_subscription_up {}\n\
             # TYPE gateway_reconnects_total counter\ngateway_reconnects_total {}\n\
             # TYPE gateway_queue_peak gauge\n\
             gateway_queue_peak{{stage=\"ingress\"}} {}\n\
             gateway_queue_peak{{stage=\"window\"}} {}\n\
             # TYPE gateway_delivered_total counter\ngateway_delivered_total {}\n",
            u8::from(up),
            self.reconnects.load(Relaxed),
            self.ingress_peak.load(Relaxed),
            self.window_peak.load(Relaxed),
            self.delivered.load(Relaxed),
        );
        let stages = [
            ("consume", &self.consume),
            ("ready", &self.ready),
            ("session", &self.session),
            ("delivery", &self.delivery),
        ];
        text.push_str("# TYPE gateway_check_duration_seconds summary\n");
        for (stage, timing) in stages {
            writeln!(
                text,
                "gateway_check_duration_seconds_count{{stage=\"{stage}\"}} {}\n\
                 gateway_check_duration_seconds_sum{{stage=\"{stage}\"}} {}",
                timing.count.load(Relaxed),
                timing.micros.load(Relaxed) as f64 / 1_000_000.0,
            )?;
        }
        text.push_str("# TYPE gateway_check_failures_total counter\n");
        for (stage, timing) in stages {
            writeln!(
                text,
                "gateway_check_failures_total{{stage=\"{stage}\"}} {}",
                timing.failures.load(Relaxed)
            )?;
        }
        text.push_str("# TYPE gateway_dropped_total counter\n");
        for (reason, count) in [
            ("signature", &self.signature),
            ("invalid", &self.invalid),
            ("expired", &self.expired),
            ("denied", &self.denied),
            ("ingress_full", &self.ingress_full),
            ("window_full", &self.window_full),
            ("write_failed", &self.write_failed),
        ] {
            writeln!(
                text,
                "gateway_dropped_total{{reason=\"{reason}\"}} {}",
                count.load(Relaxed)
            )?;
        }
        Ok(text)
    }
}

pub async fn scrape(
    State(app): State<Arc<App>>,
) -> Result<impl axum::response::IntoResponse, StatusCode> {
    let (pending, active) = app.capacity.counts();
    let body = app
        .metrics
        .render(pending, active, app.status.borrow().ready())
        .map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    Ok((
        [(
            header::CONTENT_TYPE,
            "text/plain; version=0.0.4; charset=utf-8",
        )],
        body,
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scrape_is_cumulative_and_keeps_stages_separate() {
        let m = Metrics::default();
        m.consume.record(Duration::from_millis(125), false);
        m.consume.record(Duration::from_millis(250), true);
        m.signature.fetch_add(1, Relaxed);
        let text = m.render(2, 3, true).unwrap();
        for line in [
            "gateway_connections 3",
            "gateway_pending_handshakes 2",
            "gateway_subscription_up 1",
            "gateway_check_duration_seconds_count{stage=\"consume\"} 2",
            "gateway_check_duration_seconds_sum{stage=\"consume\"} 0.375",
            "gateway_check_failures_total{stage=\"consume\"} 1",
            "gateway_check_duration_seconds_count{stage=\"session\"} 0",
            "gateway_dropped_total{reason=\"signature\"} 1",
        ] {
            assert!(text.lines().any(|s| s == line));
        }
        let offline = m.render(0, 0, false).unwrap();
        assert!(offline.contains("gateway_subscription_up 0\n"));
        assert!(offline.contains("gateway_dropped_total{reason=\"signature\"} 1\n"));
    }
}
