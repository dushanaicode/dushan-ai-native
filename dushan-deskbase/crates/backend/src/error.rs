//! 后端客户端错误码定义、统一响应信封与业务错误映射。

use deskbase_framework::error::{AppError, ErrorCode};
use reqwest::StatusCode;
use serde::Deserialize;

use crate::origin::webview_origin;

/// 服务器地址格式无效（非回环地址未使用 `https://`、格式非法或规范化超长等）。
pub const URL_INVALID: ErrorCode = ErrorCode::new("backend.url.invalid");
/// 无法与远端服务器建立网络连接。
pub const NETWORK_UNREACHABLE: ErrorCode = ErrorCode::new("backend.network.unreachable");
/// 连接或等待远端服务器响应超时。
pub const NETWORK_TIMEOUT: ErrorCode = ErrorCode::new("backend.network.timeout");
/// 服务器响应不符合约定信封或字段结构，无法反序列化。
pub const PROTOCOL_INVALID: ErrorCode = ErrorCode::new("backend.protocol.invalid");
/// 手机号或密码错误。
pub const INVALID_CREDENTIALS: ErrorCode = ErrorCode::new("backend.auth.invalid_credentials");
/// 会员账号已被停用，无法登录或继续访问。
pub const USER_DISABLED: ErrorCode = ErrorCode::new("backend.auth.user_disabled");
/// 账号因多次登录失败被暂时锁定。
pub const ACCOUNT_LOCKED: ErrorCode = ErrorCode::new("backend.auth.account_locked");
/// 登录或发送短信需要先完成人机验证。
pub const CAPTCHA_REQUIRED: ErrorCode = ErrorCode::new("backend.auth.captcha_required");
/// 拼图位置错误，仍可在同一张图重试。
pub const CAPTCHA_INCORRECT: ErrorCode = ErrorCode::new("backend.auth.captcha_incorrect");
/// 挑战已经失效或超出尝试次数，需要更换拼图。
pub const CAPTCHA_EXPIRED: ErrorCode = ErrorCode::new("backend.auth.captcha_expired");
/// 新密码不符合服务器的密码策略要求。
pub const PASSWORD_INVALID: ErrorCode = ErrorCode::new("backend.auth.password_invalid");
/// 短信验证码不存在、错误、已使用或尝试次数过多。
pub const SMS_CODE_INVALID: ErrorCode = ErrorCode::new("backend.auth.sms_code_invalid");
/// 短信验证码已过期。
pub const SMS_CODE_EXPIRED: ErrorCode = ErrorCode::new("backend.auth.sms_code_expired");
/// 当前认证入口不支持请求的短信场景。
pub const SMS_SCENE_NOT_ALLOWED: ErrorCode = ErrorCode::new("backend.auth.sms_scene_not_allowed");
/// 服务器拒绝了桌面端的 `Origin` 来源头，需在服务端放行。
pub const ORIGIN_DENIED: ErrorCode = ErrorCode::new("backend.auth.origin_denied");
/// 未登录、访问令牌失效或刷新续期失败导致会话过期。
pub const SESSION_EXPIRED: ErrorCode = ErrorCode::new("backend.auth.session_expired");
/// 当前账号缺少执行该接口所需的权限。
pub const PERMISSION_DENIED: ErrorCode = ErrorCode::new("backend.auth.permission_denied");
/// 会员用户不存在。
pub const MEMBER_NOT_FOUND: ErrorCode = ErrorCode::new("backend.member.user_not_found");
/// 当前会员尚未绑定手机号，或手机号未注册会员。
pub const MOBILE_NOT_BOUND: ErrorCode = ErrorCode::new("backend.member.mobile_not_bound");
/// 手机号已被其他会员绑定使用。
pub const MOBILE_USED: ErrorCode = ErrorCode::new("backend.member.mobile_used");
/// 上传的文件为空。
pub const FILE_EMPTY: ErrorCode = ErrorCode::new("backend.file.empty");
/// 上传的文件类型不在允许范围内。
pub const FILE_TYPE_NOT_ALLOWED: ErrorCode = ErrorCode::new("backend.file.type_not_allowed");
/// 上传的文件大小超过允许上限。
pub const FILE_SIZE_EXCEEDED: ErrorCode = ErrorCode::new("backend.file.size_exceeded");
/// 请求触发服务器限流或短信发送频率限制。
pub const RATE_LIMITED: ErrorCode = ErrorCode::new("backend.server.rate_limited");
/// 请求的接口或资源在服务器上不存在（404）。
pub const NOT_FOUND: ErrorCode = ErrorCode::new("backend.server.not_found");
/// 其他未单独分类的服务器业务错误或 5xx 异常。
pub const SERVER_ERROR: ErrorCode = ErrorCode::new("backend.server.error");

