use deskbase_backend::PROTOCOL_INVALID;
use deskbase_framework::error::AppError;
use jiff::Timestamp;
use serde::{Deserialize, Deserializer, Serialize};
use ts_rs::TS;

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PayPageInput {
    pub session_id: String,
    pub page: u32,
    pub page_size: u32,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PayGetInput {
    pub session_id: String,
    pub id: String,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PayVersionInput {
    #[serde(skip_serializing)]
    pub session_id: String,
    pub id: String,
    pub version: u32,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct PaySubmitInput {
    pub session_id: String,
    pub order_id: String,
    pub product: PayProduct,
    pub version: u32,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PayProduct {
    WxNative,
    AliPc,
    Mock,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PayOrderState {
    Open,
    Closing,
    Paid,
    Closed,
    Refunding,
    Refunded,
}

#[derive(Clone, Copy, PartialEq, Eq, Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum PayAttemptState {
    Prepared,
    Sending,
    Waiting,
    Closing,
    Unknown,
    Paid,
    Closed,
    Failed,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct PayPageResult {
    pub items: Vec<PayOrder>,
    pub total: u32,
}

// 契约中的可空键必须显式出现，遗漏字段不能当作 null。
pub(super) fn nullable<'de, D: Deserializer<'de>, T: Deserialize<'de>>(
    deserializer: D,
) -> Result<Option<T>, D::Error> {
    Option::deserialize(deserializer)
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct PayOrder {
    pub id: String,
    pub subject: String,
    #[ts(type = "number")]
    pub amount_fen: u64,
    pub currency: String,
    pub state: PayOrderState,
    pub expires_at: String,
    #[serde(deserialize_with = "nullable")]
    pub paid_at: Option<String>,
    pub version: u32,
    pub products: Vec<PayProduct>,
    #[serde(deserialize_with = "nullable")]
    pub attempt_id: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub attempt_state: Option<PayAttemptState>,
    #[serde(deserialize_with = "nullable")]
    pub product: Option<PayProduct>,
    pub can_submit: bool,
    pub can_close: bool,
    pub review_required: bool,
    #[serde(deserialize_with = "nullable")]
    pub refund_id: Option<String>,
}

pub(super) fn valid_id(value: &str) -> bool {
    matches!(value.as_bytes().first(), Some(b'1'..=b'9')) && value.parse::<i64>().is_ok()
}

pub(super) fn utc(value: &str) -> Result<Timestamp, AppError> {
    format!("{value}Z")
        .parse()
        .map_err(|_| AppError::new(PROTOCOL_INVALID))
}

impl PayOrder {
    pub(super) fn validate(&self, expected_id: &str) -> Result<(), AppError> {
        use PayOrderState::{Open, Paid, Refunded, Refunding};

        let active = matches!(
            self.attempt_state,
            Some(
                PayAttemptState::Prepared
                    | PayAttemptState::Sending
                    | PayAttemptState::Waiting
                    | PayAttemptState::Closing
                    | PayAttemptState::Unknown
            )
        );
        if self.id != expected_id
            || !valid_id(&self.id)
            || !(1..=127).contains(&self.subject.trim().chars().count())
            || !(1..=9_999_999_999).contains(&self.amount_fen)
            || self.currency != "CNY"
            || self.version == 0
            || self.attempt_id.is_some() != self.attempt_state.is_some()
            || self.attempt_id.is_some() != self.product.is_some()
            || self.attempt_id.as_deref().is_some_and(|id| !valid_id(id))
            || self.refund_id.as_deref().is_some_and(|id| !valid_id(id))
            || (matches!(self.state, Refunding | Refunded) && self.refund_id.is_none())
            || matches!(self.state, Paid | Refunding | Refunded) != self.paid_at.is_some()
            || (self.can_close && self.state != Open)
            || self.can_submit == self.products.is_empty()
            || self
                .products
                .iter()
                .enumerate()
                .any(|(i, p)| self.products[..i].contains(p))
            || (self.can_submit && (self.state != Open || self.review_required || active))
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        utc(&self.expires_at)?;
        if let Some(time) = &self.paid_at {
            utc(time)?;
        }
        Ok(())
    }
}
