//! 会员单规格直购及本人订单。支付由宿主装配的收银台办理。
mod model;
#[cfg(test)]
mod tests;

use deskbase_backend::{BackendClient, PROTOCOL_INVALID, SESSION_EXPIRED};
use deskbase_framework::{
    error::{AppError, INPUT_INVALID, INTERNAL_UNEXPECTED},
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
};
pub use model::*;
use reqwest::{Method, Url};
use serde::{Serialize, de::DeserializeOwned};
use std::sync::Arc;
use tokio::task::JoinSet;

pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "trade",
    version: env!("CARGO_PKG_VERSION"),
    dependencies: &["account", "server", "pay"],
    required_capabilities: &[],
    core: false,
    migrations: &[],
    error_codes: &[],
    permissions: &[],
    dictionaries: &[],
    params: &[],
    file_purposes: &[],
    job_kinds: &[],
    schedules: &[],
    message_keys: &[],
};

pub struct TradeService {
    backend: Arc<BackendClient>,
}

impl Module for TradeService {
    fn declaration(&self) -> &ModuleDeclaration {
        &DECLARATION
    }
    fn start<'a>(&'a self, _context: ModuleContext<'a>) -> ModuleFuture<'a> {
        Box::pin(async { Ok(()) })
    }
    fn stop(&self) -> ModuleFuture<'_> {
        Box::pin(async { Ok(()) })
    }
}

const AMOUNTS: std::ops::RangeInclusive<u64> = 1..=9_999_999_999;

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

fn valid_id(id: &str) -> bool {
    matches!(id.as_bytes().first(), Some(b'1'..=b'9')) && id.parse::<i64>().is_ok()
}

fn valid_utc(value: &str) -> bool {
    value.len() == 19
        && value.as_bytes()[10] == b'T'
        && value.parse::<jiff::civil::DateTime>().is_ok()
}

fn valid_key(key: &str) -> bool {
    key.len() == 32
        && key
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_lowercase())
}

fn text(value: &str, max: usize) -> bool {
    !value.trim().is_empty() && value.chars().count() <= max
}

fn query(path: &str, pairs: &[(&str, &str)]) -> Result<String, AppError> {
    let mut url = Url::parse("http://localhost").map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
    url.query_pairs_mut().extend_pairs(pairs);
    let encoded = url
        .query()
        .ok_or_else(|| AppError::new(INTERNAL_UNEXPECTED))?;
    Ok(format!("{path}?{encoded}"))
}

fn page_path(path: &str, page: u32, size: u32, order_no: Option<&str>) -> Result<String, AppError> {
    if page == 0 {
        return Err(invalid("page"));
    }
    if !(1..=100).contains(&size) {
        return Err(invalid("pageSize"));
    }
    let page = page.to_string();
    let size = size.to_string();
    let mut pairs = vec![("page", page.as_str()), ("pageSize", size.as_str())];
    if let Some(key) = order_no {
        if !valid_key(key) {
            return Err(invalid("orderNo"));
        }
        pairs.push(("orderNo", key));
    }
    query(path, &pairs)
}

fn validate_action(id: &str, version: u32) -> Result<(), AppError> {
    if !valid_id(id) {
        return Err(invalid("id"));
    }
    if version == 0 {
        return Err(invalid("version"));
    }
    Ok(())
}

impl TradeCreateInput {
    fn validate(&self) -> Result<(), AppError> {
        if !valid_key(&self.request_key) {
            return Err(invalid("requestKey"));
        }
        if !valid_id(&self.spu_id) {
            return Err(invalid("spuId"));
        }
        if !valid_id(&self.sku_id) {
            return Err(invalid("skuId"));
        }
        if self.spu_version == 0 {
            return Err(invalid("spuVersion"));
        }
        if !(1..=99).contains(&self.quantity) {
            return Err(invalid("quantity"));
        }
        if !AMOUNTS.contains(&self.expected_unit_price_fen)
            || !AMOUNTS.contains(&(self.expected_unit_price_fen * u64::from(self.quantity)))
        {
            return Err(invalid("expectedUnitPriceFen"));
        }
        match (self.fulfillment_type, &self.delivery_target, &self.receiver) {
            (TradeFulfillment::Manual, Some(target), None)
                if self.quantity == 1 && text(target, 128) =>
            {
                Ok(())
            }
            (TradeFulfillment::Express, None, Some(r))
                if text(&r.name, 32) && text(&r.mobile, 32) && text(&r.full_address, 512) =>
            {
                Ok(())
            }
            _ => Err(invalid("fulfillmentType")),
        }
    }
}

