//! 后端服务 HTTP 客户端、认证会话管理、头像安全编码与刷新令牌持久化。

/// 头像安全拉取、本地图片校验与白名单 `data:` URL 编码。
pub mod avatar;
/// 会员客服实时提示。
pub mod chat;
/// HTTP 客户端、内存会话与刷新令牌单飞续期状态机。
pub mod client;
/// 刷新令牌 Cookie 提取与凭据库键名派生。
pub mod cookie;
/// 后端错误码常量与令牌失效判定。
pub mod error;
/// DeskBase 网页视图来源（`Origin`）声明。
pub mod origin;
/// 后端密码策略、会员信息与会话快照数据结构。
pub mod types;
/// 后端服务地址校验与 `/app-api` 路径拼接。
pub mod url;
/// 后端请求 `User-Agent` 构造。
pub mod user_agent;

#[cfg(test)]
mod tests;

pub use avatar::{MAX_AVATAR_BYTES, default_avatar_filename, validate_avatar_bytes};
pub use client::{
    BackendClient, BackendSecrets, LoginCredential, LogoutCleanup, MAX_RESPONSE_BYTES,
    RememberedConnection,
};
pub use cookie::{REFRESH_COOKIE_PATH, RefreshCookie, extract_refresh_cookie, refresh_secret_key};
pub use error::{
    ACCOUNT_LOCKED, CAPTCHA_EXPIRED, CAPTCHA_INCORRECT, CAPTCHA_REQUIRED, ERROR_CODES, FILE_EMPTY,
    FILE_SIZE_EXCEEDED, FILE_TYPE_NOT_ALLOWED, INVALID_CREDENTIALS, MEMBER_NOT_FOUND,
    MOBILE_NOT_BOUND, MOBILE_USED, NETWORK_TIMEOUT, NETWORK_UNREACHABLE, NOT_FOUND, ORIGIN_DENIED,
    PASSWORD_INVALID, PERMISSION_DENIED, PROTOCOL_INVALID, RATE_LIMITED, SERVER_ERROR,
    SESSION_EXPIRED, SMS_CODE_EXPIRED, SMS_CODE_INVALID, SMS_SCENE_NOT_ALLOWED, URL_INVALID,
    USER_DISABLED, is_token_failure_code,
};
pub use origin::{WEBVIEW_ORIGIN, webview_origin};
pub use types::{
    BackendSessionSnapshot, BackendUser, CaptchaPurpose, PasswordPolicy, ServerCaptcha,
    SessionExpiredKind, SessionExpiredNotice,
};
pub use url::{MAX_SERVER_URL_CHARS, ServerUrl};
pub use user_agent::{
    build_user_agent, build_user_agent_with_platform, default_user_agent, platform_comment,
};
