//! 远端站内信模块：对接会员端分页列表、详情读取、未读计数、已读标记与新消息桌面通知投递。

mod types;

pub use types::{
    InboxIdInput, InboxListInput, InboxMarkAllReadInput, InboxMessage, InboxNotifyInput, InboxPage,
    InboxPublisherInfo, InboxReadInput,
};

use std::{
    future::Future,
    pin::Pin,
    sync::{Arc, OnceLock},
};

use deskbase_backend::{BackendClient, PROTOCOL_INVALID};
use deskbase_framework::{
    actor::ExecutionContext,
    error::{AppError, INPUT_INVALID, INTERNAL_UNEXPECTED},
    i18n::Translator,
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
};
use reqwest::Method;
use serde_json::{Map, Value};

use crate::types::{RemoteInboxPage, RemoteMarkReadBody, is_valid_server_datetime};

const MESSAGE_API_BASE: &str = "/system/notification/message";
const MAX_PAGE_SIZE: u32 = 100;
const MAX_BATCH_IDS: usize = 100;
const MAX_ID_LENGTH: usize = 64;
const MAX_TITLE_CHARS: usize = 100;

pub type InboxDesktopFuture<'a> = Pin<Box<dyn Future<Output = Result<bool, AppError>> + Send + 'a>>;

/// 宿主桌面通知投递端口；由宿主结合实时桌面通知门控与系统通知器实现。
pub trait InboxDesktopNotifier: Send + Sync {
    fn send_if_enabled<'a>(&'a self, title: &'a str, body: &'a str) -> InboxDesktopFuture<'a>;
}

pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "inbox",
    version: env!("CARGO_PKG_VERSION"),
    dependencies: &["account", "server"],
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
    message_keys: &["inbox.desktop.title", "inbox.desktop.body"],
};

/// 站内信用例服务；经共享后端客户端访问会员端站内信接口，并通过宿主端口触发桌面通知。
pub struct InboxService {
    backend: Arc<BackendClient>,
    notifier: Arc<dyn InboxDesktopNotifier>,
    translator: OnceLock<Arc<dyn Translator>>,
}

impl Module for InboxService {
    fn declaration(&self) -> &ModuleDeclaration {
        &DECLARATION
    }

    fn start<'a>(&'a self, context: ModuleContext<'a>) -> ModuleFuture<'a> {
        Box::pin(async move {
            // 启动阶段只保存翻译器，不发起任何远端网络请求。
            self.translator
                .set(context.translator.clone())
                .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))
        })
    }

    fn stop(&self) -> ModuleFuture<'_> {
        Box::pin(async { Ok(()) })
    }
}

impl InboxService {
    pub fn new(backend: Arc<BackendClient>, notifier: Arc<dyn InboxDesktopNotifier>) -> Self {
        Self {
            backend,
            notifier,
            translator: OnceLock::new(),
        }
    }

    pub async fn list(
        &self,
        _context: &ExecutionContext,
        input: InboxListInput,
    ) -> Result<InboxPage, AppError> {
        if input.page < 1 {
            return Err(invalid("page"));
        }
        if !(1..=MAX_PAGE_SIZE).contains(&input.page_size) {
            return Err(invalid("pageSize"));
        }
        let notice_title = validate_optional_title(input.notice_title.as_deref())?;

        let page_str = input.page.to_string();
        let page_size_str = input.page_size.to_string();
        let mut params = vec![
            ("page", page_str.as_str()),
            ("pageSize", page_size_str.as_str()),
        ];
        if let Some(read_status) = input.read_status {
            params.push(("readStatus", if read_status { "true" } else { "false" }));
        }
        if let Some(title) = notice_title {
            params.push(("noticeTitle", title));
        }

        let path = build_path_with_query(&format!("{MESSAGE_API_BASE}/my-page"), &params)?;
        let remote = self
            .backend
            .request_json::<(), RemoteInboxPage>(Method::GET, &path, None)
            .await?;
        for message in &remote.items {
            validate_message_timestamps(message)?;
        }
        Ok(InboxPage {
            items: remote.items,
            total: remote.total,
            page: input.page,
            page_size: input.page_size,
        })
    }

    pub async fn get(
        &self,
        _context: &ExecutionContext,
        input: InboxIdInput,
    ) -> Result<InboxMessage, AppError> {
        let id = validate_message_id(&input.id, "id")?;
        let path = build_path_with_query(&format!("{MESSAGE_API_BASE}/get"), &[("id", id)])?;
        let message = self
            .backend
            .request_json::<(), InboxMessage>(Method::GET, &path, None)
            .await?;
        validate_message_timestamps(&message)?;
        Ok(message)
    }

