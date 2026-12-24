//! desktop 更新状态机的 Tauri driver；发行、代理和安装系统调用仅在宿主适配。

#[cfg(desktop)]
use deskbase_desktop::native::updater::{
    CHECK_FAILED, DOWNLOAD_FAILED, DOWNLOAD_TOO_LARGE, DownloadProgress, INSTALL_FAILED,
    INVALID_RELEASE, ReleaseInfo, SIGNATURE_INVALID, UpdateDriver, UpdateFuture,
};
use deskbase_desktop::native::updater::{UpdateState, Updater};
#[cfg(desktop)]
use deskbase_framework::error::{ErrorCode, INTERNAL_UNEXPECTED};
use deskbase_framework::{error::AppError, network::ProxySnapshot, stream::StreamOwner};
#[cfg(desktop)]
use std::sync::{Mutex, MutexGuard};
use std::{path::PathBuf, sync::Arc, time::Duration};

#[cfg(desktop)]
mod release;
#[cfg(desktop)]
use release::ReleaseConfig;

pub(crate) fn create<R: tauri::Runtime>(
    app: tauri::AppHandle<R>,
    scratch: PathBuf,
) -> Result<Updater, AppError> {
    #[cfg(desktop)]
    {
        create_from(app, scratch, include_str!("../../release.json"))
    }
    #[cfg(not(desktop))]
    {
        let _ = app;
        Ok(Updater::new(None, scratch))
    }
}

/// `release` 是 release.json 的文本；生产只由 `create` 传入编译时内容。
#[cfg(desktop)]
pub(crate) fn create_from<R: tauri::Runtime>(
    app: tauri::AppHandle<R>,
    scratch: PathBuf,
    release: &str,
) -> Result<Updater, AppError> {
    create_from_with_host(
        app,
        scratch,
        release,
        tauri_plugin_updater::target().as_deref(),
        tauri::utils::platform::bundle_type(),
        tauri::is_dev(),
    )
}

#[cfg(desktop)]
fn create_from_with_host<R: tauri::Runtime>(
    app: tauri::AppHandle<R>,
    scratch: PathBuf,
    release: &str,
    host_target: Option<&str>,
    bundle_type: Option<tauri::utils::config::BundleType>,
    is_dev: bool,
) -> Result<Updater, AppError> {
    let release: Option<ReleaseConfig> =
        serde_json::from_str(release).map_err(|_| AppError::new(INVALID_RELEASE))?;
    let Some(release) = release else {
        if app.config().plugins.0.contains_key("updater") {
            return Err(AppError::new(INVALID_RELEASE));
        }
        return Ok(Updater::new(None, scratch));
    };
    // 与 check-release 一致：发行产品绑定 tauri.conf.json 的 identifier。
    release.validate(&app.config().identifier)?;
    let expected = serde_json::json!({
        "endpoints": release.endpoints,
        "pubkey": release.pubkey,
        "requireSignedVersion": true,
        "allowDowngrades": false,
    });
    if app.config().plugins.0.get("updater") != Some(&expected) {
        return Err(AppError::new(INVALID_RELEASE));
    }
    validate_host_target(&release.target, host_target, bundle_type.as_ref(), is_dev)?;
    app.plugin(tauri_plugin_updater::Builder::new().build())
        .map_err(|_| AppError::new(INVALID_RELEASE))?;
    Ok(Updater::new(
        Some(Arc::new(SystemUpdater {
            app,
            release,
            update: Mutex::new(None),
        })),
        scratch,
    ))
}

