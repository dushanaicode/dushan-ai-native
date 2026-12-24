//! 桌面和 CLI 共用的模块装配与契约目录；桌面入口及其测试归 binary（链接 Windows 资源清单），移动平台由库入口启动。
#[cfg(mobile)]
extern crate self as dushan_deskbase_lib;

pub const PRODUCT_CONFIG: &str = include_str!("../../config.toml");

pub mod contract;
pub mod modules;

#[cfg(mobile)]
mod application;
#[cfg(mobile)]
mod boot;
#[cfg(mobile)]
mod commands;
#[cfg(mobile)]
mod data;
#[cfg(mobile)]
mod diagnostics;
#[cfg(mobile)]
pub mod exchange;
#[cfg(mobile)]
mod file_ingress;
#[cfg(mobile)]
mod i18n;
#[cfg(mobile)]
#[cfg(test)]
mod ipc_tests;
#[cfg(mobile)]
mod lifecycle;
#[cfg(mobile)]
mod native;
#[cfg(mobile)]
mod notification;
#[cfg(mobile)]
mod picked_files;
#[cfg(mobile)]
mod ports;
#[cfg(mobile)]
mod restore;
#[cfg(mobile)]
mod startup_recovery;
#[cfg(mobile)]
pub mod state;
#[cfg(mobile)]
mod stream;
#[cfg(mobile)]
mod window;

#[cfg(mobile)]
#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    if !matches!(application::run(), Ok(0)) {
        eprintln!("宿主未能启动，详见启动故障提示。");
    }
}