/// 本 crate 声明的全部后端错误码列表，供 IPC 合同与双语翻译检查收集。
pub const ERROR_CODES: &[ErrorCode] = &[
    URL_INVALID,
    NETWORK_UNREACHABLE,
    NETWORK_TIMEOUT,
    PROTOCOL_INVALID,
    INVALID_CREDENTIALS,
    USER_DISABLED,
    ACCOUNT_LOCKED,
    CAPTCHA_REQUIRED,
    CAPTCHA_INCORRECT,
    CAPTCHA_EXPIRED,
    PASSWORD_INVALID,
    SMS_CODE_INVALID,
    SMS_CODE_EXPIRED,
    SMS_SCENE_NOT_ALLOWED,
    ORIGIN_DENIED,
    SESSION_EXPIRED,
    PERMISSION_DENIED,
    MEMBER_NOT_FOUND,
    MOBILE_NOT_BOUND,
    MOBILE_USED,
    FILE_EMPTY,
    FILE_TYPE_NOT_ALLOWED,
    FILE_SIZE_EXCEEDED,
    RATE_LIMITED,
    NOT_FOUND,
    SERVER_ERROR,
];

#[derive(Deserialize)]
pub(crate) struct ApiResponse {
    pub(crate) code: i64,
    pub(crate) data: serde_json::Value,
    pub(crate) message: String,
}

/// 判断后端业务错误码是否属于访问令牌过期或无效类错误（应触发自动续期）。
pub fn is_token_failure_code(code: i64) -> bool {
    matches!(
        code,
        401 | 1_004_001
            | 1_004_002
            | 1_004_003
            | 1_004_004
            | 1_004_006
            | 1_002_000_006
            | 1_002_000_009
            | 1_002_000_010
    )
}

pub(crate) fn map_business_error(code: i64) -> AppError {
    let error_code = match code {
        1_003_003_000 => INVALID_CREDENTIALS,
        1_003_003_001 | 1_004_005 => USER_DISABLED,
        1_003_003_003 => ACCOUNT_LOCKED,
        1_003_003_002 => CAPTCHA_REQUIRED,
        1_002_002 => CAPTCHA_INCORRECT,
        1_002_003..=1_002_005 => CAPTCHA_EXPIRED,
        1_002_003_013 | 1_002_003_014 | 1_002_003_015 | 1_002_003_017 | 1_002_003_018 => {
            PASSWORD_INVALID
        }
        1_002_014_000 | 1_002_014_002 | 1_002_014_003 | 1_002_014_006 | 1_003_003_007 => {
            SMS_CODE_INVALID
        }
        1_002_014_001 => SMS_CODE_EXPIRED,
        1_003_003_006 => SMS_SCENE_NOT_ALLOWED,
        1_003_001_000 => MEMBER_NOT_FOUND,
        1_003_001_001 => MOBILE_NOT_BOUND,
        1_003_001_002 | 1_003_003_005 => MOBILE_USED,
        1_001_003_002 => FILE_EMPTY,
        1_001_003_003 => FILE_TYPE_NOT_ALLOWED,
        1_001_003_004 => FILE_SIZE_EXCEEDED,
        1_004_008 => ORIGIN_DENIED,
        401 | 1_004_001 | 1_004_002 | 1_004_003 | 1_004_004 | 1_004_006 | 1_002_000_006
        | 1_002_000_009 | 1_002_000_010 => SESSION_EXPIRED,
        403 | 1_004_007 | 1_002_003_012 => PERMISSION_DENIED,
        404 | 1_002_008_010 | 1_002_008_020 => NOT_FOUND,
        429 | 1_002_014_004 | 1_002_014_005 | 1_008_021 => RATE_LIMITED,
        _ => SERVER_ERROR,
    };

    let mut error = AppError::new(error_code).with_param("serverCode", code.to_string());
    if code == 1_004_008 {
        error = error.with_param("origin", webview_origin());
    }
    error
}

/// 仅供 Rust 调用方判断是否允许沿用原请求重试。传输阶段标记不向 IPC 透传。
pub fn request_not_sent(error: &AppError) -> bool {
    error
        .params()
        .get("delivery")
        .is_some_and(|value| value == "notSent")
}

/// 原写已被鉴权拒绝，续期失败或重放未能建连，没有第二次提交。
pub fn request_auth_rejected(error: &AppError) -> bool {
    error
        .params()
        .get("delivery")
        .is_some_and(|value| value == "authRejected")
}

pub(crate) fn connect_failed(error: &AppError) -> bool {
    error
        .params()
        .get("transport")
        .is_some_and(|value| value == "connect")
}

pub(crate) fn map_transport_error(error: &reqwest::Error) -> AppError {
    if error.is_timeout() {
        AppError::new(NETWORK_TIMEOUT)
    } else {
        AppError::new(NETWORK_UNREACHABLE)
    }
}

pub(crate) fn map_http_status_error(status: StatusCode) -> AppError {
    match status {
        StatusCode::UNAUTHORIZED => AppError::new(SESSION_EXPIRED),
        StatusCode::FORBIDDEN => AppError::new(PERMISSION_DENIED),
        StatusCode::NOT_FOUND => AppError::new(NOT_FOUND),
        StatusCode::TOO_MANY_REQUESTS => AppError::new(RATE_LIMITED),
        code if code.is_server_error() => AppError::new(SERVER_ERROR),
        _ => AppError::new(PROTOCOL_INVALID),
    }
}