#[cfg(desktop)]
fn validate_host_target(
    release_target: &str,
    host_target: Option<&str>,
    bundle_type: Option<&tauri::utils::config::BundleType>,
    is_dev: bool,
) -> Result<(), AppError> {
    use tauri::utils::config::BundleType;
    let base = host_target.ok_or_else(|| AppError::new(INVALID_RELEASE))?;
    if base.starts_with("windows-") {
        let valid = match bundle_type {
            Some(BundleType::Nsis) => release_target == format!("{base}-nsis"),
            Some(BundleType::Msi) => release_target == format!("{base}-msi"),
            Some(_) => false,
            None => {
                is_dev
                    && (release_target == format!("{base}-nsis")
                        || release_target == format!("{base}-msi"))
            }
        };
        if !valid {
            return Err(AppError::new(INVALID_RELEASE));
        }
        return Ok(());
    }
    if base.starts_with("darwin-") {
        let valid =
            matches!(bundle_type, Some(BundleType::App)) && release_target == format!("{base}-app");
        if !valid {
            return Err(AppError::new(INVALID_RELEASE));
        }
        return Ok(());
    }
    if base.starts_with("linux-") {
        let valid = match bundle_type {
            Some(BundleType::AppImage) => release_target == format!("{base}-appimage"),
            Some(_) => false,
            None => is_dev && release_target == format!("{base}-appimage"),
        };
        if !valid {
            return Err(AppError::new(INVALID_RELEASE));
        }
        return Ok(());
    }
    Err(AppError::new(INVALID_RELEASE))
}

#[cfg(desktop)]
fn validate_windows_payload(release_target: &str, bytes: &[u8]) -> Result<(), AppError> {
    const MSI_MAGIC: &[u8; 8] = &[0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1];
    let Some(rest) = release_target.strip_prefix("windows-") else {
        return Ok(());
    };
    let Some((_, package)) = rest.rsplit_once('-') else {
        return Err(AppError::new(INVALID_RELEASE));
    };
    let valid = match package {
        "nsis" => bytes.starts_with(b"MZ"),
        "msi" => bytes.starts_with(MSI_MAGIC),
        _ => false,
    };
    if !valid {
        return Err(AppError::new(INVALID_RELEASE));
    }
    Ok(())
}

#[cfg(desktop)]
struct SystemUpdater<R: tauri::Runtime> {
    app: tauri::AppHandle<R>,
    release: ReleaseConfig,
    update: Mutex<Option<tauri_plugin_updater::Update>>,
}

#[cfg(desktop)]
impl<R: tauri::Runtime> SystemUpdater<R> {
    fn candidate(&self) -> Result<MutexGuard<'_, Option<tauri_plugin_updater::Update>>, AppError> {
        self.update
            .lock()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))
    }
}

/// 跳转上限；GitHub 的 latest 地址经两次跳转到资源主机。
#[cfg(desktop)]
const MAX_REDIRECTS: usize = 5;

/// 只跟随到发行配置 `downloadHosts` 里的主机，协议不得变化（生产只有 HTTPS），并限制次数。
#[cfg(desktop)]
pub(crate) fn redirect_allowed(
    hosts: &[String],
    previous: &tauri::Url,
    next: &tauri::Url,
    hops: usize,
) -> bool {
    hops < MAX_REDIRECTS
        && next.scheme() == previous.scheme()
        && next
            .host_str()
            .is_some_and(|host| hosts.iter().any(|allowed| allowed == host))
}

#[cfg(desktop)]
pub(crate) fn client_policy(
    snapshot: Arc<ProxySnapshot>,
    redirect_hosts: Arc<[String]>,
) -> tauri_plugin_updater::OnBeforeRequest {
    use secrecy::ExposeSecret;
    use tauri_plugin_updater::{Policy, Proxy};
    let proxy = match snapshot.as_ref() {
        ProxySnapshot::Direct => None,
        ProxySnapshot::Manual {
            endpoint,
            credentials,
        } => {
            let endpoint = endpoint.clone();
            let mut proxy = Proxy::custom(move |target| {
                if deskbase_framework::network::is_exact_loopback(target.as_str()) {
                    None
                } else {
                    Some(endpoint.clone())
                }
            });
            if let Some(credentials) = credentials {
                proxy = proxy.basic_auth(
                    credentials.username.expose_secret(),
                    credentials.password.expose_secret(),
                );
            }
            Some(proxy)
        }
    };
    Arc::new(move |client| {
        let hosts = redirect_hosts.clone();
        let client = client.no_proxy().redirect(Policy::custom(move |attempt| {
            let follow = attempt.previous().last().is_some_and(|previous| {
                redirect_allowed(&hosts, previous, attempt.url(), attempt.previous().len())
            });
            if follow {
                attempt.follow()
            } else {
                attempt.stop()
            }
        }));
        match &proxy {
            Some(proxy) => client.proxy(proxy.clone()),
            None => client,
        }
    })
}

