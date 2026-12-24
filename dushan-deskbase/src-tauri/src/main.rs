#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

#[cfg(desktop)]
mod application;
#[cfg(desktop)]
mod boot;
#[cfg(desktop)]
mod commands;
#[cfg(desktop)]
mod data;
#[cfg(desktop)]
mod diagnostics;
#[cfg(desktop)]
pub mod exchange;
#[cfg(desktop)]
mod file_ingress;
#[cfg(desktop)]
mod i18n;
#[cfg(desktop)]
#[cfg(test)]
mod ipc_tests;
#[cfg(desktop)]
mod lifecycle;
#[cfg(desktop)]
mod native;
#[cfg(desktop)]
mod notification;
#[cfg(desktop)]
mod picked_files;
#[cfg(desktop)]
mod ports;
#[cfg(desktop)]
mod restore;
#[cfg(desktop)]
mod startup_recovery;
#[cfg(desktop)]
pub mod state;
#[cfg(desktop)]
mod stream;
#[cfg(desktop)]
mod window;

#[cfg(desktop)]
use dushan_deskbase_lib::modules;
use std::process::ExitCode;

fn main() -> ExitCode {
    #[cfg(desktop)]
    {
        match application::run() {
            Ok(0) => ExitCode::SUCCESS,
            Ok(_) => ExitCode::FAILURE,
            Err(_) => {
                eprintln!("宿主未能启动，详见启动故障提示。");
                ExitCode::FAILURE
            }
        }
    }
    #[cfg(not(desktop))]
    {
        ExitCode::SUCCESS
    }
}
