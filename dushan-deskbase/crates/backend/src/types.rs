//! 密码策略、会员信息、会话快照与过期通知的数据结构。

use deskbase_framework::time::Timestamp;
use serde::{Deserialize, Serialize};
use ts_rs::TS;

/// 会员公开认证流程允许的两种拼图用途。
#[derive(Clone, Copy, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "snake_case")]
pub enum CaptchaPurpose {
    /// 密码登录或登录短信。
    Login,
    /// 忘记密码短信。
    PasswordReset,
}

/// 仅向 WebView 传递拼图信息，不包含会话凭据。
#[derive(Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct ServerCaptcha {
    /// 本次挑战标识。
    pub challenge_id: String,
    /// JPEG 背景图的 Base64。
    pub image: String,
    /// 透明 PNG 拼图的 Base64。
    pub piece: String,
    /// 拼图宽度，使用原图像素。
    pub piece_width: u16,
}

/// 服务端密码复杂度下限与字节上限配置。
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct PasswordPolicy {
    /// 密码允许的最少字符数。
    pub min_length: u32,
    /// 密码 UTF-8 编码允许的最大字节数。
    pub max_bytes: u32,
}

/// 远端会员账号的基础资料（对应 `/app-api/member/user/get` + Rust 侧安全编码的头像 data URL）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct BackendUser {
    /// 会员唯一标识。
    pub id: String,
    /// 会员手机号。
    #[serde(default)]
    pub mobile: Option<String>,
    /// 会员昵称。
    #[serde(default)]
    pub nickname: Option<String>,
    /// 头像地址。
    #[serde(default)]
    pub avatar: Option<String>,
    /// 经 Rust 侧安全拉取校验并编码的头像 `data:` URL；无头像或拉取校验失败时为 `None`。
    #[serde(default)]
    pub avatar_data_url: Option<String>,
}

/// 内存中已建立的远端会员会话只读快照（不含访问令牌与刷新令牌原文）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct BackendSessionSnapshot {
    /// 登录时是否撤销了注销申请，自动恢复不会撤销。
    pub deletion_cancelled: bool,
    /// 本次登录或恢复建立的本地会话标识（非敏感单调编号，用于核验跨步骤命令归属）。
    pub session_id: String,
    /// 当前连接的规范化服务根地址。
    pub server_url: String,
    /// 当前登录会员资料。
    pub user: BackendUser,
    /// 本次会话建立的时间戳。
    pub connected_at: Timestamp,
    /// 最近一次刷新访问令牌的时间戳；尚未续期时为 `None`。
    pub last_refreshed_at: Option<Timestamp>,
    /// 本次会话累计成功续期访问令牌的次数。
    pub refresh_count: u32,
}

/// 会话失效的原因分类。
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub enum SessionExpiredKind {
    /// 访问令牌与刷新令牌均失效，或账号被停用，需要重新登录。
    TokenExpired,
    /// 刷新请求因桌面端 `Origin` 不在服务端白名单内而被拒绝。
    OriginDenied,
}

/// 会话失效时记录并广播的通知详情，供界面展示原因与排查提示。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct SessionExpiredNotice {
    /// 失效原因分类。
    pub kind: SessionExpiredKind,
    /// 触发来源拒绝时实际发送的桌面端 `Origin`；其他情况为 `None`。
    pub origin: Option<String>,
}
