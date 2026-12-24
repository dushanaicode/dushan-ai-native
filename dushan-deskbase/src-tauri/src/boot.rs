//! 具体阶段消耗式启动；每个关闭动作在资源获得时捕获句柄。

use clap::Parser;
use deskbase_backend::{BackendClient, ServerUrl};
use deskbase_desktop::{
    config::{self, CONFIG_INVALID, ConfigError, ConfigSource},
    identity::CREDENTIAL_SERVICE,
    picked_files::PickedFileStore,
};
use deskbase_framework::{
    bootstrap::{ShutdownStack, Started, step},
    cache::Cache,
    db::{
        Db,
        migrate::{self, MigrationStatus},
    },
    error::{AppError, INTERNAL_UNEXPECTED},
    file::FileStore,
    i18n::Translator,
    instance::InstanceId,
    job::{JobQueue, JobRunner},
    logging::{self, LogLevelHandle, StartupRecord},
    module::{Capability, Extensions, Identity, ModuleContext, ModuleRegistry},
    network::ProxySecrets,
    param::ParamStore,
    secret::SecretStore,
    stream::StreamRegistry,
    time::Timestamp,
};
use deskbase_module_account::AccountService;
use deskbase_module_announcement::AnnouncementService;
use deskbase_module_customer_service::CustomerService;
use deskbase_module_demo::{DemoPreferences, DemoService};
use deskbase_module_inbox::InboxService;
use deskbase_module_notify::{DesktopNotifier, NotifyService};
use deskbase_module_pay::PayService;
use deskbase_module_profile::ProfileService;
use deskbase_module_server::ServerService;
use deskbase_module_trade::TradeService;
use std::{
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};
use tauri::{AppHandle, Manager, Runtime};

use crate::{
    exchange, i18n,
    lifecycle::Lifecycle,
    modules,
    native::{self, NativeServices},
    notification::SystemNotifier,
    ports::{self, InboxDesktopBridge, SettingsPorts},
    state::{AppState, SharedConfig},
};

#[derive(Default, Parser)]
#[command(version, about)]
pub(crate) struct Options {
    /// 应用状态目录，优先于 DESKBASE_STATE_ROOT。
    #[arg(long, value_name = "PATH")]
    pub state_root: Option<PathBuf>,
    /// 配置覆盖，可重复，例如 --set logging.level=debug。
    #[arg(long = "set", value_name = "段.键=值")]
    pub overrides: Vec<String>,
    #[arg(long, hide = true, value_parser = parse_prepared)]
    pub restore_prepared: Option<String>,
    /// 系统文件、目录或应用 URI；只进入接入队列。
    #[arg(value_name = "OPEN")]
    pub open: Vec<String>,
}

fn parse_prepared(value: &str) -> Result<String, String> {
    if deskbase_desktop::restore::valid_id(value) {
        Ok(value.into())
    } else {
        Err("恢复标识无效".into())
    }
}

type SecretFactory = dyn Fn(&Path) -> Result<ProxySecrets, AppError> + Send + Sync;
type NativeFactory = dyn Fn(&Path, &SharedConfig, bool, &Lifecycle) -> Result<NativeServices, AppError>
    + Send
    + Sync;

pub(crate) struct Ports {
    pub product: &'static str,
    pub notifier: Arc<dyn DesktopNotifier>,
    pub secrets: Box<SecretFactory>,
    pub native: Box<NativeFactory>,
}

impl Ports {
    pub fn system(app: &AppHandle, lifecycle: Arc<Lifecycle>) -> Self {
        let native_app = app.clone();
        Self {
            product: dushan_deskbase_lib::PRODUCT_CONFIG,
            notifier: Arc::new(SystemNotifier(app.clone())),
            secrets: Box::new(|root| Ok(SecretStore::new(root, CREDENTIAL_SERVICE)?.boxed())),
            native: Box::new(move |root, config, explicit, _| {
                native::system(&native_app, &lifecycle, root, config, explicit)
            }),
        }
    }
}

struct Configured {
    product: &'static str,
    server_url: Option<ServerUrl>,
    root: PathBuf,
    overrides: Vec<String>,
    ephemeral_webview: bool,
    explicit_root: bool,
    config: SharedConfig,
    log_level: LogLevelHandle,
    instance: InstanceId,
}

struct Services {
    account: Arc<AccountService>,
    notify: Arc<NotifyService>,
    demo: Arc<DemoService>,
    server: Arc<ServerService>,
    profile: Arc<ProfileService>,
    inbox: Arc<InboxService>,
    announcement: Arc<AnnouncementService>,
    customer: Arc<CustomerService>,
    pay: Arc<PayService>,
    trade: Arc<TradeService>,
    secrets: Arc<ProxySecrets>,
    translator: Arc<dyn Translator>,
    picked_files: Arc<PickedFileStore>,
}

