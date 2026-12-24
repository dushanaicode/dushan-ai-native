//! 远端会员后端连接与会话管理模块：会员手机号登录/登出、记住上次连接信息与重启自动恢复。

pub mod migrations;
mod storage;
mod types;

pub use types::*;

use std::{
    error::Error as _,
    sync::{
        Arc, OnceLock,
        atomic::{AtomicBool, Ordering},
    },
};

use deskbase_backend::{
    BackendClient, BackendSessionSnapshot, LoginCredential, ORIGIN_DENIED, RememberedConnection,
    SESSION_EXPIRED, ServerUrl, USER_DISABLED, webview_origin,
};
use deskbase_framework::{
    actor::{Actor, ExecutionContext},
    db::Db,
    error::{AppError, ErrorCode, INPUT_INVALID, INTERNAL_UNEXPECTED},
    id::Id,
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
    secret::SECRET_NOT_FOUND,
};
use secrecy::SecretString;
use storage::ConnectionRow;

/// 内存会话已退出且自动连接已关闭，但删除本机保存的刷新凭据失败。
pub const LOGOUT_SECRET_CLEANUP_FAILED: ErrorCode =
    ErrorCode::new("server.logout.secret_cleanup_failed");
/// 内存会话已退出且本机凭据已清理，但读取连接记录或关闭自动连接写入失败。
pub const LOGOUT_PERSISTENCE_FAILED: ErrorCode = ErrorCode::new("server.logout.persistence_failed");
/// 内存会话已退出，但清理本机刷新凭据（含无活动会话且读库失败致无法定位凭据）与关闭自动连接均未完成。
pub const LOGOUT_CLEANUP_INCOMPLETE: ErrorCode = ErrorCode::new("server.logout.cleanup_incomplete");

pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "server",
    version: env!("CARGO_PKG_VERSION"),
    dependencies: &["account"],
    required_capabilities: &[],
    core: false,
    migrations: migrations::MIGRATIONS,
    error_codes: &[
        LOGOUT_SECRET_CLEANUP_FAILED,
        LOGOUT_PERSISTENCE_FAILED,
        LOGOUT_CLEANUP_INCOMPLETE,
    ],
    permissions: &[],
    dictionaries: &[],
    params: &[],
    file_purposes: &[],
    job_kinds: &[],
    schedules: &[],
    message_keys: &[],
};

struct Started {
    url: ServerUrl,
    db: Db,
}

/// 远端服务连接用例入口；仅持有连接配置元数据，密码与刷新令牌不落业务库。
pub struct ServerService {
    url: Option<ServerUrl>,
    backend: Arc<BackendClient>,
    started: OnceLock<Started>,
    restore_lock: tokio::sync::Mutex<()>,
    restore_attempted: AtomicBool,
}

impl Module for ServerService {
    fn declaration(&self) -> &ModuleDeclaration {
        &DECLARATION
    }

    fn start<'a>(&'a self, context: ModuleContext<'a>) -> ModuleFuture<'a> {
        Box::pin(async move {
            // 启动阶段绝不发起网络请求，避免离线环境阻塞应用启动。
            self.started
                .set(Started {
                    url: self
                        .url
                        .clone()
                        .ok_or_else(|| AppError::new(INTERNAL_UNEXPECTED))?,
                    db: context.db.clone(),
                })
                .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))
        })
    }

    fn stop(&self) -> ModuleFuture<'_> {
        // 不触发远端登出，保留凭据库中的刷新令牌供下次启动自动恢复。
        Box::pin(async { Ok(()) })
    }
}

impl ServerService {
    pub fn new(backend: Arc<BackendClient>, url: Option<ServerUrl>) -> Self {
        Self {
            url,
            backend,
            started: OnceLock::new(),
            restore_lock: tokio::sync::Mutex::new(()),
            restore_attempted: AtomicBool::new(false),
        }
    }

