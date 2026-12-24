use serde::{Deserialize, Deserializer, Serialize};
use ts_rs::TS;

// 合同区分显式 null 和漏传字段。
fn nullable<'de, D: Deserializer<'de>, T: Deserialize<'de>>(d: D) -> Result<Option<T>, D::Error> {
    Option::deserialize(d)
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeGetInput {
    pub session_id: String,
    pub id: String,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradePageInput {
    pub session_id: String,
    pub page: u32,
    pub page_size: u32,
}

#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeOrderPageInput {
    pub session_id: String,
    pub page: u32,
    pub page_size: u32,
    #[serde(deserialize_with = "nullable")]
    pub order_no: Option<String>,
}

#[derive(Clone, Copy, Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum TradeFulfillment {
    Express,
    Manual,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeProductPage {
    pub items: Vec<TradeProduct>,
    pub total: u32,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeProduct {
    pub id: String,
    pub name: String,
    pub category_name: String,
    #[ts(type = "number")]
    pub min_price_fen: u64,
    #[ts(type = "number")]
    pub max_price_fen: u64,
    pub in_stock: bool,
    #[serde(skip_serializing)]
    #[ts(skip)]
    pub cover_url: String,
    #[serde(skip_deserializing)]
    pub image: Option<String>,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeProductDetail {
    #[serde(flatten)]
    pub product: TradeProduct,
    pub spu_version: u32,
    pub fulfillment_type: TradeFulfillment,
    #[serde(deserialize_with = "nullable")]
    pub description: Option<String>,
    pub skus: Vec<TradeSku>,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeSku {
    pub id: String,
    #[ts(type = "number")]
    pub price_fen: u64,
    pub specs: Vec<TradeSpec>,
    pub in_stock: bool,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeSpec {
    pub property_name: String,
    pub value_name: String,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeReceiver {
    pub name: String,
    pub mobile: String,
    pub full_address: String,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeCreateInput {
    #[serde(skip_serializing)]
    pub session_id: String,
    pub request_key: String,
    pub spu_id: String,
    pub sku_id: String,
    pub spu_version: u32,
    pub quantity: u32,
    #[ts(type = "number")]
    pub expected_unit_price_fen: u64,
    pub fulfillment_type: TradeFulfillment,
    #[serde(deserialize_with = "nullable")]
    pub delivery_target: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub receiver: Option<TradeReceiver>,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeCancelInput {
    #[serde(skip_serializing)]
    pub session_id: String,
    pub id: String,
    pub version: u32,
    pub pay_version: u32,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeReceiveInput {
    #[serde(skip_serializing)]
    pub session_id: String,
    pub id: String,
    pub version: u32,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct TradeRefundInput {
    #[serde(skip_serializing)]
    pub session_id: String,
    pub order_id: String,
    pub version: u32,
    pub apply_key: String,
    pub reason: String,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum TradeOrderState {
    WaitPay,
    ToFulfill,
    Fulfilling,
    Shipped,
    Completed,
    Cancelled,
    Refunded,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum TradePayState {
    Open,
    Closing,
    Closed,
    Paid,
    Refunding,
    Refunded,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum TradeRefundState {
    Requested,
    Approved,
    Rejected,
    Success,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "SCREAMING_SNAKE_CASE")]
pub enum TradePayRefundState {
    Prepared,
    Sending,
    Processing,
    Unknown,
    Success,
    Failed,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeCreated {
    pub id: String,
    pub order_no: String,
    pub version: u32,
    pub pay_order_id: String,
    #[ts(type = "number")]
    pub amount_fen: u64,
    pub currency: String,
    pub expires_at: String,
    pub state: TradeOrderState,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeOrderPage {
    pub items: Vec<TradeOrder>,
    pub total: u32,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeOrder {
    #[serde(flatten)]
    pub created: TradeCreated,
    pub product_name: String,
    #[serde(deserialize_with = "nullable")]
    pub spec_text: Option<String>,
    pub fulfillment_type: TradeFulfillment,
    pub quantity: u32,
    #[ts(type = "number")]
    pub unit_price_fen: u64,
    pub create_time: String,
    pub pay_state: TradePayState,
    pub review_required: bool,
    #[serde(deserialize_with = "nullable")]
    pub refund_state: Option<TradeRefundState>,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeOrderDetail {
    #[serde(flatten)]
    pub order: TradeOrder,
    #[serde(deserialize_with = "nullable")]
    pub receiver: Option<TradeReceiver>,
    #[serde(deserialize_with = "nullable")]
    pub delivery_target: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub carrier: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub tracking_no: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub shipped_at: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub auto_receive_at: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub delivery_note: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub completed_at: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub cancelled_at: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub paid_at: Option<String>,
    pub pay_version: u32,
    pub can_cancel: bool,
    pub can_pay: bool,
    pub can_receive: bool,
    pub can_apply_refund: bool,
    pub refunds: Vec<TradeRefund>,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeRefund {
    pub id: String,
    pub biz_refund_no: String,
    pub state: TradeRefundState,
    pub reason: String,
    #[ts(type = "number")]
    pub amount_fen: u64,
    pub create_time: String,
    #[serde(deserialize_with = "nullable")]
    pub reviewed_at: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub review_note: Option<String>,
    #[serde(deserialize_with = "nullable")]
    pub pay_refund_state: Option<TradePayRefundState>,
    #[serde(deserialize_with = "nullable")]
    pub refunded_at: Option<String>,
}

#[derive(Deserialize, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct TradeApplied {
    pub id: String,
    pub state: TradeRefundState,
    pub refund_version: u32,
    pub order_version: u32,
}