impl TradeCreated {
    fn validate(&self) -> Result<(), AppError> {
        if !valid_id(&self.id)
            || !valid_id(&self.pay_order_id)
            || !valid_key(&self.order_no)
            || self.version == 0
            || self.currency != "CNY"
            || !valid_utc(&self.expires_at)
            || !AMOUNTS.contains(&self.amount_fen)
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }
}

impl TradeOrder {
    fn validate(&self) -> Result<(), AppError> {
        self.created.validate()?;
        if !valid_utc(&self.create_time)
            || (matches!(self.fulfillment_type, TradeFulfillment::Manual)
                && (self.quantity != 1 || matches!(self.created.state, TradeOrderState::Shipped)))
            || !(1..=99).contains(&self.quantity)
            || !AMOUNTS.contains(&self.unit_price_fen)
            || self.created.amount_fen != self.unit_price_fen * u64::from(self.quantity)
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }
}

impl TradeOrderDetail {
    fn checked(self, id: &str) -> Result<Self, AppError> {
        self.order.validate()?;
        if self.order.created.id != id
            || self.pay_version == 0
            || [
                &self.shipped_at,
                &self.auto_receive_at,
                &self.paid_at,
                &self.completed_at,
                &self.cancelled_at,
            ]
            .into_iter()
            .flatten()
            .any(|time| !valid_utc(time))
            || self.refunds.iter().any(|r| {
                !valid_id(&r.id)
                    || !valid_key(&r.biz_refund_no)
                    || !valid_utc(&r.create_time)
                    || r.reviewed_at
                        .as_deref()
                        .is_some_and(|time| !valid_utc(time))
                    || r.refunded_at
                        .as_deref()
                        .is_some_and(|time| !valid_utc(time))
                    || r.amount_fen != self.order.created.amount_fen
                    || matches!(r.state, TradeRefundState::Rejected) != r.review_note.is_some()
            })
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(self)
    }
}

impl TradeService {
    pub fn new(backend: Arc<BackendClient>) -> Self {
        Self { backend }
    }

    // 退出中断等待；续期由 BackendClient 用同一不可变请求体重放。
    async fn request<B: Serialize + Sync, R: DeserializeOwned>(
        &self,
        session: &str,
        method: Method,
        path: &str,
        body: Option<&B>,
    ) -> Result<R, AppError> {
        let id = BackendClient::parse_session_id(session)?;
        let mut ended = self.backend.session_end(id)?;
        let (_, data) = tokio::select! {
            biased;
            _=ended.changed()=>return Err(AppError::new(SESSION_EXPIRED)),
            result=self.backend.request_json_for_session(id,method,path,body)=>result?,
        };
        self.backend.require_session(id)?;
        Ok(data)
    }

    // 仅下载目录返回的公开图片。复用后端客户端的来源、大小、格式检查，不放宽 WebView CSP。
    async fn covers(&self, session: &str, items: &mut [TradeProduct]) -> Result<(), AppError> {
        let id = BackendClient::parse_session_id(session)?;
        let (url, _) = self.backend.require_session(id)?;
        let mut ended = self.backend.session_end(id)?;
        for batch in items.chunks_mut(6) {
            let mut images = JoinSet::new();
            for (i, item) in batch.iter().enumerate() {
                if !valid_id(&item.id)
                    || !AMOUNTS.contains(&item.min_price_fen)
                    || !AMOUNTS.contains(&item.max_price_fen)
                    || item.min_price_fen > item.max_price_fen
                {
                    return Err(AppError::new(PROTOCOL_INVALID));
                }
                let client = self.backend.clone();
                let cover = item.cover_url.clone();
                let server = url.clone();
                images.spawn(async move {
                    (i, client.fetch_avatar_data_url(Some(&cover), &server).await)
                });
            }
            while let Some(result) = tokio::select! {
                biased;
                _=ended.changed()=>return Err(AppError::new(SESSION_EXPIRED)),
                next=images.join_next()=>next,
            } {
                let (i, image) = result.map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
                batch[i].image = image;
            }
        }
        Ok(())
    }