    // 调用方持有 restore_lock。旧域名的记录只保留手机号，不能用于恢复或远端退出。
    async fn read_connection(
        &self,
        started: &Started,
        owner_id: Id,
    ) -> Result<Option<ConnectionRow>, AppError> {
        let mut record = storage::load_connection(&started.db, owner_id).await?;
        if let Some(row) = &mut record
            && row.server_url != started.url.as_str()
        {
            self.backend
                .forget_refresh_secret(&row.server_url, &row.mobile)?;
            if row.auto_connect {
                storage::disable_auto_connect(&started.db, owner_id, row).await?;
                row.auto_connect = false;
            }
        }
        Ok(record)
    }

    pub async fn session_status(
        &self,
        context: &ExecutionContext,
    ) -> Result<ServerSessionStatus, AppError> {
        let owner_id = owner(context)?;
        let started = self.started()?;
        let db = &started.db;
        // 在登录、恢复和断开的同一队列内读连接，等数据库返回后再取活动快照。
        let _guard = self.restore_lock.lock().await;
        let record = self.read_connection(started, owner_id).await?;
        if let Some(snapshot) = self.backend.current_snapshot()? {
            return Ok(Self::connected_status(snapshot, record.as_ref()));
        }
        if let Some(expired_reason) = self.backend.last_expired_notice()? {
            if let Some(row) = record.as_ref().filter(|row| row.auto_connect) {
                storage::disable_auto_connect(db, owner_id, row).await?;
            }
            self.restore_attempted.store(true, Ordering::SeqCst);
            return Ok(Self::disconnected_status(
                record.as_ref(),
                Some(expired_reason),
            ));
        }
        let Some(row) = record.as_ref().filter(|row| row.auto_connect) else {
            return Ok(Self::disconnected_status(record.as_ref(), None));
        };
        if self.restore_attempted.load(Ordering::SeqCst) {
            return Ok(Self::disconnected_status(record.as_ref(), None));
        }

        // 旧记录缺少独立主体依据，只有显式登录能重新建立绑定。
        let restored = match row.user_id.as_deref() {
            Some(user_id) => {
                self.backend
                    .restore_session_for_subject(started.url.as_str(), &row.mobile, user_id)
                    .await
            }
            None => Err(AppError::new(SESSION_EXPIRED)),
        };
        match restored {
            Ok(snapshot) => {
                self.restore_attempted.store(true, Ordering::SeqCst);
                Ok(Self::connected_status(snapshot, Some(row)))
            }
            Err(error) if is_terminal_restore_error(error.code()) => {
                tracing::warn!(
                    error_code = error.code().as_str(),
                    "自动恢复远端会话失败，已关闭自动连接"
                );
                storage::disable_auto_connect(db, owner_id, row).await?;
                self.restore_attempted.store(true, Ordering::SeqCst);
                let expired_reason = self.backend.last_expired_notice()?;
                Ok(Self::disconnected_status(Some(row), expired_reason))
            }
            Err(error) => {
                tracing::warn!(
                    error_code = error.code().as_str(),
                    "自动恢复远端会话遇临时错误，保留自动连接以便重试"
                );
                Err(error)
            }
        }
    }

    pub async fn captcha_get(
        &self,
        _context: &ExecutionContext,
        input: ServerCaptchaGetInput,
    ) -> Result<ServerCaptcha, AppError> {
        let url = &self.started()?.url;
        self.backend.captcha_get(url, input.purpose).await
    }

    pub async fn captcha_check(
        &self,
        _context: &ExecutionContext,
        input: ServerCaptchaCheckInput,
    ) -> Result<String, AppError> {
        let url = &self.started()?.url;
        self.backend
            .captcha_check(url, input.purpose, &input.challenge_id, input.x)
            .await
    }

    pub async fn sms_send(
        &self,
        _context: &ExecutionContext,
        input: ServerSmsSendInput,
    ) -> Result<u32, AppError> {
        let url = &self.started()?.url;
        let mobile = validate_mobile(&input.mobile)?;
        let verification = validate_optional_verification(input.verification)?;
        self.backend
            .send_sms_code(url, mobile, input.purpose, verification.as_deref())
            .await
    }