    pub async fn unread_count(&self, _context: &ExecutionContext) -> Result<u32, AppError> {
        self.backend
            .request_json::<(), u32>(
                Method::GET,
                &format!("{MESSAGE_API_BASE}/get-unread-count"),
                None,
            )
            .await
    }

    pub async fn mark_read(
        &self,
        _context: &ExecutionContext,
        input: InboxReadInput,
    ) -> Result<(), AppError> {
        let expected_session_id = BackendClient::parse_session_id(&input.session_id)?;
        if input.ids.is_empty() || input.ids.len() > MAX_BATCH_IDS {
            return Err(invalid("ids"));
        }
        for id in &input.ids {
            validate_message_id(id, "ids")?;
        }
        let body = RemoteMarkReadBody { ids: &input.ids };
        let (_, updated) = self
            .backend
            .request_json_for_session::<RemoteMarkReadBody<'_>, bool>(
                expected_session_id,
                Method::PUT,
                &format!("{MESSAGE_API_BASE}/update-read"),
                Some(&body),
            )
            .await?;
        if !updated {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    pub async fn mark_all_read(
        &self,
        _context: &ExecutionContext,
        input: InboxMarkAllReadInput,
    ) -> Result<(), AppError> {
        let expected_session_id = BackendClient::parse_session_id(&input.session_id)?;
        let (_, updated) = self
            .backend
            .request_json_for_session::<(), bool>(
                expected_session_id,
                Method::PUT,
                &format!("{MESSAGE_API_BASE}/update-all-read"),
                None,
            )
            .await?;
        if !updated {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    pub async fn notify_new(
        &self,
        _context: &ExecutionContext,
        input: InboxNotifyInput,
    ) -> Result<bool, AppError> {
        if input.added_count < 1 {
            return Err(invalid("addedCount"));
        }
        if input.unread_count < 1 {
            return Err(invalid("unreadCount"));
        }
        let translator = self
            .translator
            .get()
            .ok_or_else(|| AppError::new(INTERNAL_UNEXPECTED))?;
        let mut params = Map::new();
        params.insert("added".to_owned(), Value::from(input.added_count));
        params.insert("count".to_owned(), Value::from(input.unread_count));
        let title = translator.text("inbox.desktop.title", &params)?;
        let body = translator.text("inbox.desktop.body", &params)?;

        self.notifier
            .send_if_enabled(&title, &body)
            .await
            .inspect_err(|error| {
                tracing::warn!(error_code = error.code().as_str(), "站内信桌面通知投递失败");
            })
    }
}

fn validate_message_timestamps(message: &InboxMessage) -> Result<(), AppError> {
    if !is_valid_server_datetime(&message.create_time) {
        return Err(AppError::new(PROTOCOL_INVALID));
    }
    if let Some(read_time) = message.read_time.as_deref()
        && !is_valid_server_datetime(read_time)
    {
        return Err(AppError::new(PROTOCOL_INVALID));
    }
    Ok(())
}

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

fn validate_message_id<'a>(raw: &'a str, path: &'static str) -> Result<&'a str, AppError> {
    if raw.is_empty() || raw.len() > MAX_ID_LENGTH || !raw.bytes().all(|byte| byte.is_ascii_digit())
    {
        return Err(invalid(path));
    }
    Ok(raw)
}

fn validate_optional_title(raw: Option<&str>) -> Result<Option<&str>, AppError> {
    match raw {
        Some(value) => {
            if value.chars().any(char::is_control) {
                return Err(invalid("noticeTitle"));
            }
            let trimmed = value.trim();
            if trimmed.is_empty() {
                Ok(None)
            } else if trimmed.chars().count() > MAX_TITLE_CHARS {
                Err(invalid("noticeTitle"))
            } else {
                Ok(Some(trimmed))
            }
        }
        None => Ok(None),
    }
}

fn build_path_with_query(base_path: &str, pairs: &[(&str, &str)]) -> Result<String, AppError> {
    if pairs.is_empty() {
        return Ok(base_path.to_owned());
    }
    let mut url =
        reqwest::Url::parse("http://localhost").map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
    url.set_path(base_path);
    {
        let mut query = url.query_pairs_mut();
        for &(key, value) in pairs {
            query.append_pair(key, value);
        }
    }
    match url.query() {
        Some(query) => Ok(format!("{base_path}?{query}")),
        None => Ok(base_path.to_owned()),
    }
}

#[cfg(test)]
mod tests;
