use std::{
    collections::HashMap,
    sync::{Arc, Mutex},
};

use gateway_core::{self as core, Connection, Inbox, Sender, Stop};

use crate::protocol::{Event, Hint, Target};

type Windows = HashMap<String, (String, Arc<Sender<Hint>>)>;
type Account = (String, String);
type Clients = HashMap<String, Arc<Sender<Hint>>>;

// One application per process. Limit all audiences of an account together.
#[derive(Default)]
pub struct Routes {
    by_account: HashMap<Account, Windows>,
    by_family: HashMap<String, Clients>,
}

pub struct Registration {
    routes: Arc<Mutex<Routes>>,
    account: Account,
    family: String,
    connection: Connection,
}

impl Registration {
    pub fn new(
        routes: &Arc<Mutex<Routes>>,
        target: Target,
        family: &str,
        connection: Connection,
    ) -> Result<(Self, Inbox<Hint>), &'static str> {
        let id = &connection.id;
        let account = (target.domain, target.account_id);
        let mut guard = routes.lock().map_err(|_| "routes")?;
        let clients = guard.by_account.entry(account.clone()).or_default();
        if clients.len() >= 5 || clients.contains_key(id) {
            return Err("account_limit");
        }
        let (tx, rx) = core::channel();
        let tx = Arc::new(tx);
        clients.insert(id.to_owned(), (target.audience, tx.clone()));
        guard
            .by_family
            .entry(family.to_owned())
            .or_default()
            .insert(id.to_owned(), tx);
        Ok((
            Self {
                routes: routes.clone(),
                account,
                family: family.to_owned(),
                connection,
            },
            rx,
        ))
    }
}

impl Drop for Registration {
    fn drop(&mut self) {
        let Ok(mut routes) = self.routes.lock() else {
            tracing::error!(reason = "routes_poisoned");
            return;
        };
        if let Some(clients) = routes.by_account.get_mut(&self.account) {
            clients.remove(&self.connection.id);
            if clients.is_empty() {
                routes.by_account.remove(&self.account);
            }
        }
        if let Some(clients) = routes.by_family.get_mut(&self.family) {
            clients.remove(&self.connection.id);
            if clients.is_empty() {
                routes.by_family.remove(&self.family);
            }
        }
    }
}

impl Routes {
    pub fn dispatch(&self, event: Event) {
        match event {
            Event::Notify(t, hint) => {
                if let Some(clients) = self.by_account.get(&(t.domain, t.account_id)) {
                    for (audience, tx) in clients.values() {
                        if audience == &t.audience {
                            tx.offer(hint.clone());
                        }
                    }
                }
            }
            Event::Revoke(family) => {
                if let Some(clients) = self.by_family.get(&family) {
                    for tx in clients.values() {
                        tx.close(Stop::Revoked);
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use gateway_core::Capacity;

    #[test]
    fn account_limit_and_exact_revocation() {
        let routes = Arc::new(Mutex::new(Routes::default()));
        let cap = Capacity::default();
        let target = Target {
            domain: "admin".into(),
            account_id: "1".into(),
            audience: "im".into(),
        };
        let service = Target {
            audience: "im-service".into(),
            ..target.clone()
        };
        let add = |id: &str, family: &str, t| {
            Registration::new(&routes, t, family, cap.reserve(id).unwrap())
        };
        let (a, rx) = add("a", "old", target.clone()).unwrap();
        let (_b, other) = add("b", "new", service.clone()).unwrap();
        let rest: Vec<_> = ["c", "d", "e"]
            .map(|id| add(id, "old", target.clone()).unwrap())
            .into();
        assert!(add("f", "new", service.clone()).is_err());
        let send = || {
            routes.lock().unwrap().dispatch(Event::Notify(
                target.clone(),
                Hint {
                    issued: 1,
                    watermark: None,
                },
            ))
        };
        send();
        assert_eq!(rx.data.len(), 1);
        assert!(other.data.is_empty());
        routes.lock().unwrap().dispatch(Event::Revoke("old".into()));
        send();
        assert_eq!(*rx.stop.borrow(), Some(Stop::Revoked));
        assert_eq!(rx.data.len(), 1);
        assert!(other.stop.borrow().is_none());
        drop(a);
        assert!(add("f", "new", service).is_ok());
        assert_eq!(rest.len(), 3);
    }
}
