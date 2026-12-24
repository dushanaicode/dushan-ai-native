//! 内置模块的显式装配目录；CLI 和合同工具直接读取声明，无需构造服务。

use deskbase_backend::ServerUrl;
use deskbase_desktop::config::{ConfigError, LoadedConfig};
use deskbase_framework::module::{
    ModuleDeclaration, ModuleRegistry, RegistryError, validate_enabled,
};
use deskbase_module_account::AccountService;
use deskbase_module_announcement::AnnouncementService;
use deskbase_module_customer_service::CustomerService;
use deskbase_module_demo::DemoService;
use deskbase_module_inbox::InboxService;
use deskbase_module_notify::NotifyService;
use deskbase_module_pay::PayService;
use deskbase_module_profile::ProfileService;
use deskbase_module_server::ServerService;
use deskbase_module_trade::TradeService;
use std::{collections::BTreeMap, sync::Arc};

pub const DECLARATIONS: [&ModuleDeclaration; 12] = [
    &deskbase_module_account::DECLARATION,
    &deskbase_module_notify::DECLARATION,
    &deskbase_module_files::DECLARATION,
    &deskbase_module_devtools::DECLARATION,
    &deskbase_module_demo::DECLARATION,
    &deskbase_module_server::DECLARATION,
    &deskbase_module_profile::DECLARATION,
    &deskbase_module_inbox::DECLARATION,
    &deskbase_module_announcement::DECLARATION,
    &deskbase_module_customer_service::DECLARATION,
    &deskbase_module_pay::DECLARATION,
    &deskbase_module_trade::DECLARATION,
];

fn module_settings(config: &LoadedConfig) -> BTreeMap<String, bool> {
    config
        .modules()
        .iter()
        .map(|(id, item)| (id.clone(), item.enabled))
        .collect()
}

/// 启动、恢复预检和产品配置检查共用，不构造运行期服务。
pub fn check_config(config: &LoadedConfig) -> Result<Option<ServerUrl>, ConfigError> {
    let enabled = validate_enabled(&DECLARATIONS, &module_settings(config)).map_err(|error| {
        let path = match &error {
            RegistryError::UnknownModule(id) => format!("modules.{id}"),
            RegistryError::CoreDisabled(id) => format!("modules.{id}.enabled"),
            RegistryError::DisabledDependency { module, dependency } => {
                return ConfigError::Field {
                    path: format!("modules.{module}.enabled"),
                    reason: format!("{module} 依赖 {dependency}，但 {dependency} 已关闭。请一起关闭 {module}，或启用 {dependency}。"),
                };
            }
            _ => "modules".into(),
        };
        ConfigError::Field { path, reason: error.to_string() }
    })?;
    match config.server_url() {
        Some(url) => ServerUrl::parse(url)
            .map(Some)
            .map_err(|error| ConfigError::Field {
                path: "server.url".into(),
                reason: error.to_string(),
            }),
        None if enabled["server"] => Err(ConfigError::Field {
            path: "server.url".into(),
            reason: "启用 server 时必须填写".into(),
        }),
        None => Ok(None),
    }
}

/// 编译进宿主的全部迁移，包含停用模块；CLI 不构造运行期服务。
pub fn migrations() -> Vec<deskbase_framework::db::migrate::Migration> {
    deskbase_framework::migrations::MIGRATIONS
        .iter()
        .copied()
        .chain(
            DECLARATIONS
                .iter()
                .flat_map(|declaration| declaration.migrations.iter().copied()),
        )
        .collect()
}

#[expect(
    clippy::too_many_arguments,
    reason = "宿主显式装配全部内置模块服务，避免隐藏全局状态"
)]
pub fn registry(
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
    config: &LoadedConfig,
) -> Result<ModuleRegistry, RegistryError> {
    ModuleRegistry::new(
        vec![
            account,
            notify,
            Arc::new(deskbase_module_files::FilesModule),
            Arc::new(deskbase_module_devtools::DevtoolsModule),
            demo,
            server,
            profile,
            inbox,
            announcement,
            customer,
            pay,
            trade,
        ],
        &module_settings(config),
    )
}