    pub async fn password_reset(
        &self,
        _context: &ExecutionContext,
        input: ServerPasswordResetInput,
    ) -> Result<(), AppError> {
        let url = &self.started()?.url;
        let mobile = validate_mobile(&input.mobile)?;
        let code = validate_sms_code(&input.code)?;
        let password = validate_password(input.password, "password")?;
        self.backend
            .reset_password(url, mobile, code, &password)
            .await
    }

    pub async fn sms_login(
        &self,
        context: &ExecutionContext,
        input: ServerSmsLoginInput,
    ) -> Result<ServerSession, AppError> {
        let code = validate_sms_code(&input.code)?;
        self.login_member(context, &input.mobile, LoginCredential::Sms(code))
            .await
    }

    pub async fn login(
        &self,
        context: &ExecutionContext,
        input: ServerLoginInput,
    ) -> Result<ServerSession, AppError> {
        let password = validate_password(input.password, "password")?;
        let verification = validate_optional_verification(input.verification)?;
        self.login_member(
            context,
            &input.mobile,
            LoginCredential::Password {
                password: &password,
                verification: verification.as_deref(),
            },
        )
        .await
    }

    async fn login_member(
        &self,
        context: &ExecutionContext,
        mobile: &str,
        credential: LoginCredential<'_>,
    ) -> Result<ServerSession, AppError> {
        let owner_id = owner(context)?;
        let started = self.started()?;
        let db = &started.db;
        let mobile = validate_mobile(mobile)?;

        let _guard = self.restore_lock.lock().await;
        self.read_connection(started, owner_id).await?;
        let snapshot = self
            .backend
            .login_with_persist(
                started.url.as_str(),
                mobile,
                credential,
                |canonical_url, user_id| {
                    let row = ConnectionRow {
                        server_url: canonical_url.to_owned(),
                        mobile: mobile.to_owned(),
                        user_id: Some(user_id.to_owned()),
                        auto_connect: true,
                    };
                    async move { storage::upsert_connection(db, owner_id, &row).await }
                },
            )
            .await?;
        self.restore_attempted.store(true, Ordering::SeqCst);

        Ok(ServerSession::from_snapshot(snapshot))
    }

    pub async fn logout(
        &self,
        context: &ExecutionContext,
        input: ServerLogoutInput,
    ) -> Result<ServerLogoutResult, AppError> {
        let owner_id = owner(context)?;
        let started = self.started()?;
        let db = &started.db;
        let expected_session_id = input
            .session_id
            .as_deref()
            .map(BackendClient::parse_session_id)
            .transpose()?;
        // 在等待任何持久化或续期锁之前立即登记退出意图，阻断后续普通请求与在途续期发布。
        let target = self.backend.begin_logout_intent(expected_session_id)?;
        let _guard = self.restore_lock.lock().await;
        let (record, load_error) = match self.read_connection(started, owner_id).await {
            Ok(record) => (record, None),
            Err(error) => (None, Some(error)),
        };
        let remembered = record
            .as_ref()
            .filter(|row| row.server_url == started.url.as_str())
            .map(|row| RememberedConnection {
                server_url: row.server_url.as_str(),
                mobile: row.mobile.as_str(),
                user_id: row.user_id.as_deref(),
            });
        let cleanup = self
            .backend
            .logout_session(Some(target), remembered)
            .await?;
        self.restore_attempted.store(true, Ordering::SeqCst);
        let auto_connect_error = match record.as_ref().filter(|row| row.auto_connect) {
            Some(row) => storage::disable_auto_connect(db, owner_id, row).await.err(),
            None => None,
        };
        // 无活动会话且读取本地连接记录失败时，连记住的刷新凭据键都无法定位，不能声称凭据已清干净。
        let secret_failed =
            cleanup.secret_error.is_some() || (!cleanup.had_active_session && load_error.is_some());
        let persistence_failed = load_error.is_some() || auto_connect_error.is_some();
        match (secret_failed, persistence_failed) {
            (false, false) => Ok(if cleanup.remote_confirmed {
                ServerLogoutResult::RemoteConfirmed
            } else {
                ServerLogoutResult::RemoteUnconfirmed
            }),
            (true, false) => Err(AppError::new(LOGOUT_SECRET_CLEANUP_FAILED)),
            (false, true) => Err(AppError::new(LOGOUT_PERSISTENCE_FAILED)),
            (true, true) => Err(AppError::new(LOGOUT_CLEANUP_INCOMPLETE)),
        }
    }

