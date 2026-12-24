//! 站内信模块的输入输出 DTO 与远端响应报文定义。

use serde::{Deserialize, Serialize};
use ts_rs::TS;

/// 站内信分页查询参数。
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct InboxListInput {
    pub page: u32,
    pub page_size: u32,
    #[serde(default)]
    #[ts(optional)]
    pub read_status: Option<bool>,
    #[serde(default)]
    #[ts(optional)]
    pub notice_title: Option<String>,
}

/// 单条站内信主键输入。
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct InboxIdInput {
    pub id: String,
}

/// 批量标记已读输入。
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct InboxReadInput {
    pub session_id: String,
    pub ids: Vec<String>,
}

/// 全部标记已读输入。
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct InboxMarkAllReadInput {
    pub session_id: String,
}

/// 新站内信桌面通知触发参数。
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct InboxNotifyInput {
    pub added_count: u32,
    pub unread_count: u32,
}

/// 站内信发送人信息（对应后端 `AppNoticePublisherInfoVO`，仅含昵称与头像）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct InboxPublisherInfo {
    #[serde(default)]
    pub nickname: Option<String>,
    #[serde(default)]
    pub avatar: Option<String>,
}

/// 站内信条目数据（对应后端 `AppNoticeMessageRespVO`）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct InboxMessage {
    pub id: String,
    pub user_id: String,
    pub user_type: i32,
    pub notice_id: String,
    pub notice_title: String,
    #[serde(default)]
    pub notice_content: Option<String>,
    pub notice_type: i32,
    pub read_status: bool,
    #[serde(default)]
    pub read_time: Option<String>,
    pub create_time: String,
    #[serde(default)]
    pub publisher_info: Option<InboxPublisherInfo>,
}

/// 站内信分页结果；总数在 TypeScript 中导出为 number 以匹配 JSON 数值。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct InboxPage {
    pub items: Vec<InboxMessage>,
    #[ts(type = "number")]
    pub total: u64,
    pub page: u32,
    pub page_size: u32,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct RemoteInboxPage {
    pub(crate) items: Vec<InboxMessage>,
    pub(crate) total: u64,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct RemoteMarkReadBody<'a> {
    pub(crate) ids: &'a [String],
}

pub(crate) fn is_valid_server_datetime(raw: &str) -> bool {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return false;
    }
    if trimmed.len() == 13 && trimmed.bytes().all(|byte| byte.is_ascii_digit()) {
        return true;
    }
    let bytes = trimmed.as_bytes();
    if bytes.len() < 16 {
        return false;
    }
    let Some(year) = parse_ascii_u32(&bytes[0..4]) else {
        return false;
    };
    if bytes[4] != b'-' {
        return false;
    }
    let Some(month) = parse_ascii_u32(&bytes[5..7]) else {
        return false;
    };
    if bytes[7] != b'-' {
        return false;
    }
    let Some(day) = parse_ascii_u32(&bytes[8..10]) else {
        return false;
    };
    if !is_valid_calendar_date(year, month, day) {
        return false;
    }
    if !matches!(bytes[10], b'T' | b' ') {
        return false;
    }
    let Some(hour) = parse_ascii_u32(&bytes[11..13]) else {
        return false;
    };
    if bytes[13] != b':' {
        return false;
    }
    let Some(minute) = parse_ascii_u32(&bytes[14..16]) else {
        return false;
    };
    if hour > 23 || minute > 59 {
        return false;
    }
    let mut rest = &bytes[16..];
    if let Some(after_colon) = rest.strip_prefix(b":") {
        if after_colon.len() < 2 {
            return false;
        }
        let Some(second) = parse_ascii_u32(&after_colon[0..2]) else {
            return false;
        };
        if second > 59 {
            return false;
        }
        rest = &after_colon[2..];
        if let Some(after_dot) = rest.strip_prefix(b".") {
            let frac_len = after_dot
                .iter()
                .take_while(|byte| byte.is_ascii_digit())
                .count();
            if frac_len == 0 {
                return false;
            }
            rest = &after_dot[frac_len..];
        }
    }
    match rest {
        b"" | b"Z" | b"z" => true,
        [b'+' | b'-', h1, h2, m1, m2] => {
            matches!(parse_ascii_u32(&[*h1, *h2]), Some(h) if h <= 23)
                && matches!(parse_ascii_u32(&[*m1, *m2]), Some(m) if m <= 59)
        }
        [b'+' | b'-', h1, h2, b':', m1, m2] => {
            matches!(parse_ascii_u32(&[*h1, *h2]), Some(h) if h <= 23)
                && matches!(parse_ascii_u32(&[*m1, *m2]), Some(m) if m <= 59)
        }
        _ => false,
    }
}

fn parse_ascii_u32(slice: &[u8]) -> Option<u32> {
    if slice.is_empty() {
        return None;
    }
    let mut value = 0_u32;
    for &byte in slice {
        if !byte.is_ascii_digit() {
            return None;
        }
        value = value.checked_mul(10)?.checked_add(u32::from(byte - b'0'))?;
    }
    Some(value)
}

fn is_valid_calendar_date(year: u32, month: u32, day: u32) -> bool {
    let max_day = match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            let leap =
                (year.is_multiple_of(4) && !year.is_multiple_of(100)) || year.is_multiple_of(400);
            if leap { 29 } else { 28 }
        }
        _ => return false,
    };
    (1..=max_day).contains(&day)
}
