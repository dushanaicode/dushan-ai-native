//! 刷新令牌 Set-Cookie 提取、凭据键派生与凭据库编解码。

use std::fmt;

use deskbase_framework::error::AppError;
use reqwest::header::{HeaderMap, HeaderValue, SET_COOKIE};
use secrecy::{ExposeSecret, SecretString};
use serde::Deserialize;
use sha2::{Digest, Sha256};

use crate::{error::SESSION_EXPIRED, url::ServerUrl};

/// 会员刷新令牌 Cookie 约定的 `Path` 前缀，用于从响应头筛选刷新令牌。
pub const REFRESH_COOKIE_PATH: &str = "/app-api/member/auth";

/// 从后端登录或续期响应中提取出的刷新令牌 Cookie。
pub struct RefreshCookie {
    /// Cookie 名称。
    pub name: String,
    /// 刷新令牌原文，按机密字符串保存在内存中。
    pub value: SecretString,
}

/// 刷新令牌绑定的归属元信息（规范化服务地址、登录手机号与远端会员主体编号）。
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct RefreshCookieOwner {
    pub(crate) server_url: String,
    pub(crate) mobile: String,
    pub(crate) user_id: String,
}

/// 凭据库中解码出的刷新令牌及其归属元信息。
#[derive(Debug)]
pub(crate) struct StoredRefreshCookie {
    pub(crate) cookie: RefreshCookie,
    pub(crate) owner: RefreshCookieOwner,
}

impl fmt::Debug for RefreshCookie {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("RefreshCookie")
            .field("name", &self.name)
            .finish_non_exhaustive()
    }
}

/// 从 HTTP 响应头的 `Set-Cookie` 中提取路径匹配 [`REFRESH_COOKIE_PATH`] 且未过期的刷新令牌。
///
/// 响应未携带合法刷新 Cookie 时返回 `None`。
pub fn extract_refresh_cookie(headers: &HeaderMap) -> Option<RefreshCookie> {
    let mut found = None;
    for header in headers.get_all(SET_COOKIE) {
        let Ok(raw) = header.to_str() else {
            continue;
        };
        let mut segments = raw.split(';');
        let Some(pair) = segments.next() else {
            continue;
        };
        let Some((raw_name, raw_value)) = pair.split_once('=') else {
            continue;
        };
        let name = raw_name.trim();
        let value = raw_value.trim();
        if !is_valid_cookie_part(name) || !is_valid_cookie_part(value) {
            continue;
        }

        let mut matched_path = false;
        let mut expired = false;
        for attribute in segments {
            let attribute = attribute.trim();
            if attribute.is_empty() {
                continue;
            }
            let Some((attr_name, attr_value)) = attribute.split_once('=') else {
                continue;
            };
            let attr_name = attr_name.trim();
            let attr_value = strip_optional_quotes(attr_value.trim());
            if attr_name.eq_ignore_ascii_case("path") {
                let normalized = if attr_value == "/" {
                    "/"
                } else {
                    attr_value.trim_end_matches('/')
                };
                matched_path = normalized == REFRESH_COOKIE_PATH;
            } else if attr_name.eq_ignore_ascii_case("max-age")
                && attr_value.parse::<i64>().is_ok_and(|seconds| seconds <= 0)
            {
                expired = true;
            }
        }

        if matched_path && !expired {
            found = Some(RefreshCookie {
                name: name.to_owned(),
                value: SecretString::from(value.to_owned()),
            });
        }
    }
    found
}

/// 按规范化的服务根地址与登录手机号派生本机凭据库中的刷新令牌存储键。
pub fn refresh_secret_key(server_url: &str, mobile: &str) -> String {
    let payload = format!("{server_url}\0{mobile}");
    let digest = Sha256::digest(payload.as_bytes());
    format!("backend.refresh.{digest:x}")
}

pub(crate) fn encode_cookie(
    cookie: &RefreshCookie,
    owner: &RefreshCookieOwner,
) -> Result<SecretString, AppError> {
    let value = cookie.value.expose_secret();
    if !is_valid_cookie_part(&cookie.name) || !is_valid_cookie_part(value) || !is_valid_owner(owner)
    {
        return Err(AppError::new(SESSION_EXPIRED));
    }
    serde_json::to_string(&serde_json::json!({
        "name": cookie.name,
        "value": value,
        "serverUrl": owner.server_url,
        "mobile": owner.mobile,
        "userId": owner.user_id,
    }))
    .map(SecretString::from)
    .map_err(|_| AppError::new(SESSION_EXPIRED))
}

pub(crate) fn decode_cookie(secret: &SecretString) -> Result<StoredRefreshCookie, AppError> {
    #[derive(Deserialize)]
    #[serde(rename_all = "camelCase", deny_unknown_fields)]
    struct StoredCookie {
        name: String,
        value: String,
        server_url: String,
        mobile: String,
        user_id: String,
    }

    let stored: StoredCookie =
        serde_json::from_str(secret.expose_secret()).map_err(|_| AppError::new(SESSION_EXPIRED))?;
    let owner = RefreshCookieOwner {
        server_url: stored.server_url,
        mobile: stored.mobile,
        user_id: stored.user_id,
    };
    if !is_valid_cookie_part(&stored.name)
        || !is_valid_cookie_part(&stored.value)
        || !is_valid_owner(&owner)
    {
        return Err(AppError::new(SESSION_EXPIRED));
    }
    Ok(StoredRefreshCookie {
        cookie: RefreshCookie {
            name: stored.name,
            value: SecretString::from(stored.value),
        },
        owner,
    })
}

fn is_valid_owner(owner: &RefreshCookieOwner) -> bool {
    let Ok(parsed_url) = ServerUrl::parse(&owner.server_url) else {
        return false;
    };
    parsed_url.as_str() == owner.server_url
        && is_valid_owner_field(&owner.mobile)
        && is_valid_owner_field(&owner.user_id)
}

fn is_valid_owner_field(value: &str) -> bool {
    !value.is_empty() && value.trim() == value && !value.chars().any(char::is_control)
}

pub(crate) fn cookie_header_value(cookie: &RefreshCookie) -> Result<HeaderValue, AppError> {
    let raw = format!("{}={}", cookie.name, cookie.value.expose_secret());
    HeaderValue::from_str(&raw).map_err(|_| AppError::new(SESSION_EXPIRED))
}

fn strip_optional_quotes(value: &str) -> &str {
    value
        .strip_prefix('"')
        .and_then(|rest| rest.strip_suffix('"'))
        .map_or(value, str::trim)
}

fn is_valid_cookie_part(part: &str) -> bool {
    !part.is_empty() && !part.chars().any(|ch| ch.is_control() || ch == ';')
}