struct ServicesReady {
    configured: Configured,
    services: Services,
    registry: ModuleRegistry,
    extensions: Extensions,
}

struct DataReady {
    previous: ServicesReady,
    db: Db,
    migrations: MigrationStatus,
    cache: Cache,
    params: ParamStore,
    files: FileStore,
}

struct ModulesReady {
    configured: Configured,
    services: Services,
    registry: Arc<ModuleRegistry>,
    extensions: Extensions,
    db: Db,
    migrations: MigrationStatus,
    cache: Cache,
    params: ParamStore,
    files: FileStore,
}

struct RuntimeReady {
    previous: ModulesReady,
    jobs: JobQueue,
}

pub(crate) struct Running {
    pub state: AppState,
    pub shutdown: Arc<Started>,
}

pub(crate) fn internal(error: impl std::error::Error + Send + Sync + 'static) -> AppError {
    AppError::new(INTERNAL_UNEXPECTED).with_source(error)
}

pub(crate) async fn initialize<R: Runtime>(
    app: &AppHandle<R>,
    options: Options,
    lifecycle: &Lifecycle,
    ports: Ports,
) -> Result<Running, AppError> {
    let mut shutdown = ShutdownStack::default();
    let result = async {
        let configured = configure(app, options, lifecycle, &mut shutdown, ports.product).await?;
        let services = step("services", configure_services(configured, &ports)).await?;
        let data = open_data(services, &ports, &mut shutdown).await?;
        let modules = step("module-start", start_modules(data, &mut shutdown)).await?;
        let runtime = step("jobs", start_runtime(modules, lifecycle, &mut shutdown)).await?;
        let native = step("native", async {
            lifecycle.window.set_root(
                runtime
                    .previous
                    .configured
                    .root
                    .canonicalize()
                    .map_err(internal)?,
            )?;
            let configured = &runtime.previous.configured;
            let native = Arc::new((ports.native)(
                &configured.root,
                &configured.config,
                configured.explicit_root,
                lifecycle,
            )?);
            let close = native.clone();
            shutdown.push("native", move || async move { close.shutdown() });
            if !native.updater.configured()
                && ports::read(&configured.config)?
                    .native_settings()
                    .check_on_start
                    .value
            {
                return Err(AppError::new(
                    deskbase_desktop::native::updater::UNCONFIGURED,
                ));
            }
            Ok(native)
        })
        .await?;
        step("ipc", async {
            Ok(runtime.into_state(lifecycle, &mut shutdown, native))
        })
        .await
    }
    .await;
    match result {
        Ok(state) => Ok(Running {
            state,
            shutdown: Arc::new(shutdown.into_started()),
        }),
        Err(error) => {
            lifecycle.gate.close_admission();
            shutdown.rollback().await;
            Err(error)
        }
    }
}

fn invalid_config(error: ConfigError) -> AppError {
    eprintln!("{error}");
    let path = match error {
        ConfigError::Field { path, .. } => path,
        ConfigError::Override { origin, .. } => origin.into(),
        ConfigError::Read { .. } | ConfigError::Syntax { .. } => "config.toml".into(),
    };
    AppError::new(CONFIG_INVALID).with_param("path", path)
}

async fn configure<R: Runtime>(
    app: &AppHandle<R>,
    options: Options,
    lifecycle: &Lifecycle,
    shutdown: &mut ShutdownStack,
    product: &'static str,
) -> Result<Configured, AppError> {
    let explicit_root =
        options.state_root.is_some() || std::env::var_os("DESKBASE_STATE_ROOT").is_some();
    let ephemeral_webview = cfg!(target_os = "macos") && explicit_root;
    let root = step("root", async {
        deskbase_desktop::state_root::resolve(options.state_root, || {
            app.path().app_data_dir().map_err(Into::into)
        })
        .map_err(internal)
    })
    .await?;
    step("restore", async {
        deskbase_desktop::restore::before_start(
            &root,
            &root.join("Temp/restore"),
            options.restore_prepared.as_deref(),
        )
    })
    .await?;
    step("startup-record", async { lifecycle.begin_record(&root) }).await?;
    let (config, server_url) = step("config", async {
        let config = config::load(product, &root, std::env::vars(), &options.overrides)
            .map_err(invalid_config)?;
        let server_url = modules::check_config(&config).map_err(invalid_config)?;
        Ok((config, server_url))
    })
    .await?;
    let (guard, log_level) = step("logging", async {
        logging::init(
            &root,
            config.logging(),
            &StartupRecord {
                version: env!("CARGO_PKG_VERSION").into(),
                config_file_exists: config.file_exists(),
                environment_keys: config
                    .source_keys(ConfigSource::Environment)
                    .into_iter()
                    .map(str::to_owned)
                    .collect(),
                command_line_keys: config
                    .source_keys(ConfigSource::CommandLine)
                    .into_iter()
                    .map(str::to_owned)
                    .collect(),
            },
        )
        .map_err(internal)
    })
    .await?;
    shutdown.push("logging", move || async move {
        drop(guard);
        Ok(())
    });
    let instance = step("instance", async { InstanceId::load_or_create(&root) }).await?;
    Ok(Configured {
        product,
        server_url,
        root,
        config: Arc::new(Mutex::new(config)),
        log_level,
        instance,
        overrides: options.overrides,
        ephemeral_webview,
        explicit_root,
    })
}

