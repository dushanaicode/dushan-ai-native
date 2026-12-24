//! 通知公告只读模块：经由 `deskbase-backend` 对接会员端通知公告查询与详情接口。

use std::sync::Arc;

use deskbase_backend::BackendClient;
use deskbase_framework::{
    error::{AppError, INPUT_INVALID, INTERNAL_UNEXPECTED},
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
};
use reqwest::Method;
use serde::{Deserialize, Serialize};
use ts_rs::TS;

const MAX_TITLE_CHARS: usize = 100;

/// 模块元数据声明：依赖 `account` 与 `server`，无本地表和本地权限。
pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "announcement",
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
    message_keys: &[],
};

/// 公告分页查询入参。
#[derive(Clone, Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct AnnouncementPageInput {
    /// 页码（从 1 开始）。
    pub page: u32,
    /// 每页条数（1–100）。
    pub page_size: u32,
    /// 标题模糊搜索关键词（可选）。
    #[serde(default)]
    #[ts(optional)]
    pub title: Option<String>,
}

/// 公告详情查询入参。
#[derive(Clone, Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct AnnouncementGetInput {
    /// 公告 ID（非空纯数字字符串）。
    pub id: String,
}

/// 后端返回的公告条目（对应 `AppAnnouncementRespVO`）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct AnnouncementItem {
    /// 公告 ID。
    pub id: String,
    /// 公告标题。
    pub title: String,
    /// 公告正文。
    pub content: String,
    /// 状态（0=草稿，1=待发布，2=已发布，3=已过期）。
    pub status: i32,
    /// 是否置顶。
    pub is_top: bool,
    /// 排序号。
    pub sort: i32,
    /// 分类（1=系统维护通知，2=新功能发布，3=重要政策变更）。
    pub category: i32,
    /// 发布时间（可选）。
    #[serde(default)]
    pub publish_time: Option<String>,
    /// 过期时间（可选）。
    #[serde(default)]
    pub expire_time: Option<String>,
    /// 发布人。
    pub publisher: String,
    /// 创建时间。
    pub create_time: String,
}

/// 后端返回的公告分页结果。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct AnnouncementPageResult {
    /// 当前页公告列表。
    pub items: Vec<AnnouncementItem>,
    /// 符合条件的公告总数。
    #[ts(type = "number")]
    pub total: u64,
}

/// 通知公告只读服务；复用宿主共享的 [`BackendClient`] 发起认证请求。
pub struct AnnouncementService {
    backend: Arc<BackendClient>,
}

impl Module for AnnouncementService {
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

impl AnnouncementService {
    /// 创建通知公告服务实例。
    pub fn new(backend: Arc<BackendClient>) -> Self {
        Self { backend }
    }

    /// 分页查询公告列表（`GET /system/announcement/page`）。
    pub async fn page(
        &self,
        input: AnnouncementPageInput,
    ) -> Result<AnnouncementPageResult, AppError> {
        if input.page == 0 {
            return Err(invalid("page"));
        }
        if !(1..=100).contains(&input.page_size) {
            return Err(invalid("pageSize"));
        }

        let page = input.page.to_string();
        let page_size = input.page_size.to_string();
        let mut query = vec![("page", page.as_str()), ("pageSize", page_size.as_str())];

        if let Some(raw_title) = input.title.as_deref() {
            if raw_title.chars().any(char::is_control) {
                return Err(invalid("title"));
            }
            let title = raw_title.trim();
            if !title.is_empty() {
                if title.chars().count() > MAX_TITLE_CHARS {
                    return Err(invalid("title"));
                }
                query.push(("title", title));
            }
        }

        let path = build_query_path("/system/announcement/page", &query)?;
        self.backend
            .request_json::<(), AnnouncementPageResult>(Method::GET, &path, None)
            .await
    }

    /// 按 ID 获取单条公告详情（`GET /system/announcement/get`）。
    pub async fn get(&self, input: AnnouncementGetInput) -> Result<AnnouncementItem, AppError> {
        if input.id.is_empty()
            || input.id.len() > 32
            || !input.id.bytes().all(|byte| byte.is_ascii_digit())
        {
            return Err(invalid("id"));
        }

        let path = build_query_path("/system/announcement/get", &[("id", &input.id)])?;
        self.backend
            .request_json::<(), AnnouncementItem>(Method::GET, &path, None)
            .await
    }
}

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

fn build_query_path(base: &str, pairs: &[(&str, &str)]) -> Result<String, AppError> {
    let mut url =
        reqwest::Url::parse("http://localhost").map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
    url.set_path(base);
    {
        let mut query = url.query_pairs_mut();
        for (key, value) in pairs {
            query.append_pair(key, value);
        }
    }
    Ok(match url.query() {
        Some(query) => format!("{}?{query}", url.path()),
        None => url.path().to_owned(),
    })
}

#[cfg(test)]
mod tests;