#[cfg(desktop)]
fn plugin_error(error: tauri_plugin_updater::Error, network: ErrorCode) -> AppError {
    use tauri_plugin_updater::Error;
    AppError::new(match error {
        Error::DownloadTooLarge => DOWNLOAD_TOO_LARGE,
        Error::Minisign(_)
        | Error::Base64(_)
        | Error::SignatureUtf8(_)
        | Error::SignedVersionMismatch { .. }
        | Error::MissingSignedVersion => SIGNATURE_INVALID,
        Error::Reqwest(_) | Error::Network(_) | Error::ReleaseNotFound => network,
        _ => INVALID_RELEASE,
    })
}

#[cfg(desktop)]
impl<R: tauri::Runtime> UpdateDriver for SystemUpdater<R> {
    fn check(
        &self,
        proxy: Arc<ProxySnapshot>,
        scratch: PathBuf,
    ) -> UpdateFuture<'_, Option<ReleaseInfo>> {
        use tauri_plugin_updater::UpdaterExt;
        Box::pin(async move {
            *self.candidate()? = None;
            let policy = client_policy(proxy, self.release.download_hosts.clone().into());
            let updater = self
                .app
                .updater_builder()
                .target(&self.release.target)
                .scratch_root(scratch)
                .map_err(|error| plugin_error(error, CHECK_FAILED))?
                // InstallPlan 已等待完整 shutdown 和 cleanup；覆盖插件默认 cleanup，避免重复。
                .on_before_exit(|| {})
                .timeout(Duration::from_secs(30))
                .configure_client(move |client| policy(client))
                .build()
                .map_err(|error| plugin_error(error, CHECK_FAILED))?;
            let update = updater
                .check()
                .await
                .map_err(|error| plugin_error(error, CHECK_FAILED))?;
            let Some(mut update) = update else {
                return Ok(None);
            };
            self.release.download_url(&update.download_url)?;
            update.timeout = Some(Duration::from_secs(300));
            let info = ReleaseInfo {
                version: update.version.clone(),
                published_at: update
                    .raw_json
                    .get("pub_date")
                    .and_then(|date| date.as_str())
                    .map(str::to_owned),
                notes: update.body.clone().unwrap_or_default(),
            };
            *self.candidate()? = Some(update);
            Ok(Some(info))
        })
    }

    fn download(&self, progress: DownloadProgress) -> UpdateFuture<'_, Vec<u8>> {
        Box::pin(async move {
            let update = self
                .candidate()?
                .as_ref()
                .ok_or_else(|| AppError::new(INVALID_RELEASE))?
                .clone();
            let bytes = update
                .download(move |length, total| progress(length, total), || {})
                .await
                .map_err(|error| plugin_error(error, DOWNLOAD_FAILED))?;
            validate_windows_payload(&self.release.target, &bytes)?;
            Ok(bytes)
        })
    }

    fn install(&self, bytes: Vec<u8>) -> Result<(), AppError> {
        validate_windows_payload(&self.release.target, &bytes)?;
        let update = self
            .candidate()?
            .take()
            .ok_or_else(|| AppError::new(INVALID_RELEASE))?;
        update
            .install(bytes)
            .map_err(|_| AppError::new(INSTALL_FAILED))?;
        #[cfg(any(target_os = "macos", target_os = "linux"))]
        self.app.request_restart();
        Ok(())
    }
}

