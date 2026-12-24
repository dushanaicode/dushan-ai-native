//! 后端服务地址校验与规范化。

use std::net::{Ipv4Addr, Ipv6Addr};

use deskbase_framework::error::AppError;

use crate::error::URL_INVALID;

/// 规范化后后端服务根地址允许的最大字符数。
pub const MAX_SERVER_URL_CHARS: usize = 512;

/// 经过校验和规范化的后端服务根地址（不含尾部 `/` 和 `/app-api` 后缀）。
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ServerUrl(String);

impl ServerUrl {
    /// 校验并规范化后端服务地址。
    ///
    /// 仅接受无账号、查询串和片段的地址；非回环主机必须使用 `https://`，
    /// 仅本机回环地址（`localhost`、`127.0.0.0/8`、`[::1]`）允许使用 `http://`，
    /// 且规范化后的地址长度不得超过 [`MAX_SERVER_URL_CHARS`]。
    ///
    /// 地址格式或安全约束不满足时返回 [`URL_INVALID`]。
    pub fn parse(raw: &str) -> Result<Self, AppError> {
        let trimmed = raw.trim();
        if trimmed.is_empty()
            || trimmed
                .chars()
                .any(|ch| ch.is_whitespace() || ch.is_control())
            || trimmed.contains(['@', '?', '#', '\\'])
        {
            return Err(AppError::new(URL_INVALID));
        }

        let has_valid_scheme = trimmed
            .get(..7)
            .is_some_and(|prefix| prefix.eq_ignore_ascii_case("http://"))
            || trimmed
                .get(..8)
                .is_some_and(|prefix| prefix.eq_ignore_ascii_case("https://"));
        if !has_valid_scheme {
            return Err(AppError::new(URL_INVALID));
        }

        let parsed = reqwest::Url::parse(trimmed).map_err(|_| AppError::new(URL_INVALID))?;
        if !matches!(parsed.scheme(), "http" | "https")
            || parsed.cannot_be_a_base()
            || parsed.host_str().is_none_or(str::is_empty)
            || !parsed.username().is_empty()
            || parsed.password().is_some()
            || parsed.query().is_some()
            || parsed.fragment().is_some()
        {
            return Err(AppError::new(URL_INVALID));
        }
        if parsed.scheme() == "http" && !is_loopback_host(&parsed) {
            return Err(AppError::new(URL_INVALID));
        }

        let raw_path = parsed.path();
        let Some(origin) = parsed.as_str().strip_suffix(raw_path) else {
            return Err(AppError::new(URL_INVALID));
        };
        let mut normalized_path = raw_path.trim_end_matches('/');
        if normalized_path == "/app-api" {
            normalized_path = "";
        }

        let normalized = format!("{origin}{normalized_path}");
        if normalized.chars().count() > MAX_SERVER_URL_CHARS {
            return Err(AppError::new(URL_INVALID));
        }
        Ok(Self(normalized))
    }

    /// 返回规范化后的服务根地址字符串。
    pub fn as_str(&self) -> &str {
        &self.0
    }

    /// 将相对接口路径拼接到 `{server_url}/app-api` 之下，生成完整请求地址。
    pub fn app_api_url(&self, path: &str) -> String {
        if path.is_empty() {
            format!("{}/app-api", self.0)
        } else if path.starts_with('/') {
            format!("{}/app-api{path}", self.0)
        } else {
            format!("{}/app-api/{path}", self.0)
        }
    }
}

fn is_loopback_host(url: &reqwest::Url) -> bool {
    let Some(host) = url.host_str() else {
        return false;
    };
    if host.eq_ignore_ascii_case("localhost") {
        return true;
    }
    if let Some(ipv6) = host.strip_prefix('[').and_then(|s| s.strip_suffix(']')) {
        return ipv6
            .parse::<Ipv6Addr>()
            .is_ok_and(|addr| addr.is_loopback());
    }
    host.parse::<Ipv4Addr>()
        .is_ok_and(|addr| addr.is_loopback())
}
