//! 本人待付订单与收银台。付款凭据只在提交响应中消费一次。

mod action;
mod order;

use std::sync::Arc;

pub use action::{PayAction, PaySubmitResult};
use deskbase_backend::{BackendClient, PROTOCOL_INVALID, SESSION_EXPIRED};
use deskbase_framework::{
    error::{AppError, ErrorCode, INPUT_INVALID, INTERNAL_UNEXPECTED},
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
};
pub use order::*;
use reqwest::{Method, Url};
use serde::Serialize;
use tokio::sync::Mutex;
use uuid::Uuid;

const GATEWAY_REJECTED: ErrorCode = ErrorCode::new("pay.gateway.rejected");
const OPEN_FAILED: ErrorCode = ErrorCode::new("pay.gateway.open_failed");
const SUBMIT_BUSY: ErrorCode = ErrorCode::new("pay.order.submitting");

pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "pay",
    version: env!("CARGO_PKG_VERSION"),
    dependencies: &["account", "server"],
    required_capabilities: &[],
    core: false,
    migrations: &[],
    error_codes: &[GATEWAY_REJECTED, OPEN_FAILED, SUBMIT_BUSY],
    permissions: &[],
    dictionaries: &[],
    params: &[],
    file_purposes: &[],
    job_kinds: &[],
    schedules: &[],
    message_keys: &[],
};

pub struct PayService {
    backend: Arc<BackendClient>,
    submitting: Mutex<()>,
}

impl Module for PayService {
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

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct SubmitBody<'a> {
    order_id: &'a str,
    product: PayProduct,
    version: u32,
    request_key: String,
}

impl PayService {
    pub fn new(backend: Arc<BackendClient>) -> Self {
        Self {
            backend,
            submitting: Mutex::new(()),
        }
    }

    pub async fn page(&self, input: PayPageInput) -> Result<PayPageResult, AppError> {
        let session = BackendClient::parse_session_id(&input.session_id)?;
        if input.page == 0 {
            return Err(invalid("page"));
        }
        if !(1..=100).contains(&input.page_size) {
            return Err(invalid("pageSize"));
        }
        let path = query_path(
            "/pay/order/page",
            &[
                ("page", &input.page.to_string()),
                ("pageSize", &input.page_size.to_string()),
            ],
        )?;
        let (_, page) = self
            .backend
            .request_json_for_session::<(), PayPageResult>(session, Method::GET, &path, None)
            .await?;
        for order in &page.items {
            order.validate(&order.id)?;
            if order.state != PayOrderState::Open {
                return Err(AppError::new(PROTOCOL_INVALID));
            }
        }
        Ok(page)
    }

    pub async fn get(&self, input: PayGetInput) -> Result<PayOrder, AppError> {
        let session = BackendClient::parse_session_id(&input.session_id)?;
        if !valid_id(&input.id) {
            return Err(invalid("id"));
        }
        let path = query_path("/pay/order/get", &[("id", &input.id)])?;
        let (_, order) = self
            .backend
            .request_json_for_session::<(), PayOrder>(session, Method::GET, &path, None)
            .await?;
        order.validate(&input.id)?;
        Ok(order)
    }

    pub async fn submit(
        &self,
        input: PaySubmitInput,
        open: impl FnOnce(&str) -> bool,
    ) -> Result<PaySubmitResult, AppError> {
        let session = BackendClient::parse_session_id(&input.session_id)?;
        if !valid_id(&input.order_id) {
            return Err(invalid("orderId"));
        }
        if input.version == 0 {
            return Err(invalid("version"));
        }
        let _guard = self
            .submitting
            .try_lock()
            .map_err(|_| AppError::new(SUBMIT_BUSY))?;
        // 同一次提交（包括客户端鉴权续期后的重放）复用同一个请求体。
        let body = SubmitBody {
            order_id: &input.order_id,
            product: input.product,
            version: input.version,
            request_key: Uuid::new_v4().simple().to_string().to_ascii_uppercase(),
        };
        // 退出即释放提交占用，旧会话的请求不能阻塞新会员或触发打开动作。
        let mut ended = self.backend.session_end(session)?;
        let (_, submit) = tokio::select! {
            biased;
            _ = ended.changed() => return Err(AppError::new(SESSION_EXPIRED)),
            result = self.backend.request_json_for_session::<_, action::Submit>(
                session, Method::POST, "/pay/order/submit", Some(&body),
            ) => result?,
        };
        self.backend.require_session(session)?;
        submit.consume(&input, |url| {
            self.backend.require_session(session)?;
            Ok(open(url))
        })
    }

    pub async fn sync(&self, input: PayVersionInput) -> Result<PayOrder, AppError> {
        self.update("/pay/order/sync", input).await
    }

    pub async fn close(&self, input: PayVersionInput) -> Result<PayOrder, AppError> {
        self.update("/pay/order/close", input).await
    }

    async fn update(&self, path: &str, input: PayVersionInput) -> Result<PayOrder, AppError> {
        let session = BackendClient::parse_session_id(&input.session_id)?;
        if !valid_id(&input.id) {
            return Err(invalid("id"));
        }
        if input.version == 0 {
            return Err(invalid("version"));
        }
        let (_, order) = self
            .backend
            .request_json_for_session::<_, PayOrder>(session, Method::POST, path, Some(&input))
            .await?;
        self.backend.require_session(session)?;
        order.validate(&input.id)?;
        Ok(order)
    }
}

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

fn query_path(path: &str, pairs: &[(&str, &str)]) -> Result<String, AppError> {
    let mut url = Url::parse("http://localhost").map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
    url.query_pairs_mut().extend_pairs(pairs);
    let query = url
        .query()
        .ok_or_else(|| AppError::new(INTERNAL_UNEXPECTED))?;
    Ok(format!("{path}?{query}"))
}

#[cfg(test)]
mod tests;
