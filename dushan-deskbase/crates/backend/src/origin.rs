//! DeskBase 网页视图来源声明；刷新令牌与登出请求发送此 Origin。

/// 如实声明 DeskBase 网页视图来源；管理员需在 ai-native 的 `system.allowed_origins` 中放行。
#[cfg(any(target_os = "macos", target_os = "ios"))]
pub const WEBVIEW_ORIGIN: &str = "tauri://localhost";

/// 如实声明 DeskBase 网页视图来源；管理员需在 ai-native 的 `system.allowed_origins` 中放行。
#[cfg(not(any(target_os = "macos", target_os = "ios")))]
pub const WEBVIEW_ORIGIN: &str = "http://tauri.localhost";

/// 返回当前平台对应的 DeskBase 网页视图来源（`Origin`）字符串。
pub const fn webview_origin() -> &'static str {
    WEBVIEW_ORIGIN
}
