//! 固定桌面渠道；配置 gate 与账号许可共同保护同步发送。

use deskbase_framework::{error::AppError, id::Id, param::ParamStore};

use crate::{NotifyService, notifications::NotificationItem, quiet};

/// 外部投递结果；错误只保留安全错误码，不保存传输细节。
#[derive(Debug, PartialEq, Eq)]
pub enum DesktopDelivery {
    Delivered,
    Failed(Option<String>),
    Unknown(Option<String>),
    Skipped,
}

/// 宿主在配置读锁内读取实时开关，开启时恰好调用一次 send，关闭返回 Skipped。
/// 必须持锁至同步回调结束；锁中毒返回 AppError，不得使用启动快照。
/// 回调不能重入配置锁；翻译、异步参数读取必须先完成。
pub trait DesktopGate: Send + Sync {
    fn with_enabled(
        &self,
        send: &mut dyn FnMut() -> Result<DesktopDelivery, AppError>,
    ) -> Result<DesktopDelivery, AppError>;
}

/// 宿主发送纯文本；成功表示系统通知插件接受了请求。
pub trait DesktopNotifier: Send + Sync {
    /// 发送失败使用 notify 的 DESKTOP_FAILED；调用方不记录原始传输错误。
    fn send(&self, title: &str, body: &str) -> Result<(), AppError>;

    /// 查询 main 窗口焦点。查询失败必须返回 true，并只记录安全 reason_code。
    fn window_focused(&self) -> bool;
}

struct DesktopPolicy {
    quiet_enabled: bool,
    quiet_start: i64,
    quiet_end: i64,
    when_focused: bool,
}

impl NotifyService {
    async fn read_desktop_policy(params: &ParamStore) -> Result<DesktopPolicy, AppError> {
        Ok(DesktopPolicy {
            quiet_enabled: params.bool("notify.quiet_enabled").await?,
            quiet_start: params.int("notify.quiet_start_hour").await?,
            quiet_end: params.int("notify.quiet_end_hour").await?,
            when_focused: params.bool("notify.desktop_when_focused").await?,
        })
    }

    fn deliver_with_policy(
        &self,
        policy: &DesktopPolicy,
        title: &str,
        body: &str,
    ) -> Result<DesktopDelivery, AppError> {
        self.desktop_gate.with_enabled(&mut || {
            if policy.quiet_enabled
                && quiet::in_window(
                    quiet::local_hour((self.clock)()),
                    policy.quiet_start,
                    policy.quiet_end,
                )
            {
                return Ok(DesktopDelivery::Skipped);
            }
            if !policy.when_focused && self.notifier.window_focused() {
                return Ok(DesktopDelivery::Skipped);
            }
            self.notifier.send(title, body)?;
            Ok(DesktopDelivery::Delivered)
        })
    }

    /// 按统一桌面通知门控（总开关、通知模块启用状态、免打扰时段与前台窗口策略）发送纯文本系统通知。
    pub async fn send_desktop_message(
        &self,
        title: &str,
        body: &str,
    ) -> Result<DesktopDelivery, AppError> {
        if self
            .desktop_gate
            .with_enabled(&mut || Ok(DesktopDelivery::Delivered))?
            == DesktopDelivery::Skipped
        {
            return Ok(DesktopDelivery::Skipped);
        }
        let Some(started) = self.started.get() else {
            return Ok(DesktopDelivery::Skipped);
        };
        let policy = Self::read_desktop_policy(&started.params).await?;
        self.deliver_with_policy(&policy, title, body)
    }

    pub(super) async fn send_desktop(
        &self,
        recipient: Id,
        item: &NotificationItem,
    ) -> Result<DesktopDelivery, AppError> {
        if self
            .desktop_gate
            .with_enabled(&mut || Ok(DesktopDelivery::Delivered))?
            == DesktopDelivery::Skipped
        {
            return Ok(DesktopDelivery::Skipped);
        }
        let started = self.started()?;
        let policy = Self::read_desktop_policy(&started.params).await?;
        self.account
            .with_active_user(recipient, || {
                let title = started.translator.text(&item.title_key, &item.params)?;
                let body = started.translator.text(&item.body_key, &item.params)?;
                self.deliver_with_policy(&policy, &title, &body)
            })
            .await
            .map(|result| result.unwrap_or(DesktopDelivery::Skipped))
    }
}