    pub async fn product_page(&self, input: TradePageInput) -> Result<TradeProductPage, AppError> {
        let path = page_path("/product/spu/page", input.page, input.page_size, None)?;
        let mut page: TradeProductPage = self
            .request::<(), _>(&input.session_id, Method::GET, &path, None)
            .await?;
        self.covers(&input.session_id, &mut page.items).await?;
        Ok(page)
    }

    pub async fn product_get(&self, input: TradeGetInput) -> Result<TradeProductDetail, AppError> {
        if !valid_id(&input.id) {
            return Err(invalid("id"));
        }
        let path = query("/product/spu/get", &[("id", &input.id)])?;
        let mut detail: TradeProductDetail = self
            .request::<(), _>(&input.session_id, Method::GET, &path, None)
            .await?;
        if detail.product.id != input.id
            || detail.spu_version == 0
            || detail.skus.is_empty()
            || detail
                .skus
                .iter()
                .any(|sku| !valid_id(&sku.id) || !AMOUNTS.contains(&sku.price_fen))
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        self.covers(&input.session_id, std::slice::from_mut(&mut detail.product))
            .await?;
        Ok(detail)
    }

    pub async fn order_page(&self, input: TradeOrderPageInput) -> Result<TradeOrderPage, AppError> {
        let path = page_path(
            "/trade/order/page",
            input.page,
            input.page_size,
            input.order_no.as_deref(),
        )?;
        let page: TradeOrderPage = self
            .request::<(), _>(&input.session_id, Method::GET, &path, None)
            .await?;
        // 原号全局唯一，第一页查空且总数非零不构成未提交的证据。
        if input.order_no.is_some()
            && (page.total > 1 || (input.page == 1 && page.total as usize != page.items.len()))
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        for order in &page.items {
            order.validate()?;
            if input
                .order_no
                .as_ref()
                .is_some_and(|no| *no != order.created.order_no)
            {
                return Err(AppError::new(PROTOCOL_INVALID));
            }
        }
        Ok(page)
    }

    pub async fn order_get(&self, input: TradeGetInput) -> Result<TradeOrderDetail, AppError> {
        if !valid_id(&input.id) {
            return Err(invalid("id"));
        }
        let path = query("/trade/order/get", &[("id", &input.id)])?;
        self.request::<(), TradeOrderDetail>(&input.session_id, Method::GET, &path, None)
            .await?
            .checked(&input.id)
    }

    pub async fn order_create(&self, input: TradeCreateInput) -> Result<TradeCreated, AppError> {
        input.validate()?;
        let result: TradeCreated = self
            .request(
                &input.session_id,
                Method::POST,
                "/trade/order/create",
                Some(&input),
            )
            .await?;
        result.validate()?;
        if result.order_no != input.request_key
            || result.amount_fen != input.expected_unit_price_fen * u64::from(input.quantity)
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(result)
    }

    pub async fn order_cancel(
        &self,
        input: TradeCancelInput,
    ) -> Result<TradeOrderDetail, AppError> {
        validate_action(&input.id, input.version)?;
        if input.pay_version == 0 {
            return Err(invalid("payVersion"));
        }
        self.request::<_, TradeOrderDetail>(
            &input.session_id,
            Method::POST,
            "/trade/order/cancel",
            Some(&input),
        )
        .await?
        .checked(&input.id)
    }

    pub async fn order_receive(
        &self,
        input: TradeReceiveInput,
    ) -> Result<TradeOrderDetail, AppError> {
        validate_action(&input.id, input.version)?;
        self.request::<_, TradeOrderDetail>(
            &input.session_id,
            Method::POST,
            "/trade/order/receive",
            Some(&input),
        )
        .await?
        .checked(&input.id)
    }

    pub async fn refund_apply(&self, input: TradeRefundInput) -> Result<TradeApplied, AppError> {
        validate_action(&input.order_id, input.version)?;
        if !valid_key(&input.apply_key) {
            return Err(invalid("applyKey"));
        }
        if !text(&input.reason, 256) {
            return Err(invalid("reason"));
        }
        let result: TradeApplied = self
            .request(
                &input.session_id,
                Method::POST,
                "/trade/refund/apply",
                Some(&input),
            )
            .await?;
        if !valid_id(&result.id) || result.order_version == 0 || result.refund_version == 0 {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(result)
    }
}
