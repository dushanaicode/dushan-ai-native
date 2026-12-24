//! 后端 HTTP 请求 `User-Agent` 构造；集中维护产品名、版本与平台信息。

const DEFAULT_PRODUCT_TOKEN: &str = "DeskBase";

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(target_os = "windows", target_arch = "x86_64"))]
pub const fn platform_comment() -> &'static str {
    "Windows NT 10.0; Win64; x64"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(target_os = "windows", target_arch = "aarch64"))]
pub const fn platform_comment() -> &'static str {
    "Windows NT 10.0; ARM64"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(target_os = "windows", target_arch = "x86"))]
pub const fn platform_comment() -> &'static str {
    "Windows NT 10.0; Win32"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(
    target_os = "windows",
    not(any(target_arch = "x86_64", target_arch = "aarch64", target_arch = "x86"))
))]
pub const fn platform_comment() -> &'static str {
    "Windows NT 10.0"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(target_os = "macos")]
pub const fn platform_comment() -> &'static str {
    "Macintosh; Intel Mac OS X"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(target_os = "ios")]
pub const fn platform_comment() -> &'static str {
    "iPhone; CPU iPhone OS like Mac OS X"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(target_os = "linux", target_arch = "x86_64"))]
pub const fn platform_comment() -> &'static str {
    "X11; Linux x86_64"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(target_os = "linux", target_arch = "aarch64"))]
pub const fn platform_comment() -> &'static str {
    "X11; Linux aarch64"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(all(
    target_os = "linux",
    not(any(target_arch = "x86_64", target_arch = "aarch64"))
))]
pub const fn platform_comment() -> &'static str {
    "X11; Linux"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(target_os = "android")]
pub const fn platform_comment() -> &'static str {
    "Linux; Android"
}

/// 返回当前编译平台对应的 `User-Agent` 系统说明，便于 ai-native 后端识别操作系统。
#[cfg(not(any(
    target_os = "windows",
    target_os = "macos",
    target_os = "ios",
    target_os = "linux",
    target_os = "android"
)))]
pub const fn platform_comment() -> &'static str {
    std::env::consts::OS
}

fn sanitize_token(raw: &str, fallback: &str) -> String {
    let token: String = raw
        .chars()
        .filter(|ch| {
            ch.is_ascii_alphanumeric()
                || matches!(
                    ch,
                    '!' | '#'
                        | '$'
                        | '%'
                        | '&'
                        | '\''
                        | '*'
                        | '+'
                        | '-'
                        | '.'
                        | '^'
                        | '_'
                        | '`'
                        | '|'
                        | '~'
                )
        })
        .collect();
    if token.is_empty() {
        fallback.to_owned()
    } else {
        token
    }
}

/// 按产品名、版本与指定平台说明拼接标准 `User-Agent` 头值。
pub fn build_user_agent_with_platform(product_name: &str, version: &str, platform: &str) -> String {
    let product = sanitize_token(product_name, DEFAULT_PRODUCT_TOKEN);
    let version = sanitize_token(version, env!("CARGO_PKG_VERSION"));
    format!("{product}/{version} ({platform})")
}

/// 按产品名、版本与当前编译平台拼接标准 `User-Agent` 头值。
pub fn build_user_agent(product_name: &str, version: &str) -> String {
    build_user_agent_with_platform(product_name, version, platform_comment())
}

/// 返回后端客户端默认使用的 `User-Agent` 头值。
pub fn default_user_agent() -> String {
    build_user_agent(DEFAULT_PRODUCT_TOKEN, env!("CARGO_PKG_VERSION"))
}