    fn started(&self) -> Result<&Started, AppError> {
        self.started
            .get()
            .ok_or_else(|| AppError::new(INTERNAL_UNEXPECTED))
    }

    fn connected_status(
        snapshot: BackendSessionSnapshot,
        record: Option<&ConnectionRow>,
    ) -> ServerSessionStatus {
        ServerSessionStatus {
            state: ServerSessionState::Connected,
            session: Some(ServerSession::from_snapshot(snapshot)),
            remembered_mobile: record.map(|row| row.mobile.clone()),
            expired_reason: None,
            webview_origin: webview_origin().to_owned(),
        }
    }

    fn disconnected_status(
        record: Option<&ConnectionRow>,
        expired_reason: Option<SessionExpiredNotice>,
    ) -> ServerSessionStatus {
        ServerSessionStatus {
            state: ServerSessionState::Disconnected,
            session: None,
            remembered_mobile: record.map(|row| row.mobile.clone()),
            expired_reason,
            webview_origin: webview_origin().to_owned(),
        }
    }
}

fn owner(context: &ExecutionContext) -> Result<Id, AppError> {
    match context.actor {
        Actor::User(id) => Ok(id),
        Actor::System => Err(AppError::new(INTERNAL_UNEXPECTED)),
    }
}

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

fn is_valid_mobile(value: &str) -> bool {
    let bytes = value.as_bytes();
    bytes.len() == 11
        && bytes[0] == b'1'
        && (b'3'..=b'9').contains(&bytes[1])
        && bytes[2..].iter().all(u8::is_ascii_digit)
}

fn validate_mobile(raw: &str) -> Result<&str, AppError> {
    let trimmed = raw.trim();
    if !is_valid_mobile(trimmed) {
        return Err(invalid("mobile"));
    }
    Ok(trimmed)
}

fn validate_sms_code(raw: &str) -> Result<&str, AppError> {
    let code = raw.trim();
    if !(4..=6).contains(&code.len()) || !code.bytes().all(|b| b.is_ascii_digit()) {
        return Err(invalid("code"));
    }
    Ok(code)
}

fn validate_optional_verification(raw: Option<String>) -> Result<Option<String>, AppError> {
    match raw {
        Some(value) => {
            let trimmed = value.trim();
            if trimmed.is_empty()
                || trimmed.chars().count() > 2048
                || trimmed.chars().any(char::is_control)
            {
                Err(invalid("verification"))
            } else {
                Ok(Some(trimmed.to_owned()))
            }
        }
        None => Ok(None),
    }
}

fn validate_password(raw: String, path: &'static str) -> Result<SecretString, AppError> {
    if raw.is_empty() || raw.contains('\0') {
        return Err(invalid(path));
    }
    Ok(SecretString::from(raw))
}

fn is_terminal_restore_error(code: ErrorCode) -> bool {
    matches!(
        code,
        ORIGIN_DENIED | SESSION_EXPIRED | USER_DISABLED | SECRET_NOT_FOUND
    )
}

// 数据库错误的 source 可能带着用户写的内容，不能进运行日志，只保留错误码。
pub(crate) fn safe(error: AppError) -> AppError {
    if error.source().is_some() {
        AppError::new(error.code())
    } else {
        error
    }
}

#[cfg(test)]
mod tests;
