//! 消费方端口的 desktop 配置适配；读写共享同一把锁。

use std::{
    path::PathBuf,
    sync::{Arc, MutexGuard},
};

use deskbase_desktop::config::{self, LoadedConfig};
use deskbase_framework::error::{AppError, INTERNAL_UNEXPECTED};
use deskbase_module_account::{AuthMode, AuthPolicy, AuthSettings};
use deskbase_module_inbox::{InboxDesktopFuture, InboxDesktopNotifier};
use deskbase_module_notify::{DesktopDelivery, DesktopGate, NotifyService};

use crate::state::SharedConfig;

pub(crate) fn read(config: &SharedConfig) -> Result<MutexGuard<'_, LoadedConfig>, AppError> {
    config
        .lock()
        .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))
}

pub(crate) struct SettingsPorts {
    pub config: SharedConfig,
    pub root: PathBuf,
}

impl AuthSettings for SettingsPorts {
    fn read(&self) -> Result<AuthPolicy, AppError> {
        let auth = read(&self.config)?.auth();
        Ok(AuthPolicy {
            mode: match auth.mode {
                config::AuthMode::None => AuthMode::None,
                config::AuthMode::Login => AuthMode::Login,
            },
            session_max_hours: auth.session_max_hours,
            captcha_after_failures: auth.captcha_after_failures,
            lock_after_failures: auth.lock_after_failures,
            lock_minutes: auth.lock_minutes,
        })
    }

    fn set_mode(&self, mode: AuthMode) -> Result<(), AppError> {
        self.config
            .lock()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?
            .update_auth_mode(
                &self.root,
                match mode {
                    AuthMode::None => config::AuthMode::None,
                    AuthMode::Login => config::AuthMode::Login,
                },
            )
    }
}

impl DesktopGate for SettingsPorts {
    fn with_enabled(
        &self,
        send: &mut dyn FnMut() -> Result<DesktopDelivery, AppError>,
    ) -> Result<DesktopDelivery, AppError> {
        let config = read(&self.config)?;
        if config.notify().desktop {
            send()
        } else {
            Ok(DesktopDelivery::Skipped)
        }
    }
}

/// 复用通知模块的统一桌面门控（总开关、免打扰时段与前台窗口策略），避免业务模块之间互相依赖。
pub(crate) struct InboxDesktopBridge {
    pub notify: Arc<NotifyService>,
}

impl InboxDesktopNotifier for InboxDesktopBridge {
    fn send_if_enabled<'a>(&'a self, title: &'a str, body: &'a str) -> InboxDesktopFuture<'a> {
        Box::pin(async move {
            let delivery = self.notify.send_desktop_message(title, body).await?;
            Ok(delivery == DesktopDelivery::Delivered)
        })
    }
}

#[cfg(test)]
mod tests;

#[cfg(test)]
mod bridge_tests {
    use super::*;
    use deskbase_framework::time::Timestamp;
    use deskbase_module_account::AccountService;
    use deskbase_module_notify::DesktopNotifier;
    use std::sync::Mutex;

    #[derive(Default)]
    struct RecordingDesktopNotifier {
        sent: Mutex<Vec<(String, String)>>,
    }

    impl DesktopNotifier for RecordingDesktopNotifier {
        fn send(&self, title: &str, body: &str) -> Result<(), AppError> {
            self.sent
                .lock()
                .unwrap()
                .push((title.to_owned(), body.to_owned()));
            Ok(())
        }

        fn window_focused(&self) -> bool {
            false
        }
    }

    #[tokio::test]
    async fn inbox_desktop_bridge_skips_when_notify_module_is_disabled() {
        let root = crate::boot::tests::root();
        let settings = Arc::new(SettingsPorts {
            root: root.path().into(),
            config: Arc::new(Mutex::new(config::load("", root.path(), [], &[]).unwrap())),
        });
        let account = Arc::new(AccountService::new(settings.clone(), Timestamp::now));
        let notifier = Arc::new(RecordingDesktopNotifier::default());
        let notify = Arc::new(NotifyService::new(
            account,
            settings,
            notifier.clone(),
            Timestamp::now,
        ));
        let bridge = InboxDesktopBridge { notify };

        assert!(
            !bridge
                .send_if_enabled("未读提醒", "通知模块停用时不发送")
                .await
                .unwrap()
        );
        assert!(notifier.sent.lock().unwrap().is_empty());
    }
}
