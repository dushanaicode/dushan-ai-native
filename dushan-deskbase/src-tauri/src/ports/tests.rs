use super::*;
use deskbase_desktop::config::{AppSettingsUpdate, SETTINGS_OVERRIDDEN};
use std::sync::{Arc, Mutex};

fn settings(root: &std::path::Path, overrides: &[String]) -> SettingsPorts {
    SettingsPorts {
        root: root.into(),
        config: Arc::new(Mutex::new(config::load("", root, [], overrides).unwrap())),
    }
}

#[test]
fn auth_mode_commits_to_file_and_memory_and_respects_sources() {
    let root = crate::boot::tests::root();
    let settings = settings(root.path(), &[]);
    settings.set_mode(AuthMode::Login).unwrap();
    assert_eq!(AuthSettings::read(&settings).unwrap().mode, AuthMode::Login);
    assert_eq!(
        config::load("", root.path(), [], &[]).unwrap().auth_mode(),
        config::AuthMode::Login
    );
    settings.set_mode(AuthMode::None).unwrap();
    assert_eq!(
        config::load("", root.path(), [], &[]).unwrap().auth_mode(),
        config::AuthMode::None
    );
    let locked = super::tests::settings(root.path(), &["auth.mode=none".into()]);
    assert_eq!(
        locked.set_mode(AuthMode::Login).unwrap_err().code(),
        SETTINGS_OVERRIDDEN
    );
    assert_eq!(AuthSettings::read(&locked).unwrap().mode, AuthMode::None);
}

#[test]
fn auth_write_failure_does_not_commit_memory() {
    let root = crate::boot::tests::root();
    let settings = settings(root.path(), &[]);
    std::fs::create_dir(root.path().join("config.toml")).unwrap();
    assert!(settings.set_mode(AuthMode::Login).is_err());
    assert_eq!(AuthSettings::read(&settings).unwrap().mode, AuthMode::None);
}

#[test]
fn notification_gate_holds_read_lock_through_send_and_reads_live_switch() {
    let root = crate::boot::tests::root();
    let settings = settings(root.path(), &[]);
    let mut sends = 0;
    assert_eq!(
        settings
            .with_enabled(&mut || {
                assert!(settings.config.try_lock().is_err());
                sends += 1;
                Ok(DesktopDelivery::Delivered)
            })
            .unwrap(),
        DesktopDelivery::Delivered
    );
    assert_eq!(sends, 1);
    settings
        .config
        .lock()
        .unwrap()
        .update_settings(
            root.path(),
            &AppSettingsUpdate {
                desktop_notifications: Some(false),
                ..Default::default()
            },
        )
        .unwrap();
    assert_eq!(
        settings
            .with_enabled(&mut || panic!("disabled gate must not send"))
            .unwrap(),
        DesktopDelivery::Skipped
    );
}

#[test]
fn poisoned_configuration_is_an_error_for_both_ports() {
    let root = crate::boot::tests::root();
    let settings = settings(root.path(), &[]);
    let config = settings.config.clone();
    assert!(
        std::thread::spawn(move || {
            let _lock = config.lock().unwrap();
            panic!("poison test");
        })
        .join()
        .is_err()
    );
    assert_eq!(
        AuthSettings::read(&settings).unwrap_err().code(),
        INTERNAL_UNEXPECTED
    );
    assert_eq!(
        settings.set_mode(AuthMode::Login).unwrap_err().code(),
        INTERNAL_UNEXPECTED
    );
    assert_eq!(
        settings
            .with_enabled(&mut || panic!("poisoned gate must not send"))
            .unwrap_err()
            .code(),
        INTERNAL_UNEXPECTED
    );
}