async fn configure_services(
    configured: Configured,
    ports: &Ports,
) -> Result<ServicesReady, AppError> {
    let settings = Arc::new(SettingsPorts {
        root: configured.root.clone(),
        config: configured.config.clone(),
    });
    let account = Arc::new(AccountService::new(settings.clone(), Timestamp::now));
    let notify = Arc::new(NotifyService::new(
        account.clone(),
        settings.clone(),
        ports.notifier.clone(),
        Timestamp::now,
    ));
    let secrets = Arc::new((ports.secrets)(&configured.root)?);
    let backend = Arc::new(BackendClient::with_identity(
        secrets.clone(),
        env!("DESKBASE_PRODUCT_NAME"),
        env!("DESKBASE_APP_VERSION"),
    )?);
    let server = Arc::new(ServerService::new(
        backend.clone(),
        configured.server_url.clone(),
    ));
    let profile = Arc::new(ProfileService::new(backend.clone()));
    let inbox = Arc::new(InboxService::new(
        backend.clone(),
        Arc::new(InboxDesktopBridge {
            notify: notify.clone(),
        }),
    ));
    let announcement = Arc::new(AnnouncementService::new(backend.clone()));
    let pay = Arc::new(PayService::new(backend.clone()));
    let trade = Arc::new(TradeService::new(backend.clone()));
    let customer = Arc::new(CustomerService::new(backend));
    let preferences = configured.config.clone();
    let demo = Arc::new(DemoService::new(
        account.clone(),
        Arc::new(move || {
            let config = ports::read(&preferences)?;
            Ok(DemoPreferences {
                developer_mode: config.settings().developer_mode.value,
                language: config.language(),
            })
        }),
    ));
    let registry = modules::registry(
        account.clone(),
        notify.clone(),
        demo.clone(),
        server.clone(),
        profile.clone(),
        inbox.clone(),
        announcement.clone(),
        customer.clone(),
        pay.clone(),
        trade.clone(),
        &*ports::read(&configured.config)?,
    )
    .map_err(internal)?;
    registry
        .check_capabilities(&[Capability::Job, Capability::Exchange, Capability::File])
        .map_err(internal)?;
    let picked_files = Arc::new(PickedFileStore::default());
    let extensions = registry
        .freeze(exchange::handlers(
            account.clone(),
            demo.clone(),
            picked_files.clone(),
        ))
        .map_err(internal)?;
    let translator = i18n::translator(configured.config.clone())?;
    Ok(ServicesReady {
        configured,
        registry,
        extensions,
        services: Services {
            account,
            notify,
            demo,
            server,
            profile,
            inbox,
            announcement,
            customer,
            pay,
            trade,
            secrets,
            translator,
            picked_files,
        },
    })
}

async fn open_data(
    previous: ServicesReady,
    ports: &Ports,
    shutdown: &mut ShutdownStack,
) -> Result<DataReady, AppError> {
    let config = ports::read(&previous.configured.config)?.clone();
    let root = &previous.configured.root;
    let (db, migrations) = step("database", async {
        let db = Db::connect(config.database(), &previous.services.secrets, root).await?;
        // 本阶段的迁移失败必须自行关库，再让外层回滚之前的阶段。
        match migrate::startup(
            &db,
            &previous.registry.migrations(),
            root,
            config.database().backup_keep,
        )
        .await
        {
            Ok(report) => Ok((db, report)),
            Err(error) => {
                db.close().await;
                Err(error)
            }
        }
    })
    .await?;
    let database = db.clone();
    shutdown.push("database", move || async move {
        database.close().await;
        Ok(())
    });
    let cache = step(
        "cache",
        Cache::connect(config.cache(), &previous.services.secrets),
    )
    .await?;
    let (params, files) = step("stores", async {
        let declarations = previous
            .registry
            .declarations()
            .map(|d| (d.id, d.permissions, d.params))
            .collect::<Vec<_>>();
        let params = ParamStore::new(
            db.clone(),
            cache.clone(),
            (ports.secrets)(root)?,
            &declarations,
        )?;
        let files = FileStore::new(
            db.clone(),
            root,
            previous.configured.instance,
            deskbase_framework::file::DEFAULT_MAX_MIB,
            &previous.registry.file_purposes(),
        )
        .with_reference_checkers(previous.extensions.file_reference_checkers().to_vec());
        Ok((params, files))
    })
    .await?;
    Ok(DataReady {
        previous,
        db,
        migrations,
        cache,
        params,
        files,
    })
}

