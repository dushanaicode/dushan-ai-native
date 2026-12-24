use std::collections::HashMap;

use deskbase_backend::PROTOCOL_INVALID;
use deskbase_framework::error::AppError;
use jiff::Timestamp;
use reqwest::Url;
use serde::{Deserialize, Serialize};
use ts_rs::TS;

use crate::{
    GATEWAY_REJECTED, OPEN_FAILED, PayAttemptState, PayOrderState, PayProduct, PaySubmitInput,
    order::{nullable, utc, valid_id},
};

#[derive(Deserialize)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
enum Action {
    Qr,
    Url,
    Mock,
    None,
}

// 原始地址没有 Serialize/TS/Debug 实现。仅本地二维码载荷能进入 IPC。
#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub(super) struct Submit {
    order_id: String,
    attempt_id: String,
    product: PayProduct,
    state: PayOrderState,
    attempt_state: PayAttemptState,
    version: u32,
    expires_at: String,
    action: Action,
    #[serde(deserialize_with = "nullable")]
    payload: Option<String>,
}

#[derive(Serialize, TS)]
#[serde(tag = "action", rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PayAction {
    Qr { payload: String },
    Mock { payload: String },
    Url,
    None,
}

#[derive(Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct PaySubmitResult {
    pub attempt_id: String,
    pub version: u32,
    pub expires_at: String,
    #[serde(flatten)]
    pub action: PayAction,
}

impl Submit {
    pub(super) fn consume(
        self,
        input: &PaySubmitInput,
        open: impl FnOnce(&str) -> Result<bool, AppError>,
    ) -> Result<PaySubmitResult, AppError> {
        if self.order_id != input.order_id
            || self.product != input.product
            || !valid_id(&self.attempt_id)
            || self.version == 0
            || (!matches!(self.action, Action::None)
                && (self.state != PayOrderState::Open
                    || self.attempt_state != PayAttemptState::Waiting))
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        let expires = utc(&self.expires_at)?;
        let action = match (self.action, self.product, self.payload) {
            (Action::None, _, None) => PayAction::None,
            (Action::Qr, PayProduct::WxNative, Some(payload)) if !payload.trim().is_empty() => {
                PayAction::Qr { payload }
            }
            (Action::Mock, PayProduct::Mock, Some(payload))
                if payload == format!("mockpay:{}", self.attempt_id) =>
            {
                PayAction::Mock { payload }
            }
            (Action::Url, PayProduct::AliPc, Some(url)) => {
                if !valid_gateway(&url) {
                    return Err(AppError::new(GATEWAY_REJECTED));
                }
                if expires > Timestamp::now() && !open(&url)? {
                    return Err(AppError::new(OPEN_FAILED));
                }
                PayAction::Url
            }
            _ => return Err(AppError::new(PROTOCOL_INVALID)),
        };
        Ok(PaySubmitResult {
            attempt_id: self.attempt_id,
            version: self.version,
            expires_at: self.expires_at,
            action: if expires > Timestamp::now() {
                action
            } else {
                PayAction::None
            },
        })
    }
}

fn valid_gateway(raw: &str) -> bool {
    // 先核对原串，禁止解析器把显式默认端口、点段或混淆主机规范化成合法地址。
    let Some(query) = raw.strip_prefix("https://openapi.alipay.com/gateway.do?") else {
        return false;
    };
    if !raw.bytes().all(|byte| byte.is_ascii_graphic())
        || raw.contains('#')
        || query.split('&').any(|part| !part.contains('='))
    {
        return false;
    }
    let Ok(url) = Url::parse(raw) else {
        return false;
    };
    let mut params = HashMap::new();
    for (key, value) in url.query_pairs() {
        if key.is_empty()
            || key.contains(char::is_control)
            || value.contains(char::is_control)
            || key.contains('\u{fffd}')
            || value.contains('\u{fffd}')
            || matches!(key.as_ref(), "return_url" | "quit_url" | "redirect_url")
            || params.insert(key, value).is_some()
        {
            return false;
        }
    }
    params
        .get("method")
        .is_some_and(|v| v == "alipay.trade.page.pay")
        && params.get("sign_type").is_some_and(|v| v == "RSA2")
        && params.get("sign").is_some_and(|v| !v.trim().is_empty())
}
