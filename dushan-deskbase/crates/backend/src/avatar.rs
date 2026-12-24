//! 头像安全拉取、本地图片校验与白名单 `data:` URL 编码（满足 WebView `img-src 'self' data:` CSP）。

use std::{
    error::Error as StdError,
    io,
    net::{IpAddr, Ipv4Addr, Ipv6Addr, SocketAddr, ToSocketAddrs},
    sync::Arc,
};

use base64::{Engine as _, engine::general_purpose::STANDARD};
use deskbase_framework::error::AppError;
use reqwest::{
    Url,
    dns::{Addrs, Name, Resolve, Resolving},
    header::CONTENT_TYPE,
};

use crate::{FILE_EMPTY, FILE_SIZE_EXCEEDED, FILE_TYPE_NOT_ALLOWED, ServerUrl};

/// 会员头像允许的最大字节数（2 MiB）。
pub const MAX_AVATAR_BYTES: usize = 2 * 1024 * 1024;
const MAX_AVATAR_BASE64_LEN: usize = MAX_AVATAR_BYTES.div_ceil(3) * 4 + 64;

/// 上传前本机校验头像字节的非空、大小上限（≤ 2 MiB）及图片魔数白名单，返回检测出的 MIME 类型。
pub fn validate_avatar_bytes(bytes: &[u8]) -> Result<&'static str, AppError> {
    if bytes.is_empty() {
        return Err(AppError::new(FILE_EMPTY));
    }
    if bytes.len() > MAX_AVATAR_BYTES {
        return Err(AppError::new(FILE_SIZE_EXCEEDED));
    }
    detect_image_mime(bytes).ok_or_else(|| AppError::new(FILE_TYPE_NOT_ALLOWED))
}

/// 按白名单图片 MIME 类型返回默认上传文件名。
pub fn default_avatar_filename(mime: &str) -> &'static str {
    match mime {
        "image/png" => "avatar.png",
        "image/jpeg" => "avatar.jpg",
        "image/gif" => "avatar.gif",
        "image/webp" => "avatar.webp",
        _ => "avatar.bin",
    }
}

enum AvatarSource {
    InlineData(String),
    SameOriginUrl(Url),
    CrossOriginUrl(Url),
}

struct PublicUnicastResolver;

impl Resolve for PublicUnicastResolver {
    fn resolve(&self, name: Name) -> Resolving {
        let host = name.as_str().to_owned();
        Box::pin(async move {
            let resolved = tokio::task::spawn_blocking(move || {
                (host.as_str(), 0u16)
                    .to_socket_addrs()
                    .map(|iter| iter.collect::<Vec<_>>())
            })
            .await
            .map_err(|error| Box::new(error) as Box<dyn StdError + Send + Sync>)?
            .map_err(|error| Box::new(error) as Box<dyn StdError + Send + Sync>)?;

            let allowed = filter_public_unicast_addrs(resolved);
            if allowed.is_empty() {
                return Err(Box::new(io::Error::new(
                    io::ErrorKind::PermissionDenied,
                    "no public unicast address resolved",
                )) as Box<dyn StdError + Send + Sync>);
            }
            let addrs: Addrs = Box::new(allowed.into_iter());
            Ok(addrs)
        })
    }
}

pub(crate) fn public_unicast_dns_resolver() -> Arc<dyn Resolve> {
    Arc::new(PublicUnicastResolver)
}

pub(crate) fn filter_public_unicast_addrs(
    addrs: impl IntoIterator<Item = SocketAddr>,
) -> Vec<SocketAddr> {
    addrs
        .into_iter()
        .filter(|addr| is_public_unicast_ip(addr.ip()))
        .collect()
}

pub(crate) fn is_public_unicast_ip(ip: IpAddr) -> bool {
    match ip {
        IpAddr::V4(v4) => is_public_unicast_v4(v4),
        IpAddr::V6(v6) => {
            if let Some(v4) = v6.to_ipv4_mapped() {
                return is_public_unicast_v4(v4);
            }
            is_public_unicast_v6(v6)
        }
    }
}

fn is_public_unicast_v4(ip: Ipv4Addr) -> bool {
    if ip.is_loopback()
        || ip.is_private()
        || ip.is_link_local()
        || ip.is_unspecified()
        || ip.is_multicast()
        || ip.is_broadcast()
        || ip.is_documentation()
    {
        return false;
    }
    let [a, b, c, _] = ip.octets();
    let is_this_network = a == 0;
    let is_cgnat = a == 100 && (b & 0b1100_0000) == 64;
    let is_ietf_protocol = a == 192 && b == 0 && c == 0;
    let is_benchmarking = a == 198 && (b & 0b1111_1110) == 18;
    let is_reserved = a >= 240;
    !(is_this_network || is_cgnat || is_ietf_protocol || is_benchmarking || is_reserved)
}