async fn start_modules(
    data: DataReady,
    shutdown: &mut ShutdownStack,
) -> Result<ModulesReady, AppError> {
    let DataReady {
        previous:
            ServicesReady {
                configured,
                services,
                mut registry,
                extensions,
            },
        db,
        migrations,
        cache,
        params,
        files,
    } = data;
    registry
        .start(ModuleContext {
            extensions: &extensions,
            db: &db,
            cache: &cache,
            params: &params,
            files: &files,
            permissions: &registry.permissions(),
            dictionaries: &registry.dictionaries(),
            translator: &services.translator,
        })
        .await?;
    let registry = Arc::new(registry);
    let modules = registry.clone();
    shutdown.push("modules", move || async move { modules.stop().await });
    Ok(ModulesReady {
        configured,
        services,
        registry,
        extensions,
        db,
        migrations,
        cache,
        params,
        files,
    })
}

async fn start_runtime(
    previous: ModulesReady,
    lifecycle: &Lifecycle,
    shutdown: &mut ShutdownStack,
) -> Result<RuntimeReady, AppError> {
    let gate = lifecycle.gate.clone();
    // 在执行器之前登记：逆序为停止执行器、排空 IPC/运行日志许可、停止模块。
    shutdown.push("drain", move || async move {
        gate.close().await;
        Ok(())
    });
    let jobs = JobQueue::new(
        previous.db.clone(),
        previous.extensions.job_handlers().to_vec(),
        previous.registry.schedules(),
        previous.extensions.job_completion_hooks().to_vec(),
        previous.configured.instance,
    )?;
    let config = ports::read(&previous.configured.config)?.jobs();
    let runner = JobRunner::start(
        jobs.clone(),
        previous.extensions.identity().permission_lookup.clone(),
        config,
        lifecycle.gate.clone(),
    )
    .await?;
    shutdown.push("jobs", move || async move { runner.stop().await });
    Ok(RuntimeReady { previous, jobs })
}

impl RuntimeReady {
    fn into_state(
        self,
        lifecycle: &Lifecycle,
        shutdown: &mut ShutdownStack,
        native: Arc<NativeServices>,
    ) -> AppState {
        let ModulesReady {
            configured,
            services,
            registry,
            extensions,
            db,
            migrations,
            cache,
            params,
            files,
        } = self.previous;
        let streams = StreamRegistry::default();
        let active_streams = streams.clone();
        let gate = lifecycle.gate.clone();
        shutdown.push("ipc", move || async move {
            gate.close_admission();
            active_streams.close()
        });
        let identity = extensions.identity();
        AppState {
            native,
            file_ingress: lifecycle.file_ingress.clone(),
            diagnostics_probe: Mutex::new(None),
            data: deskbase_desktop::data::DataService::new(
                configured.product,
                db.clone(),
                configured.root.clone(),
                configured.root.join("Temp/backup"),
                configured.root.join("Temp/restore"),
            ),
            workbench: deskbase_desktop::workbench::WorkbenchStore::new(
                &configured.root,
                &configured.root.join("Temp/workbench"),
            ),
            keyboard: deskbase_desktop::keyboard::KeyboardStore::new(&configured.root),
            state_root: configured.root,
            overrides: configured.overrides,
            config: configured.config,
            ephemeral_webview: configured.ephemeral_webview,
            explicit_root: configured.explicit_root,
            log_level: configured.log_level,
            instance: configured.instance,
            db,
            migrations,
            cache,
            params,
            files,
            picked_files: services.picked_files,
            modules: registry,
            identity: Identity {
                actor_resolver: identity.actor_resolver.clone(),
                permission_checker: identity.permission_checker.clone(),
                permission_lookup: identity.permission_lookup.clone(),
            },
            jobs: self.jobs,
            account: services.account,
            notify: services.notify,
            demo: services.demo,
            server: services.server,
            profile: services.profile,
            inbox: services.inbox,
            announcement: services.announcement,
            customer: services.customer,
            pay: services.pay,
            trade: services.trade,
            network_secrets: services.secrets,
            gate: lifecycle.gate.clone(),
            streams,
        }
    }
}

#[cfg(test)]
pub(crate) mod tests;
