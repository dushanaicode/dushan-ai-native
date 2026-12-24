//! 通用错误码、内部错误与 IPC 错误数据；错误码严格为三段，不依赖其他内核模块。

use std::{collections::BTreeMap, error::Error, fmt};

use serde::Serialize;
use ts_rs::TS;

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord)]
pub struct ErrorCode(&'static str);

impl ErrorCode {
    pub const fn new(value: &'static str) -> Self {
        assert!(is_valid_code(value), "错误码须为三段小写代码");
        Self(value)
    }

    pub const fn as_str(self) -> &'static str {
        self.0
    }
}

impl fmt::Display for ErrorCode {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str(self.0)
    }
}

/// 校验持久化或外部输入的安全错误码，不构造静态 ErrorCode。
pub const fn is_valid_code(value: &str) -> bool {
    let bytes = value.as_bytes();
    let mut index = 0;
    let mut separators = 0;
    let mut segment_length = 0;
    while index < bytes.len() {
        match bytes[index] {
            b'.' => {
                if segment_length == 0 {
                    return false;
                }
                separators += 1;
                segment_length = 0;
            }
            b'a'..=b'z' | b'0'..=b'9' | b'_' => segment_length += 1,
            _ => return false,
        }
        index += 1;
    }
    separators == 2 && segment_length > 0
}

pub const INTERNAL_UNEXPECTED: ErrorCode = ErrorCode::new("app.internal.unexpected");
pub const INPUT_INVALID: ErrorCode = ErrorCode::new("app.input.invalid");
pub const DATA_NOT_FOUND: ErrorCode = ErrorCode::new("app.data.not_found");
pub const DATA_VERSION_CONFLICT: ErrorCode = ErrorCode::new("app.data.version_conflict");
pub const PERMISSION_DENIED: ErrorCode = ErrorCode::new("app.permission.denied");
pub const MODULE_DISABLED: ErrorCode = ErrorCode::new("app.module.disabled");
pub const JOB_CANCELLED: ErrorCode = ErrorCode::new("app.job.cancelled");

#[derive(Debug, thiserror::Error)]
#[error("{code}")]
pub struct AppError {
    pub(crate) code: ErrorCode,
    pub(crate) params: BTreeMap<&'static str, String>,
    #[source]
    pub(crate) source: Option<Box<dyn Error + Send + Sync>>,
}

impl AppError {
    pub fn code(&self) -> ErrorCode {
        self.code
    }

    pub fn params(&self) -> &BTreeMap<&'static str, String> {
        &self.params
    }

    pub fn new(code: ErrorCode) -> Self {
        Self {
            code,
            params: BTreeMap::new(),
            source: None,
        }
    }

    pub fn with_param(mut self, key: &'static str, value: impl Into<String>) -> Self {
        self.params.insert(key, value.into());
        self
    }

    pub fn with_source(mut self, source: impl Error + Send + Sync + 'static) -> Self {
        self.source = Some(Box::new(source));
        self
    }
}

fn is_ascii_int(value: &str) -> bool {
    if value.is_empty() || value.len() > 24 {
        return false;
    }
    let digits = match value.strip_prefix('-') {
        Some(rest) => rest,
        None => value,
    };
    !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit())
}

fn is_safe_identifier(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 128
        && value.bytes().all(|byte| {
            byte.is_ascii_alphanumeric()
                || matches!(byte, b'.' | b'_' | b'-' | b':' | b'/' | b'[' | b']')
        })
}

fn is_safe_migrations(value: &str) -> bool {
    !value.is_empty() && value.len() <= 512 && value.split(", ").all(is_safe_identifier)
}

fn is_safe_origin(value: &str) -> bool {
    let rest = if let Some(rest) = value.strip_prefix("https://") {
        rest
    } else if let Some(rest) = value.strip_prefix("http://") {
        rest
    } else if let Some(rest) = value.strip_prefix("tauri://") {
        rest
    } else {
        return false;
    };
    !rest.is_empty()
        && value.len() <= 128
        && rest.bytes().all(|byte| {
            byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'-' | b':' | b'[' | b']')
        })
}

fn is_safe_column_label(value: &str) -> bool {
    value.chars().count() <= 128 && !value.chars().any(char::is_control)
}

fn is_allowed_param(code: ErrorCode, key: &'static str, value: &str, for_log: bool) -> bool {
    if code == INTERNAL_UNEXPECTED {
        return false;
    }
    if code.as_str().starts_with("backend.") {
        return match key {
            "serverCode" => is_ascii_int(value),
            "origin" => is_safe_origin(value),
            _ => false,
        };
    }
    match key {
        "serverCode" | "min" | "max" | "count" | "minutes" | "revision" | "row" => {
            is_ascii_int(value)
        }
        "path" | "permission" | "module" | "key" | "operation" | "compensation" | "channel" => {
            is_safe_identifier(value)
        }
        "migrations" => is_safe_migrations(value),
        "origin" => is_safe_origin(value),
        "column" => {
            if for_log {
                is_safe_identifier(value)
            } else {
                is_safe_column_label(value)
            }
        }
        _ => false,
    }
}

/// 投影受控 IPC/持久化错误参数；内部错误清空参数，上游与自由文本参数一律剔除。
pub(crate) fn safe_ipc_params(error: &AppError) -> BTreeMap<String, String> {
    error
        .params
        .iter()
        .filter(|(key, value)| is_allowed_param(error.code, key, value, false))
        .map(|(key, value)| ((*key).to_owned(), value.clone()))
        .collect()
}

/// 投影允许写入持久日志的错误参数，排除非受控标识符与外部自由文本。
pub(crate) fn safe_log_params(error: &AppError) -> BTreeMap<&'static str, String> {
    error
        .params
        .iter()
        .filter(|(key, value)| is_allowed_param(error.code, key, value, true))
        .map(|(key, value)| (*key, value.clone()))
        .collect()
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct IpcError {
    pub code: String,
    #[ts(type = "Record<string, string>")]
    pub params: BTreeMap<String, String>,
    pub trace_id: String,
}

#[cfg(test)]
mod tests {
    use super::*;

    const VALID: ErrorCode = ErrorCode::new("app.input.invalid_2");

    #[test]
    fn error_parameters_are_available_without_mutating_the_error() {
        let error = AppError::new(INPUT_INVALID).with_param("path", "ui.theme");
        assert_eq!(error.params()["path"], "ui.theme");
        assert_eq!(error.code(), INPUT_INVALID);
        assert!(AppError::new(INPUT_INVALID).params().is_empty());
    }

    #[test]
    fn error_code_accepts_three_nonempty_lowercase_segments() {
        assert_eq!(VALID.as_str(), "app.input.invalid_2");
        for code in ["a.b.c", "123._.z9", "module_name.domain.error_name"] {
            assert!(is_valid_code(code), "{code}");
        }
    }

    #[test]
    fn error_code_rejects_invalid_formats() {
        for code in [
            "",
            "a",
            "a.b",
            "exchange.invalid",
            "file.invalid",
            "a.b.c.d",
            ".a.b",
            "a..b",
            "a.b.",
            "A.b.c",
            "a.b.c-d",
            "a.b.中",
            "a.b.c ",
        ] {
            assert!(!is_valid_code(code), "{code}");
        }
    }
}
