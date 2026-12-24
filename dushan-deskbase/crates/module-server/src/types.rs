pub use deskbase_backend::{
    BackendUser, CaptchaPurpose, ServerCaptcha, SessionExpiredKind, SessionExpiredNotice,
};

use deskbase_backend::BackendSessionSnapshot;
use deskbase_framework::time::Timestamp;
use serde::{Deserialize, Serialize};
use ts_rs::TS;

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerLoginInput {
    pub mobile: String,
    pub password: String,
    #[ts(optional)]
    pub verification: Option<String>,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerCaptchaGetInput {
    pub purpose: CaptchaPurpose,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerCaptchaCheckInput {
    pub purpose: CaptchaPurpose,
    pub challenge_id: String,
    pub x: u16,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerSmsSendInput {
    pub mobile: String,
    pub purpose: CaptchaPurpose,
    #[ts(optional)]
    pub verification: Option<String>,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerSmsLoginInput {
    pub mobile: String,
    pub code: String,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerPasswordResetInput {
    pub mobile: String,
    pub code: String,
    pub password: String,
}

#[derive(Clone, Debug, Default, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ServerLogoutInput {
    /// 指定本次退出仅作用于该会话代次；未传时执行当前连接与记住凭据的常规断开。
    #[serde(default)]
    #[ts(optional)]
    pub session_id: Option<String>,
}

/// 断开服务器会话后的完成结果：本机清理完成后，区分远端是否已明确确认撤销。
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub enum ServerLogoutResult {
    /// 本机登录态、凭据与自动连接已清理，且服务端明确确认注销。
    RemoteConfirmed,
    /// 本机登录态、凭据与自动连接已清理，但远端注销未确认（离线、网络失败或无法核验归属）。
    RemoteUnconfirmed,
}

#[derive(Clone, Debug, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct ServerSession {
    pub deletion_cancelled: bool,
    pub session_id: String,
    pub server_url: String,
    pub user: BackendUser,
    pub connected_at: Timestamp,
    pub last_refreshed_at: Option<Timestamp>,
    pub refresh_count: u32,
}

impl ServerSession {
    pub(crate) fn from_snapshot(snapshot: BackendSessionSnapshot) -> Self {
        Self {
            deletion_cancelled: snapshot.deletion_cancelled,
            session_id: snapshot.session_id,
            server_url: snapshot.server_url,
            user: snapshot.user,
            connected_at: snapshot.connected_at,
            last_refreshed_at: snapshot.last_refreshed_at,
            refresh_count: snapshot.refresh_count,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub enum ServerSessionState {
    Connected,
    Disconnected,
}

#[derive(Clone, Debug, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct ServerSessionStatus {
    pub state: ServerSessionState,
    pub session: Option<ServerSession>,
    pub remembered_mobile: Option<String>,
    pub expired_reason: Option<SessionExpiredNotice>,
    pub webview_origin: String,
}