#[tokio::test]
async fn inbox_desktop_bridge_respects_quiet_hours_foreground_policy_and_master_switch() {
    use deskbase_framework::{
        actor::ExecutionContext,
        cache::{Cache, CacheConfig, CacheConnection},
        db::test_support,
        file::test_support::file_store,
        i18n::TestTranslator,
        ipc::ActorResolver,
        module::{Capability, Module, ModuleContext, ModuleRegistry},
        param::ParamStore,
        secret::{MemoryCredentials, SecretStore},
        time::Timestamp,
    };
    use deskbase_module_account::AccountService;
    use deskbase_module_notify::DesktopNotifier;
    use std::sync::atomic::{AtomicBool, Ordering};

    #[derive(Default)]
    struct RecordingDesktopNotifier {
        focused: AtomicBool,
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
            self.focused.load(Ordering::SeqCst)
        }
    }

    async fn set_param(params: &ParamStore, context: &ExecutionContext, key: &str, value: &str) {
        let version = params
            .entries()
            .await
            .unwrap()
            .into_iter()
            .find(|entry| entry.key == key)
            .unwrap()
            .row_version;
        params.set(context, key, value, version).await.unwrap();
    }

    test_support::run(async |test| {
        let settings = Arc::new(settings(test.root.path(), &[]));
        let account = Arc::new(AccountService::new(settings.clone(), Timestamp::now));
        let notifier = Arc::new(RecordingDesktopNotifier::default());
        let notify = Arc::new(NotifyService::new(
            account.clone(),
            settings.clone(),
            notifier.clone(),
            Timestamp::now,
        ));
        let modules: Vec<Arc<dyn Module>> = vec![account.clone(), notify.clone()];
        let mut registry = ModuleRegistry::new(modules, &Default::default()).unwrap();
        let extensions = registry.freeze(vec![]).unwrap();
        registry.check_capabilities(&[Capability::Job]).unwrap();
        test.upgrade(&registry.migrations(), 1).await.unwrap();
        let secrets =
            SecretStore::with_backend(test.root.path(), MemoryCredentials::default()).unwrap();
        let cache = Cache::connect(
            &CacheConfig {
                connection: CacheConnection::Local,
                key_prefix: "deskbase-test-ports".into(),
                local_capacity: std::num::NonZeroU64::new(1_000).unwrap(),
            },
            &secrets,
        )
        .await
        .unwrap();
        let declarations = registry
            .declarations()
            .map(|d| (d.id, d.permissions, d.params))
            .collect::<Vec<_>>();
        let params =
            ParamStore::new(test.db.clone(), cache.clone(), secrets, &declarations).unwrap();
        let translator: Arc<dyn deskbase_framework::i18n::Translator> = Arc::new(TestTranslator);
        let files = file_store(test, 20, &[]).unwrap();
        registry
            .start(ModuleContext {
                extensions: &extensions,
                db: &test.db,
                cache: &cache,
                permissions: &registry.permissions(),
                dictionaries: &registry.dictionaries(),
                files: &files,
                params: &params,
                translator: &translator,
            })
            .await
            .unwrap();
        let context = ExecutionContext::new(
            account.resolve_active().await.unwrap().actor,
            "ports-inbox-bridge",
        );
        let bridge = InboxDesktopBridge {
            notify: notify.clone(),
        };

        // 1. 免打扰时段内不发（start == end 覆盖全天 24 小时，不受运行时刻影响）。
        set_param(&params, &context, "notify.quiet_enabled", "true").await;
        set_param(&params, &context, "notify.quiet_start_hour", "0").await;
        set_param(&params, &context, "notify.quiet_end_hour", "0").await;
        notifier.focused.store(false, Ordering::SeqCst);
        assert!(
            !bridge
                .send_if_enabled("新站内信", "免打扰时不发")
                .await
                .unwrap()
        );
        assert!(notifier.sent.lock().unwrap().is_empty());

        // 2. 非免打扰、窗口在前台且设置为“前台不弹”时不发。
        set_param(&params, &context, "notify.quiet_enabled", "false").await;
        set_param(&params, &context, "notify.desktop_when_focused", "false").await;
        notifier.focused.store(true, Ordering::SeqCst);
        assert!(
            !bridge
                .send_if_enabled("新站内信", "前台静默时不发")
                .await
                .unwrap()
        );
        assert!(notifier.sent.lock().unwrap().is_empty());

        // 3. 非免打扰且窗口不在前台时照常发。
        notifier.focused.store(false, Ordering::SeqCst);
        assert!(
            bridge
                .send_if_enabled("新站内信", "后台正常发送")
                .await
                .unwrap()
        );

        // 4. 非免打扰、窗口在前台且允许前台弹窗时照常发。
        set_param(&params, &context, "notify.desktop_when_focused", "true").await;
        notifier.focused.store(true, Ordering::SeqCst);
        assert!(
            bridge
                .send_if_enabled("新站内信", "前台允许时发送")
                .await
                .unwrap()
        );

        // 5. 关闭桌面通知总开关时不发。
        settings
            .config
            .lock()
            .unwrap()
            .update_settings(
                test.root.path(),
                &AppSettingsUpdate {
                    desktop_notifications: Some(false),
                    ..Default::default()
                },
            )
            .unwrap();
        assert!(
            !bridge
                .send_if_enabled("新站内信", "总开关关闭时不发")
                .await
                .unwrap()
        );

        assert_eq!(
            notifier.sent.lock().unwrap().as_slice(),
            &[
                ("新站内信".to_owned(), "后台正常发送".to_owned()),
                ("新站内信".to_owned(), "前台允许时发送".to_owned()),
            ]
        );
        registry.stop().await.unwrap();
    })
    .await;
}