fn is_public_unicast_v6(ip: Ipv6Addr) -> bool {
    if ip.is_loopback()
        || ip.is_unspecified()
        || ip.is_multicast()
        || ip.is_unique_local()
        || ip.is_unicast_link_local()
    {
        return false;
    }
    let segs = ip.segments();
    let is_global_unicast = (segs[0] & 0xe000) == 0x2000;
    let is_documentation =
        (segs[0] == 0x2001 && segs[1] == 0x0db8) || (segs[0] == 0x3fff && (segs[1] & 0xf000) == 0);
    let is_benchmarking = segs[0] == 0x2001 && segs[1] == 0x0002 && segs[2] == 0;
    is_global_unicast && !is_documentation && !is_benchmarking
}

pub(crate) async fn fetch_avatar_data_url(
    same_origin_client: &reqwest::Client,
    cross_origin_client: &reqwest::Client,
    raw_avatar: Option<&str>,
    server_url: &ServerUrl,
) -> Option<String> {
    let trimmed = raw_avatar
        .map(str::trim)
        .filter(|value| !value.is_empty())?;
    match resolve_source(trimmed, server_url)? {
        AvatarSource::InlineData(data_url) => Some(data_url),
        AvatarSource::SameOriginUrl(url) => download_and_encode(same_origin_client, url).await,
        AvatarSource::CrossOriginUrl(url) => download_and_encode(cross_origin_client, url).await,
    }
}

fn resolve_source(trimmed: &str, server_url: &ServerUrl) -> Option<AvatarSource> {
    if has_ascii_prefix(trimmed, "data:") {
        return validate_inline_data_url(trimmed).map(AvatarSource::InlineData);
    }

    let base = server_url.as_str();
    let server_origin = parse_http_url(base)?;

    if has_ascii_prefix(trimmed, "http://") || has_ascii_prefix(trimmed, "https://") {
        let url = parse_http_url(trimmed)?;
        if server_origin.scheme() == "https" && url.scheme() != "https" {
            tracing::warn!(reason = "scheme_downgrade", "avatar fetch skipped");
            return None;
        }
        if is_same_origin(&url, &server_origin) {
            return Some(AvatarSource::SameOriginUrl(url));
        }
        if let Some(ip) = parse_host_ip(&url)
            && !is_public_unicast_ip(ip)
        {
            tracing::warn!(reason = "disallowed_ip", "avatar fetch skipped");
            return None;
        }
        return Some(AvatarSource::CrossOriginUrl(url));
    }

    if trimmed.starts_with('/') && !trimmed.starts_with("//") {
        let joined = format!("{}{}", base.trim_end_matches('/'), trimmed);
        let url = parse_http_url(&joined)?;
        if !is_same_origin(&url, &server_origin) {
            tracing::warn!(reason = "origin_mismatch", "avatar fetch skipped");
            return None;
        }
        return Some(AvatarSource::SameOriginUrl(url));
    }

    tracing::warn!(reason = "unsupported_scheme", "avatar fetch skipped");
    None
}

fn parse_http_url(raw: &str) -> Option<Url> {
    if raw.chars().any(char::is_control) {
        tracing::warn!(reason = "invalid_url", "avatar fetch skipped");
        return None;
    }
    if let Some((_, rest)) = raw.split_once("://")
        && rest
            .split(['/', '\\', '?', '#'])
            .next()
            .is_some_and(|authority| authority.contains('@'))
    {
        tracing::warn!(reason = "credentials_in_url", "avatar fetch skipped");
        return None;
    }
    let Ok(url) = Url::parse(raw) else {
        tracing::warn!(reason = "invalid_url", "avatar fetch skipped");
        return None;
    };
    if !matches!(url.scheme(), "http" | "https")
        || url.cannot_be_a_base()
        || url.host_str().is_none_or(str::is_empty)
    {
        tracing::warn!(reason = "unsupported_scheme", "avatar fetch skipped");
        return None;
    }
    if !url.username().is_empty() || url.password().is_some() {
        tracing::warn!(reason = "credentials_in_url", "avatar fetch skipped");
        return None;
    }
    Some(url)
}

fn is_same_origin(avatar_url: &Url, server_url: &Url) -> bool {
    avatar_url.scheme() == server_url.scheme()
        && avatar_url.host() == server_url.host()
        && avatar_url.port_or_known_default() == server_url.port_or_known_default()
        && avatar_url.host().is_some()
        && avatar_url.port_or_known_default().is_some()
}

fn parse_host_ip(url: &Url) -> Option<IpAddr> {
    let host = url.host_str()?;
    if let Some(ipv6) = host.strip_prefix('[').and_then(|s| s.strip_suffix(']')) {
        ipv6.parse::<Ipv6Addr>().ok().map(IpAddr::V6)
    } else {
        host.parse::<Ipv4Addr>().ok().map(IpAddr::V4)
    }
}