pub(crate) async fn check(
    state: &crate::state::AppState,
    owner: StreamOwner,
    trace: &str,
) -> Result<UpdateState, AppError> {
    deskbase_desktop::native::window_controls::require_main(&owner.scope)?;
    state.require_owner(owner.actor)?;
    state
        .native
        .updater
        .check(
            owner,
            || {
                let config = crate::ports::read(&state.config)?;
                ProxySnapshot::read(config.proxy(), state.network_secrets.as_ref(), false)
                    .map(Arc::new)
            },
            trace,
        )
        .await
}

pub(crate) fn check_on_start<R: tauri::Runtime>(app: tauri::AppHandle<R>) -> Result<(), AppError> {
    use tauri::Manager;
    let state = app.state::<crate::state::AppState>();
    if !state.native.updater.configured()
        || !crate::ports::read(&state.config)?
            .native_settings()
            .check_on_start
            .value
    {
        return Ok(());
    }
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(Duration::from_secs(30)).await;
        let state = app.state::<crate::state::AppState>();
        let _ = deskbase_framework::ipc::execute(
            state.inner(),
            "app_update_check",
            |state| async move {
                check(
                    &state,
                    StreamOwner {
                        actor: state.execution.actor,
                        scope: "main".into(),
                    },
                    &state.execution.trace_id,
                )
                .await
            },
        )
        .await;
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    #[cfg(desktop)]
    use super::*;
    #[cfg(desktop)]
    use serde_json::json;

    #[cfg(desktop)]
    const FIXTURE_PUBKEY: &str =
        include_str!("../../../vendor/tauri-plugin-updater/tests/fixtures/public-key.txt");

    #[cfg(desktop)]
    fn configured_app(
        identifier: &str,
        endpoints: &[&str],
        pubkey: &str,
    ) -> tauri::App<tauri::test::MockRuntime> {
        let mut context = tauri::test::mock_context(tauri::test::noop_assets());
        context.config_mut().identifier = identifier.into();
        context.config_mut().app.app_directories_override =
            Some(tauri::utils::config::AppDirectoriesOverride::Root(
                crate::boot::tests::isolated_app_dirs(),
            ));
        context.config_mut().plugins.0.insert(
            "updater".into(),
            json!({
                "endpoints": endpoints,
                "pubkey": pubkey,
                "requireSignedVersion": true,
                "allowDowngrades": false,
            }),
        );
        tauri::test::mock_builder().build(context).unwrap()
    }

    #[cfg(desktop)]
    fn release_json(identifier: &str, target: &str) -> String {
        json!({
            "productId": identifier,
            "channel": "stable",
            "endpoints": ["https://github.com/fixture/app/releases/latest/download/latest.json"],
            "pubkey": FIXTURE_PUBKEY.trim(),
            "downloadHosts": ["github.com", "release-assets.githubusercontent.com"],
            "target": target,
        })
        .to_string()
    }

    #[cfg(desktop)]
    #[test]
    fn windows_host_rejects_mismatched_os_and_arch_targets() {
        if !cfg!(all(target_os = "windows", target_arch = "x86_64")) {
            return;
        }
        let scratch = tempfile::tempdir().unwrap();
        let identifier = "com.example.fixture";
        let endpoints = ["https://github.com/fixture/app/releases/latest/download/latest.json"];
        for target in [
            "darwin-x86_64-app",
            "darwin-aarch64-app",
            "linux-x86_64-appimage",
            "windows-aarch64-nsis",
            "windows-i686-nsis",
            "windows-aarch64-msi",
        ] {
            let app = configured_app(identifier, &endpoints, FIXTURE_PUBKEY.trim());
            let result = create_from(
                app.handle().clone(),
                scratch.path().join("updates"),
                &release_json(identifier, target),
            );
            assert_eq!(
                result.err().map(|error| error.code()),
                Some(INVALID_RELEASE),
                "mismatched host target {target} must be rejected",
            );
            assert!(!app.handle().remove_plugin("updater"));
        }
    }

    #[cfg(desktop)]
    #[test]
    fn host_target_validation_matches_os_arch_and_bundle_type() {
        use tauri::utils::config::BundleType;

        assert!(
            validate_host_target(
                "windows-x86_64-nsis",
                Some("windows-x86_64"),
                Some(&BundleType::Nsis),
                false,
            )
            .is_ok()
        );
        assert!(
            validate_host_target(
                "windows-x86_64-msi",
                Some("windows-x86_64"),
                Some(&BundleType::Msi),
                false,
            )
            .is_ok()
        );
        assert!(
            validate_host_target(
                "windows-aarch64-nsis",
                Some("windows-aarch64"),
                Some(&BundleType::Nsis),
                false,
            )
            .is_ok()
        );
        assert!(
            validate_host_target("windows-x86_64-nsis", Some("windows-x86_64"), None, true,)
                .is_ok()
        );
        assert!(
            validate_host_target(
                "darwin-aarch64-app",
                Some("darwin-aarch64"),
                Some(&BundleType::App),
                false,
            )
            .is_ok()
        );
        assert!(
            validate_host_target(
                "linux-x86_64-appimage",
                Some("linux-x86_64"),
                Some(&BundleType::AppImage),
                false,
            )
            .is_ok()
        );
        assert!(
            validate_host_target("linux-x86_64-appimage", Some("linux-x86_64"), None, true,)
                .is_ok()
        );

        let rejected = [
            // Windows package type mismatch
            (
                "windows-x86_64-msi",
                Some("windows-x86_64"),
                Some(BundleType::Nsis),
                false,
            ),
            (
                "windows-x86_64-nsis",
                Some("windows-x86_64"),
                Some(BundleType::Msi),
                false,
            ),
            // Windows arch mismatch
            (
                "windows-aarch64-nsis",
                Some("windows-x86_64"),
                Some(BundleType::Nsis),
                false,
            ),
            ("windows-i686-nsis", Some("windows-x86_64"), None, true),
            // Windows unbundled release build cannot verify NSIS vs MSI
            ("windows-x86_64-nsis", Some("windows-x86_64"), None, false),
            ("windows-x86_64-msi", Some("windows-x86_64"), None, false),
            // Cross-OS conflicts
            (
                "darwin-x86_64-app",
                Some("windows-x86_64"),
                Some(BundleType::Nsis),
                false,
            ),
            (
                "linux-x86_64-appimage",
                Some("windows-x86_64"),
                Some(BundleType::Nsis),
                false,
            ),
            (
                "windows-x86_64-nsis",
                Some("windows-x86_64"),
                Some(BundleType::AppImage),
                false,
            ),
            // macOS & Linux mismatches
            (
                "darwin-x86_64-app",
                Some("darwin-aarch64"),
                Some(BundleType::App),
                false,
            ),
            ("darwin-aarch64-app", Some("darwin-aarch64"), None, false),
            (
                "linux-x86_64-appimage",
                Some("linux-x86_64"),
                Some(BundleType::Deb),
                false,
            ),
            ("linux-x86_64-appimage", Some("linux-x86_64"), None, false),
            // Unknown host target
            ("windows-x86_64-nsis", None, Some(BundleType::Nsis), false),
        ];
        for (release_target, host_target, bundle_type, is_dev) in rejected {
            assert_eq!(
                validate_host_target(release_target, host_target, bundle_type.as_ref(), is_dev)
                    .err()
                    .map(|error| error.code()),
                Some(INVALID_RELEASE),
                "expected rejection for release={release_target}, host={host_target:?}, bundle={bundle_type:?}, dev={is_dev}",
            );
        }
    }

    #[cfg(desktop)]
    #[test]
    fn create_from_with_host_enforces_bundle_type_and_null_plugin_absence() {
        use tauri::utils::config::BundleType;

        let scratch = tempfile::tempdir().unwrap();
        let identifier = "com.example.fixture";
        let endpoints = ["https://github.com/fixture/app/releases/latest/download/latest.json"];

        let matching_nsis = configured_app(identifier, &endpoints, FIXTURE_PUBKEY.trim());
        let updater = create_from_with_host(
            matching_nsis.handle().clone(),
            scratch.path().join("ok-nsis"),
            &release_json(identifier, "windows-x86_64-nsis"),
            Some("windows-x86_64"),
            Some(BundleType::Nsis),
            false,
        )
        .unwrap();
        assert!(updater.configured());
        assert!(matching_nsis.handle().remove_plugin("updater"));

        let mismatched_msi_on_nsis = configured_app(identifier, &endpoints, FIXTURE_PUBKEY.trim());
        assert_eq!(
            create_from_with_host(
                mismatched_msi_on_nsis.handle().clone(),
                scratch.path().join("bad-msi"),
                &release_json(identifier, "windows-x86_64-msi"),
                Some("windows-x86_64"),
                Some(BundleType::Nsis),
                false,
            )
            .err()
            .map(|error| error.code()),
            Some(INVALID_RELEASE),
        );
        assert!(!mismatched_msi_on_nsis.handle().remove_plugin("updater"));

        let unbundled_release = configured_app(identifier, &endpoints, FIXTURE_PUBKEY.trim());
        assert_eq!(
            create_from_with_host(
                unbundled_release.handle().clone(),
                scratch.path().join("bad-unbundled"),
                &release_json(identifier, "windows-x86_64-nsis"),
                Some("windows-x86_64"),
                None,
                false,
            )
            .err()
            .map(|error| error.code()),
            Some(INVALID_RELEASE),
        );
        assert!(!unbundled_release.handle().remove_plugin("updater"));

        let stray_plugin = configured_app(identifier, &endpoints, FIXTURE_PUBKEY.trim());
        assert_eq!(
            create_from_with_host(
                stray_plugin.handle().clone(),
                scratch.path().join("bad-null"),
                "null",
                Some("windows-x86_64"),
                Some(BundleType::Nsis),
                false,
            )
            .err()
            .map(|error| error.code()),
            Some(INVALID_RELEASE),
        );
        assert!(!stray_plugin.handle().remove_plugin("updater"));
    }

    #[cfg(desktop)]
    #[test]
    fn windows_payload_validation_matches_configured_installer_format() {
        let msi_bytes = [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1, 0x00];
        let exe_bytes = b"MZsynthetic-nsis";

        assert!(validate_windows_payload("windows-x86_64-nsis", exe_bytes).is_ok());
        assert!(validate_windows_payload("windows-x86_64-msi", &msi_bytes).is_ok());
        assert!(validate_windows_payload("darwin-aarch64-app", b"tar-gz").is_ok());
        assert!(validate_windows_payload("linux-x86_64-appimage", b"\x7fELF").is_ok());

        for (target, payload) in [
            ("windows-x86_64-nsis", msi_bytes.as_slice()),
            ("windows-x86_64-nsis", b"".as_slice()),
            ("windows-x86_64-nsis", b"PK\x03\x04".as_slice()),
            ("windows-x86_64-msi", exe_bytes.as_slice()),
            ("windows-x86_64-msi", &msi_bytes[..7]),
            ("windows-x86_64-unknown", exe_bytes.as_slice()),
        ] {
            assert_eq!(
                validate_windows_payload(target, payload)
                    .err()
                    .map(|error| error.code()),
                Some(INVALID_RELEASE),
                "expected payload mismatch rejection for target={target}",
            );
        }
    }
}
