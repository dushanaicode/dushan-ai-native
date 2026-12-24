//! Transport-independent connection budgets and single-writer backpressure.
use std::{sync::Arc, time::Duration};

use tokio::{
    sync::{OwnedSemaphorePermit, Semaphore, TryAcquireError, mpsc, watch},
    time::{error::Elapsed, sleep, timeout},
};

const CONNECTIONS: usize = 1_000;
const HANDSHAKES: usize = 100;
const QUEUE: usize = 64;
pub const WRITE_LIMIT: Duration = Duration::from_secs(5);
const SHUTDOWN_LIMIT: Duration = Duration::from_secs(10);

/// A connection keeps its slot until the last write and route cleanup finish.
pub struct Connection {
    pub id: String,
    _permit: OwnedSemaphorePermit,
}

pub struct Capacity {
    connecting: Arc<Semaphore>,
    active: Arc<Semaphore>,
}

impl Default for Capacity {
    fn default() -> Self {
        Self {
            connecting: Arc::new(Semaphore::new(HANDSHAKES)),
            active: Arc::new(Semaphore::new(CONNECTIONS)),
        }
    }
}

impl Capacity {
    pub fn handshake(&self) -> Result<OwnedSemaphorePermit, TryAcquireError> {
        self.connecting.clone().try_acquire_owned()
    }

    pub fn reserve(&self, id: &str) -> Result<Connection, TryAcquireError> {
        Ok(Connection {
            id: id.to_owned(),
            _permit: self.active.clone().try_acquire_owned()?,
        })
    }

    pub fn counts(&self) -> (usize, usize) {
        (
            HANDSHAKES - self.connecting.available_permits(),
            CONNECTIONS - self.active.available_permits(),
        )
    }

    pub async fn drain(&self) -> Result<(), Elapsed> {
        timeout(SHUTDOWN_LIMIT, async {
            while self.counts() != (0, 0) {
                sleep(Duration::from_millis(20)).await;
            }
        })
        .await
    }

    pub fn stop(&self) {
        self.connecting.close();
        self.active.close();
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Stop {
    Revoked,
    Overloaded,
}

/// Closure travels outside the bounded data queue. A later signal cannot cancel revocation.
pub struct Sender<T> {
    data: mpsc::Sender<T>,
    stop: watch::Sender<Option<Stop>>,
}

pub struct Inbox<T> {
    pub data: mpsc::Receiver<T>,
    pub stop: watch::Receiver<Option<Stop>>,
}

pub fn channel<T>() -> (Sender<T>, Inbox<T>) {
    let (tx, data) = mpsc::channel(QUEUE);
    let (signal, stop) = watch::channel(None);
    (
        Sender {
            data: tx,
            stop: signal,
        },
        Inbox { data, stop },
    )
}

impl<T> Sender<T> {
    pub fn offer(&self, hint: T) {
        if self.stop.borrow().is_none() && self.data.try_send(hint).is_err() {
            self.close(Stop::Overloaded);
        }
    }

    pub fn close(&self, reason: Stop) {
        self.stop.send_if_modified(|current| {
            if current.is_some() {
                return false;
            }
            *current = Some(reason);
            true
        });
    }
}

/// The send future owns the transport until it has flushed. Cancellation, timeout or
/// error drops it, so a later close cannot flush bytes left in a library buffer.
pub async fn write<T, E>(
    slot: &mut Option<T>,
    send: impl AsyncFnOnce(&mut T) -> Result<(), E>,
) -> Result<(), Stop> {
    let mut transport = slot.take().ok_or(Stop::Overloaded)?;
    match timeout(WRITE_LIMIT, send(&mut transport)).await {
        Ok(Ok(())) => {
            *slot = Some(transport);
            Ok(())
        }
        Ok(Err(_)) | Err(_) => Err(Stop::Overloaded),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn quotas_release_and_stop() {
        let pool = Capacity::default();
        let pending: Vec<_> = (0..100).map(|_| pool.handshake().unwrap()).collect();
        let slots: Vec<_> = (0..1_000)
            .map(|i| pool.reserve(&i.to_string()).unwrap())
            .collect();
        assert!(pool.handshake().is_err() && pool.reserve("extra").is_err());
        assert_eq!(pool.counts(), (100, 1_000));
        pool.stop();
        assert_eq!(pool.counts(), (100, 1_000));
        drop((pending, slots));
        pool.drain().await.unwrap();
        assert_eq!(pool.counts(), (0, 0));
        assert!(pool.handshake().is_err() && pool.reserve("extra").is_err());
    }

    #[test]
    fn only_slow_reader_closes_even_when_full() {
        let (slow, inbox) = channel();
        let (other, mut next) = channel();
        for i in 0..65 {
            slow.offer(i);
            other.offer(i);
            assert_eq!(next.data.try_recv(), Ok(i));
        }
        assert_eq!(inbox.data.len(), 64);
        assert_eq!(*inbox.stop.borrow(), Some(Stop::Overloaded));
        assert!(next.stop.borrow().is_none());
        other.close(Stop::Revoked);
        other.offer(66);
        assert!(next.data.is_empty());
    }

    // Model a sink that accepts the text locally but cannot yet write its first byte.
    // A subsequent close on a retained sink would flush all pending bytes.
    async fn interrupted_write(revoke: bool) {
        let (tx, mut inbox) = channel::<()>();
        let (accepted, buffered) = tokio::sync::oneshot::channel();
        let (resume, writable) = tokio::sync::oneshot::channel();
        let mut socket = Some(Vec::new());
        let mut wire = Vec::new();
        let send = async |pending: &mut Vec<u8>| {
            pending.extend_from_slice(b"old text");
            accepted.send(()).unwrap();
            writable.await.unwrap();
            wire.append(pending);
            Ok::<_, ()>(())
        };
        let interrupt = async {
            buffered.await.unwrap();
            if revoke {
                tx.close(Stop::Revoked);
            }
        };
        let sending = async {
            tokio::select! {
                biased;
                reason = inbox.stop.wait_for(Option::is_some) => {
                    assert_eq!(*reason.unwrap(), Some(Stop::Revoked));
                    assert!(revoke);
                }
                result = write(&mut socket, send) => {
                    assert_eq!(result, Err(Stop::Overloaded));
                    assert!(!revoke);
                }
            }
        };
        tokio::join!(interrupt, sending);
        assert!(resume.send(()).is_err());
        if let Some(pending) = &mut socket {
            wire.append(pending);
        }
        assert!(wire.is_empty());
        assert!(socket.is_none());
    }

    #[tokio::test]
    async fn revocation_discards_buffered_text() {
        interrupted_write(true).await;
    }

    #[tokio::test]
    async fn timeout_discards_buffered_text() {
        interrupted_write(false).await;
    }

    #[tokio::test]
    async fn completed_write_preserves_transport_for_close() {
        let mut socket = Some(Vec::<u8>::new());
        write(&mut socket, async |wire| {
            wire.push(1);
            Ok::<_, ()>(())
        })
        .await
        .unwrap();
        assert_eq!(socket, Some(vec![1]));
    }
}