fn validate_inline_data_url(raw: &str) -> Option<String> {
    let Some((header, payload)) = raw.split_once(',') else {
        tracing::warn!(reason = "invalid_data_url", "avatar inline data rejected");
        return None;
    };
    let Some(mime) = parse_inline_mime(header) else {
        tracing::warn!(
            reason = "unsupported_content_type",
            "avatar inline data rejected"
        );
        return None;
    };
    let encoded = payload.trim();
    if encoded.is_empty() || encoded.len() > MAX_AVATAR_BASE64_LEN {
        tracing::warn!(reason = "size_limit", "avatar inline data rejected");
        return None;
    }
    let Ok(bytes) = STANDARD.decode(encoded) else {
        tracing::warn!(reason = "invalid_base64", "avatar inline data rejected");
        return None;
    };
    if bytes.is_empty() || bytes.len() > MAX_AVATAR_BYTES {
        tracing::warn!(reason = "size_limit", "avatar inline data rejected");
        return None;
    }
    if detect_image_mime(&bytes) != Some(mime) {
        tracing::warn!(reason = "magic_mismatch", "avatar inline data rejected");
        return None;
    }
    Some(encode_data_url(mime, &bytes))
}

async fn download_and_encode(client: &reqwest::Client, url: Url) -> Option<String> {
    let mut response = match client.get(url).send().await {
        Ok(response) => response,
        Err(_) => {
            tracing::warn!(reason = "request_failed", "avatar fetch failed");
            return None;
        }
    };

    let status = response.status();
    if !status.is_success() {
        tracing::warn!(
            reason = "http_status",
            status = status.as_u16(),
            "avatar fetch rejected"
        );
        return None;
    }

    let Some(header_mime) = response
        .headers()
        .get(CONTENT_TYPE)
        .and_then(|value| value.to_str().ok())
        .and_then(parse_content_type_mime)
    else {
        tracing::warn!(reason = "unsupported_content_type", "avatar fetch rejected");
        return None;
    };

    if response
        .content_length()
        .is_some_and(|length| length > MAX_AVATAR_BYTES as u64)
    {
        tracing::warn!(reason = "size_limit", "avatar fetch rejected");
        return None;
    }

    let mut bytes = Vec::new();
    loop {
        match response.chunk().await {
            Ok(Some(chunk)) => {
                if bytes.len().saturating_add(chunk.len()) > MAX_AVATAR_BYTES {
                    tracing::warn!(reason = "size_limit", "avatar fetch rejected");
                    return None;
                }
                bytes.extend_from_slice(&chunk);
            }
            Ok(None) => break,
            Err(_) => {
                tracing::warn!(reason = "read_failed", "avatar fetch failed");
                return None;
            }
        }
    }

    if bytes.is_empty() || detect_image_mime(&bytes) != Some(header_mime) {
        tracing::warn!(reason = "magic_mismatch", "avatar fetch rejected");
        return None;
    }

    Some(encode_data_url(header_mime, &bytes))
}

fn has_ascii_prefix(value: &str, prefix: &str) -> bool {
    value
        .get(..prefix.len())
        .is_some_and(|head| head.eq_ignore_ascii_case(prefix))
}

fn parse_inline_mime(header: &str) -> Option<&'static str> {
    let normalized = header.trim().to_ascii_lowercase();
    match normalized.as_str() {
        "data:image/png;base64" => Some("image/png"),
        "data:image/jpeg;base64" => Some("image/jpeg"),
        "data:image/webp;base64" => Some("image/webp"),
        "data:image/gif;base64" => Some("image/gif"),
        _ => None,
    }
}

fn parse_content_type_mime(raw: &str) -> Option<&'static str> {
    let media_type = raw.split(';').next()?.trim().to_ascii_lowercase();
    match media_type.as_str() {
        "image/png" => Some("image/png"),
        "image/jpeg" => Some("image/jpeg"),
        "image/webp" => Some("image/webp"),
        "image/gif" => Some("image/gif"),
        _ => None,
    }
}

fn detect_image_mime(bytes: &[u8]) -> Option<&'static str> {
    if bytes.starts_with(&[0x89, b'P', b'N', b'G', 0x0D, 0x0A, 0x1A, 0x0A]) {
        return Some("image/png");
    }
    if bytes.starts_with(&[0xFF, 0xD8, 0xFF]) {
        return Some("image/jpeg");
    }
    if bytes.starts_with(b"GIF87a") || bytes.starts_with(b"GIF89a") {
        return Some("image/gif");
    }
    if bytes.starts_with(b"RIFF") && bytes.get(8..12) == Some(b"WEBP".as_slice()) {
        return Some("image/webp");
    }
    None
}

fn encode_data_url(mime: &str, bytes: &[u8]) -> String {
    format!("data:{mime};base64,{}", STANDARD.encode(bytes))
}
