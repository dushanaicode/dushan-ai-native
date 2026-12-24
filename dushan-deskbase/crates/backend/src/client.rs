//! 后端 HTTP 客户端、内存会话与刷新令牌单飞续期状态机。

use std::{
    fmt,
    future::Future,
    sync::{Arc, Mutex, MutexGuard},
    time::Duration,
};

use deskbase_framework::{
    error::{AppError, ErrorCode, INPUT_INVALID, INTERNAL_UNEXPECTED},
    secret::{CredentialBackend, SECRET_NOT_FOUND, SecretStore},
    time::Timestamp,
};
use reqwest::{
    Method, StatusCode,
    header::{AUTHORIZATION, COOKIE, HeaderMap, HeaderValue, ORIGIN},
};
use secrecy::{ExposeSecret, SecretString};
use serde::{Deserialize, Serialize, de::DeserializeOwned};

use crate::{
    avatar,
    cookie::{
        RefreshCookie, RefreshCookieOwner, StoredRefreshCookie, cookie_header_value, decode_cookie,
        encode_cookie, extract_refresh_cookie, refresh_secret_key,
    },
    error::{
        ApiResponse, NOT_FOUND, ORIGIN_DENIED, PROTOCOL_INVALID, SESSION_EXPIRED, USER_DISABLED,
        connect_failed, is_token_failure_code, map_business_error, map_http_status_error,
        map_transport_error,
    },
    origin::webview_origin,
    types::{
        BackendSessionSnapshot, BackendUser, CaptchaPurpose, PasswordPolicy, ServerCaptcha,
        SessionExpiredKind, SessionExpiredNotice,
    },
    url::ServerUrl,
    user_agent::{build_user_agent, default_user_agent},
};

const DESKTOP_TERMINAL: &str = "40";
const DEFAULT_CONNECT_TIMEOUT: Duration = Duration::from_secs(10);
const DEFAULT_REQUEST_TIMEOUT: Duration = Duration::from_secs(30);
const DEFAULT_AVATAR_CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const DEFAULT_AVATAR_REQUEST_TIMEOUT: Duration = Duration::from_secs(10);
/// 远端后端 API JSON/文本响应允许的最大字节数（4 MiB）。
pub const MAX_RESPONSE_BYTES: usize = 4 * 1024 * 1024;
const INITIAL_RESPONSE_CAPACITY: usize = 64 * 1024;

/// 用于持久化保存后端刷新令牌的本机机密存储类型别名。
pub type BackendSecrets = SecretStore<Box<dyn CredentialBackend + Send + Sync>>;

type SessionExpiredListener = Arc<dyn Fn(SessionExpiredNotice) + Send + Sync>;

/// 面向远端 ai-native 后端的共享 HTTP 客户端。
///
/// 负责登录登出、会话恢复、带 Bearer 令牌的 JSON 请求，以及访问令牌过期时的单飞续期与重试。
#[derive(Clone)]
pub struct BackendClient {
    http: reqwest::Client,
    avatar_http: reqwest::Client,
    cross_origin_avatar_http: reqwest::Client,
    secrets: Arc<BackendSecrets>,
    state: Arc<Mutex<ClientState>>,
    refresh_lock: Arc<tokio::sync::Mutex<()>>,
}

impl fmt::Debug for BackendClient {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("BackendClient")
            .finish_non_exhaustive()
    }
}

/// 本地持久化的上次连接信息，用于在无内存会话时核验并清理记住的刷新凭据。
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct RememberedConnection<'a> {
    pub server_url: &'a str,
    pub mobile: &'a str,
    pub user_id: Option<&'a str>,
}

/// 主动退出完成内存清理后的远端撤销与本机凭据删除结果。
#[derive(Debug)]
pub struct LogoutCleanup {
    /// 本次退出前内存里是否存在活动会话（存在时已按该会话自带的凭据键执行删除）。
    pub had_active_session: bool,
    /// 远端注销是否已获得服务端明确确认；网络失败或无内存会话且无法核验凭据归属时为 `false`。
    pub remote_confirmed: bool,
    /// 若删除本机刷新令牌凭据失败（非缺失），返回对应的存储错误。
    pub secret_error: Option<AppError>,
}

#[derive(Default)]
struct ClientState {
    session: Option<ActiveSession>,
    expired_notice: Option<SessionExpiredNotice>,
    listeners: Vec<SessionExpiredListener>,
    session_seq: u64,
    generation_seq: u64,
    epoch: u64,
    logout_waiting_without_session: bool,
    pending_restore_revocation: Option<PendingRestoreRevocation>,
    last_logout: Option<LastLogoutRecord>,
}

impl ClientState {
    fn active_session(&self) -> Option<&ActiveSession> {
        self.session.as_ref().filter(|item| !item.logging_out)
    }

    fn active_session_mut(&mut self) -> Option<&mut ActiveSession> {
        self.session.as_mut().filter(|item| !item.logging_out)
    }
}

struct ActiveSession {
    session_id: u64,
    generation: u64,
    server_url: ServerUrl,
    login_mobile: String,
    access_token: SecretString,
    expires_time: i64,
    refresh_key: String,
    snapshot: BackendSessionSnapshot,
    logging_out: bool,
    // 退出意图立即唤醒订阅。会话替换和过期会直接丢弃发送端。
    ended: tokio::sync::watch::Sender<()>,
    // 只属于当前会话的 generation。轮换结果未知时，HTTP、实时连接和登出共用此记录。
    unconfirmed_rotation: Option<ErrorCode>,
    revocation_handoff: Option<RevocationCredentials>,
}

struct RevocationCredentials {
    access_token: SecretString,
    refresh_cookie: Option<RefreshCookie>,
}

struct PendingRestoreRevocation {
    server_url: ServerUrl,
    refresh_key: String,
    access_token: SecretString,
    refresh_cookie: Option<RefreshCookie>,
}

#[derive(Clone, Debug)]
struct LastLogoutRecord {
    session_id: Option<u64>,
    remembered_key: Option<String>,
    remote_confirmed: bool,
}

struct ActiveLogoutContext {
    session_id: u64,
    url: ServerUrl,
    login_mobile: String,
    refresh_key: String,
    expected_user_id: String,
    initial_token: SecretString,
    expires_time: i64,
    rotation_uncertain: bool,
    handoff: Option<RevocationCredentials>,
}

struct RestoredSessionCommit {
    initial_epoch: u64,
    url: ServerUrl,
    mobile: String,
    refresh_key: String,
    access_token: SecretString,
    expires_time: i64,
    member: BackendUser,
    rotated_cookie: Option<RefreshCookie>,
    fallback_cookie: RefreshCookie,
    encoded_rotated: Option<SecretString>,
}

struct RefreshedTokensCommit {
    expected_session_id: u64,
    url: ServerUrl,
    refresh_key: String,
    expected_user_id: String,
    new_access_token: SecretString,
    expires_time: i64,
    rotated_cookie: Option<RefreshCookie>,
    encoded_rotated: Option<SecretString>,
}

struct RequestFailure {
    error: AppError,
    token_failure: bool,
    http_status: Option<StatusCode>,
    business_code: Option<i64>,
}

enum RefreshCookieLoad {
    Present(StoredRefreshCookie),
    Missing,
    Corrupt,
    StorageFailed,
}

enum PreviousSecret {
    Present(SecretString),
    Missing,
    Unreadable,
}

/// 仅登录入口和请求体不同，两种登录共用主体核验、凭据与会话提交。
pub enum LoginCredential<'a> {
    /// 密码登录，服务器要求时附加一次性拼图凭证。
    Password {
        /// 会员密码。
        password: &'a SecretString,
        /// 已通过验证的登录凭证。
        verification: Option<&'a str>,
    },
    /// 短信登录码。
    Sms(&'a str),
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct LoginBody<'a> {
    mobile: &'a str,
    password: &'a str,
    #[serde(skip_serializing_if = "Option::is_none")]
    verification: Option<&'a str>,
}

#[derive(Deserialize)]
struct PuzzleChallenge {
    provider: String,
    token: String,
    purpose: CaptchaPurpose,
    data: PuzzleData,
}

#[derive(Deserialize)]
struct PuzzleData {
    width: u16,
    height: u16,
    piece_width: u16,
    image: String,
    piece: String,
}

#[derive(Deserialize)]
struct PuzzleVerification {
    purpose: CaptchaPurpose,
    verification: String,
}

fn valid_captcha_token(value: &str) -> bool {
    value.len() == 43
        && value
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'-' | b'_'))
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct LoginResp {
    deletion_cancelled: bool,
    user_id: String,
    access_token: String,
    expires_time: i64,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
struct BackendUserWire {
    id: String,
    #[serde(default)]
    mobile: Option<String>,
    #[serde(default)]
    nickname: Option<String>,
    #[serde(default)]
    avatar: Option<String>,
}

impl BackendUserWire {
    fn into_user(self, avatar_data_url: Option<String>) -> BackendUser {
        BackendUser {
            id: self.id,
            mobile: self.mobile,
            nickname: self.nickname,
            avatar: self.avatar,
            avatar_data_url,
        }
    }
}

impl BackendClient {
    /// 使用默认产品标识与超时（连接 10 秒、请求 30 秒）创建后端客户端。
    ///
    /// 底层 HTTP 客户端初始化失败时返回 [`INTERNAL_UNEXPECTED`]。
    pub fn new(secrets: Arc<BackendSecrets>) -> Result<Self, AppError> {
        Self::build_with(
            secrets,
            DEFAULT_CONNECT_TIMEOUT,
            DEFAULT_REQUEST_TIMEOUT,
            default_user_agent(),
        )
    }

    /// 使用宿主传入的产品名与版本号构造 `User-Agent` 并创建后端客户端。
    ///
    /// 底层 HTTP 客户端初始化失败时返回 [`INTERNAL_UNEXPECTED`]。
    pub fn with_identity(
        secrets: Arc<BackendSecrets>,
        product_name: &str,
        version: &str,
    ) -> Result<Self, AppError> {
        Self::build_with(
            secrets,
            DEFAULT_CONNECT_TIMEOUT,
            DEFAULT_REQUEST_TIMEOUT,
            build_user_agent(product_name, version),
        )
    }

    /// 使用自定义连接超时与请求超时创建后端客户端，关闭自动重定向与系统代理。
    ///
    /// 底层 HTTP 客户端构建失败时返回 [`INTERNAL_UNEXPECTED`]。
    pub fn with_timeout(
        secrets: Arc<BackendSecrets>,
        connect_timeout: Duration,
        request_timeout: Duration,
    ) -> Result<Self, AppError> {
        Self::build_with(
            secrets,
            connect_timeout,
            request_timeout,
            default_user_agent(),
        )
    }

    fn build_with(
        secrets: Arc<BackendSecrets>,
        connect_timeout: Duration,
        request_timeout: Duration,
        user_agent: String,
    ) -> Result<Self, AppError> {
        if rustls::crypto::CryptoProvider::get_default().is_none() {
            let _ = rustls::crypto::ring::default_provider().install_default();
        }
        let avatar_connect_timeout = connect_timeout.min(DEFAULT_AVATAR_CONNECT_TIMEOUT);
        let avatar_request_timeout = request_timeout.min(DEFAULT_AVATAR_REQUEST_TIMEOUT);
        let http = reqwest::Client::builder()
            .user_agent(user_agent.clone())
            .connect_timeout(connect_timeout)
            .timeout(request_timeout)
            .redirect(reqwest::redirect::Policy::none())
            .no_proxy()
            .build()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
        let avatar_http = reqwest::Client::builder()
            .user_agent(user_agent.clone())
            .connect_timeout(avatar_connect_timeout)
            .timeout(avatar_request_timeout)
            .redirect(reqwest::redirect::Policy::none())
            .no_proxy()
            .build()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
        let cross_origin_avatar_http = reqwest::Client::builder()
            .user_agent(user_agent)
            .connect_timeout(avatar_connect_timeout)
            .timeout(avatar_request_timeout)
            .redirect(reqwest::redirect::Policy::none())
            .no_proxy()
            .dns_resolver(avatar::public_unicast_dns_resolver())
            .build()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?;
        Ok(Self {
            http,
            avatar_http,
            cross_origin_avatar_http,
            secrets,
            state: Arc::default(),
            refresh_lock: Arc::default(),
        })
    }

    /// 解析并校验外部传入的本地会话标识（正整数十进制字符串）。
    pub fn parse_session_id(raw: &str) -> Result<u64, AppError> {
        let trimmed = raw.trim();
        if trimmed.is_empty() || !trimmed.bytes().all(|byte| byte.is_ascii_digit()) {
            return Err(AppError::new(INPUT_INVALID).with_param("path", "sessionId"));
        }
        let parsed = trimmed
            .parse::<u64>()
            .map_err(|_| AppError::new(INPUT_INVALID).with_param("path", "sessionId"))?;
        if parsed == 0 {
            return Err(AppError::new(INPUT_INVALID).with_param("path", "sessionId"));
        }
        Ok(parsed)
    }

    /// 核验当前活动会话与 `expected_session_id` 一致，并返回其服务根地址与主体编号。
    ///
    /// 未登录或活动会话已切换时返回 [`SESSION_EXPIRED`]。
    pub fn require_session(
        &self,
        expected_session_id: u64,
    ) -> Result<(ServerUrl, String), AppError> {
        let state = self.lock_state()?;
        let Some(session) = state
            .active_session()
            .filter(|item| item.session_id == expected_session_id)
        else {
            return Err(AppError::new(SESSION_EXPIRED));
        };
        Ok((session.server_url.clone(), session.snapshot.user.id.clone()))
    }

    pub fn session_end(&self, id: u64) -> Result<tokio::sync::watch::Receiver<()>, AppError> {
        self.lock_state()?
            .active_session()
            .filter(|s| s.session_id == id)
            .map(|s| s.ended.subscribe())
            .ok_or_else(|| AppError::new(SESSION_EXPIRED))
    }

    pub(crate) async fn refresh_chat_session(
        &self,
        id: u64,
        generation: u64,
        retries: &mut u32,
    ) -> Result<(), AppError> {
        // 4001 后先恢复认证再重新签票。退避期间别的模块续期成功则直接沿用新代次。
        loop {
            match self.refresh_if_needed(id, generation).await {
                Err(error) if retryable_refresh(&error) && crate::chat::backoff(retries).await => {}
                result => return result.map(|_| ()),
            }
        }
    }

    /// 核验资料应答中的主体编号与指定会话一致。
    ///
    /// 会话已切换时返回 [`SESSION_EXPIRED`]，应答主体为空或与当前会话不符时返回 [`PROTOCOL_INVALID`]。
    pub fn verify_session_user(
        &self,
        expected_session_id: u64,
        returned_user_id: &str,
    ) -> Result<(), AppError> {
        let (_, expected_user_id) = self.require_session(expected_session_id)?;
        validate_matching_subject(&expected_user_id, returned_user_id)
    }

    /// 查询目标服务器的会员密码策略；仅当服务端明确返回端点 404 时返回 `Ok(None)`。
    ///
    /// 地址无效或请求失败（含映射为 NOT_FOUND 的业务错误）时返回对应的 `backend.*` 错误码。
    pub async fn password_policy(
        &self,
        server_url: &str,
    ) -> Result<Option<PasswordPolicy>, AppError> {
        let url = ServerUrl::parse(server_url)?;
        match self
            .send_public_get::<PasswordPolicy>(&url, "/member/auth/password-policy")
            .await
        {
            Ok((_, policy)) => Ok(Some(policy)),
            Err(failure)
                if failure.error.code() == NOT_FOUND
                    && failure.http_status == Some(StatusCode::NOT_FOUND)
                    && matches!(failure.business_code, None | Some(404)) =>
            {
                Ok(None)
            }
            Err(failure) => Err(failure.error),
        }
    }

    /// 公开拼图接口在 system 路由下，始终使用同一规范服务根地址且不附带会话。
    pub async fn captcha_get(
        &self,
        url: &ServerUrl,
        purpose: CaptchaPurpose,
    ) -> Result<ServerCaptcha, AppError> {
        let request = self
            .http
            .post(format!("{}/admin-api/system/captcha/get", url.as_str()))
            .json(&serde_json::json!({ "purpose": purpose }));
        let (_, challenge) = self
            .send_request::<PuzzleChallenge>(request)
            .await
            .map_err(|failure| failure.error)?;
        let data = challenge.data;
        if challenge.provider != "block_puzzle"
            || challenge.purpose != purpose
            || !valid_captcha_token(&challenge.token)
            || (data.width, data.height) != (320, 160)
            || !(1..320).contains(&data.piece_width)
            || data.image.is_empty()
            || data.piece.is_empty()
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(ServerCaptcha {
            challenge_id: challenge.token,
            image: data.image,
            piece: data.piece,
            piece_width: data.piece_width,
        })
    }

    /// 按原图横坐标验证滑块，凭证只能用于同一用途的一次请求。
    pub async fn captcha_check(
        &self,
        url: &ServerUrl,
        purpose: CaptchaPurpose,
        challenge_id: &str,
        x: u16,
    ) -> Result<String, AppError> {
        if !valid_captcha_token(challenge_id) || x >= 320 {
            return Err(AppError::new(INPUT_INVALID));
        }
        let request = self.http.post(format!("{}/admin-api/system/captcha/check", url.as_str()))
            .json(&serde_json::json!({
                "purpose": purpose, "challengeId": challenge_id, "answer": { "points": [{ "x": x, "y": 0 }] }
            }));
        let (_, result) = self
            .send_request::<PuzzleVerification>(request)
            .await
            .map_err(|failure| failure.error)?;
        if result.purpose != purpose || !valid_captcha_token(&result.verification) {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(result.verification)
    }

    /// 发送会员登录或重置密码短信，返回验证码位数。
    pub async fn send_sms_code(
        &self,
        url: &ServerUrl,
        mobile: &str,
        purpose: CaptchaPurpose,
        verification: Option<&str>,
    ) -> Result<u32, AppError> {
        let scene = match purpose {
            CaptchaPurpose::Login => 1,
            CaptchaPurpose::PasswordReset => 4,
        };
        let mut body = serde_json::json!({ "mobile": mobile, "scene": scene });
        if let Some(token) = verification {
            body["verification"] = token.into();
        }
        let request = self
            .http
            .post(url.app_api_url("/member/auth/send-sms-code"))
            .json(&body);
        let (_, length) = self
            .send_request::<u32>(request)
            .await
            .map_err(|failure| failure.error)?;
        if !(4..=6).contains(&length) {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(length)
    }

    /// 用短信验证码重置密码，不发布登录会话。
    pub async fn reset_password(
        &self,
        url: &ServerUrl,
        mobile: &str,
        code: &str,
        password: &SecretString,
    ) -> Result<(), AppError> {
        let request = self.http.put(url.app_api_url("/member/user/reset-password"))
            .json(&serde_json::json!({ "mobile": mobile, "code": code, "password": password.expose_secret() }));
        let (_, confirmed) = self
            .send_request::<bool>(request)
            .await
            .map_err(|failure| failure.error)?;
        if !confirmed {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    /// 以会员手机号和密码登录远端服务器，核对刷新 Cookie 与会员资料主体一致后再持久化凭据并发布内存会话。
    ///
    /// 地址非法、缺少刷新 Cookie、主体不一致、凭证错误或会员资料拉取失败时返回错误，不写入凭据也不发布会话。
    pub async fn login(
        &self,
        server_url: &str,
        mobile: &str,
        password: &SecretString,
        verification: Option<&str>,
    ) -> Result<BackendSessionSnapshot, AppError> {
        self.login_with_persist(
            server_url,
            mobile,
            LoginCredential::Password {
                password,
                verification,
            },
            |_, _| std::future::ready(Ok(())),
        )
        .await
    }

    /// 以会员手机号和密码或短信验证码登录远端服务器，先完成网络核验、凭据写入与调用方持久化回调，确认全部成功后再发布内存会话。
    ///
    /// 持久化回调失败时回滚本次凭据写入并保持原内存会话不变，避免失败登录残留可用身份。
    pub async fn login_with_persist<F, Fut>(
        &self,
        server_url: &str,
        mobile: &str,
        credential: LoginCredential<'_>,
        persist: F,
    ) -> Result<BackendSessionSnapshot, AppError>
    where
        F: FnOnce(&str, &str) -> Fut,
        Fut: Future<Output = Result<(), AppError>>,
    {
        let url = ServerUrl::parse(server_url)?;
        let request = match credential {
            LoginCredential::Password {
                password,
                verification,
            } => self
                .http
                .post(url.app_api_url("/member/auth/login"))
                .json(&LoginBody {
                    mobile,
                    password: password.expose_secret(),
                    verification,
                }),
            LoginCredential::Sms(code) => self
                .http
                .post(url.app_api_url("/member/auth/sms-login"))
                .json(&serde_json::json!({ "mobile": mobile, "code": code })),
        };
        let (headers, login_resp) = self
            .send_request::<LoginResp>(request)
            .await
            .map_err(|failure| failure.error)?;
        validate_login_resp(&login_resp)?;

        let Some(cookie) = extract_refresh_cookie(&headers) else {
            return Err(AppError::new(PROTOCOL_INVALID));
        };

        let access_token = SecretString::from(login_resp.access_token);
        let member_wire = self
            .send_authed_json::<(), BackendUserWire>(
                &url,
                Method::GET,
                "/member/user/get",
                None,
                &access_token,
            )
            .await
            .map_err(|failure| failure.error)?;
        validate_matching_subject(&login_resp.user_id, &member_wire.id)?;

        let cookie_owner = RefreshCookieOwner {
            server_url: url.as_str().to_owned(),
            mobile: mobile.to_owned(),
            user_id: member_wire.id.clone(),
        };
        let encoded_cookie = encode_cookie(&cookie, &cookie_owner)?;

        let avatar_data_url = self
            .fetch_avatar_data_url(member_wire.avatar.as_deref(), &url)
            .await;
        let member = member_wire.into_user(avatar_data_url);

        let refresh_key = refresh_secret_key(url.as_str(), mobile);
        let _refresh_guard = self.refresh_lock.lock().await;
        let previous_secret = match self.secrets.get(&refresh_key) {
            Ok(secret) => PreviousSecret::Present(secret),
            Err(error) if error.code() == SECRET_NOT_FOUND => PreviousSecret::Missing,
            Err(_) => PreviousSecret::Unreadable,
        };
        self.secrets.set(&refresh_key, &encoded_cookie)?;
        if let Err(error) = persist(url.as_str(), &member.id).await {
            self.rollback_refresh_secret(&refresh_key, previous_secret);
            return Err(error);
        }

        let now = Timestamp::now();
        let snapshot = {
            let mut state = self.lock_state()?;
            state.session_seq = state.session_seq.saturating_add(1);
            state.generation_seq = state.generation_seq.saturating_add(1);
            state.epoch = state.epoch.saturating_add(1);
            let session_id = state.session_seq;
            let generation = state.generation_seq;
            let mut snapshot = build_snapshot(session_id, &url, member, now, None, 0);
            snapshot.deletion_cancelled = login_resp.deletion_cancelled;
            state.session = Some(ActiveSession {
                session_id,
                generation,
                server_url: url,
                login_mobile: mobile.to_owned(),
                access_token,
                expires_time: login_resp.expires_time,
                refresh_key,
                snapshot: snapshot.clone(),
                logging_out: false,
                ended: tokio::sync::watch::channel(()).0,
                unconfirmed_rotation: None,
                revocation_handoff: None,
            });
            state.expired_notice = None;
            state.logout_waiting_without_session = false;
            state.pending_restore_revocation = None;
            state.last_logout = None;
            snapshot
        };
        Ok(snapshot)
    }

    /// 仅在连接记录、凭据与远端应答的主体一致时恢复会话，临时网络错误不清理凭据。
    pub async fn restore_session_for_subject(
        &self,
        server_url: &str,
        mobile: &str,
        expected_user_id: &str,
    ) -> Result<BackendSessionSnapshot, AppError> {
        let url = ServerUrl::parse(server_url)?;
        if !is_valid_subject_id(expected_user_id) {
            return Err(AppError::new(SESSION_EXPIRED));
        }
        let initial_epoch = {
            let state = self.lock_state()?;
            if state.logout_waiting_without_session
                || state
                    .session
                    .as_ref()
                    .is_some_and(|session| session.logging_out)
            {
                return Err(AppError::new(SESSION_EXPIRED));
            }
            state.epoch
        };
        let refresh_key = refresh_secret_key(url.as_str(), mobile);
        let stored = self
            .load_restore_cookie(initial_epoch, &url, mobile, expected_user_id, &refresh_key)
            .await?;

        let (headers, login_resp) = match self.call_refresh_endpoint(&url, &stored.cookie).await {
            Ok(result) => result,
            Err(failure) => {
                let error = failure.error;
                if error.code() == ORIGIN_DENIED {
                    self.record_restore_failure(initial_epoch, None, origin_denied_notice())
                        .await?;
                } else if is_invalid_refresh_error(&error) {
                    self.record_restore_failure(
                        initial_epoch,
                        Some(&refresh_key),
                        token_expired_notice(),
                    )
                    .await?;
                }
                return Err(error);
            }
        };
        validate_login_resp(&login_resp)?;
        validate_matching_subject(&stored.owner.user_id, &login_resp.user_id)?;

        let rotated_cookie = extract_refresh_cookie(&headers);
        let access_token = SecretString::from(login_resp.access_token);
        if self.handoff_aborted_restore_if_needed(
            initial_epoch,
            &url,
            &refresh_key,
            &access_token,
            rotated_cookie.as_ref(),
            &stored.cookie,
        )? {
            return Err(AppError::new(SESSION_EXPIRED));
        }

        let member_wire = match self
            .send_authed_json::<(), BackendUserWire>(
                &url,
                Method::GET,
                "/member/user/get",
                None,
                &access_token,
            )
            .await
        {
            Ok(user) => user,
            Err(failure) => {
                let error = failure.error;
                if is_invalid_refresh_error(&error) {
                    self.record_restore_failure(
                        initial_epoch,
                        Some(&refresh_key),
                        token_expired_notice(),
                    )
                    .await?;
                }
                return Err(error);
            }
        };
        validate_matching_subject(&login_resp.user_id, &member_wire.id)?;

        let encoded_rotated = rotated_cookie
            .as_ref()
            .map(|new_cookie| {
                encode_cookie(
                    new_cookie,
                    &RefreshCookieOwner {
                        server_url: url.as_str().to_owned(),
                        mobile: mobile.to_owned(),
                        user_id: member_wire.id.clone(),
                    },
                )
            })
            .transpose()?;

        let avatar_data_url = self
            .fetch_avatar_data_url(member_wire.avatar.as_deref(), &url)
            .await;
        let member = member_wire.into_user(avatar_data_url);

        self.commit_restored_session(RestoredSessionCommit {
            initial_epoch,
            url,
            mobile: mobile.to_owned(),
            refresh_key,
            access_token,
            expires_time: login_resp.expires_time,
            member,
            rotated_cookie,
            fallback_cookie: stored.cookie,
            encoded_rotated,
        })
        .await
    }

    async fn load_restore_cookie(
        &self,
        initial_epoch: u64,
        url: &ServerUrl,
        mobile: &str,
        expected_user_id: &str,
        refresh_key: &str,
    ) -> Result<StoredRefreshCookie, AppError> {
        match self.secrets.get(refresh_key) {
            Ok(secret) => match decode_cookie(&secret) {
                Ok(stored)
                    if cookie_owner_matches(&stored.owner, url, mobile, expected_user_id) =>
                {
                    Ok(stored)
                }
                Ok(_) | Err(_) => {
                    self.record_restore_failure(
                        initial_epoch,
                        Some(refresh_key),
                        token_expired_notice(),
                    )
                    .await?;
                    Err(AppError::new(SESSION_EXPIRED))
                }
            },
            Err(error) if error.code() == SECRET_NOT_FOUND => {
                self.record_restore_failure(initial_epoch, None, token_expired_notice())
                    .await?;
                Err(AppError::new(SESSION_EXPIRED))
            }
            Err(error) => Err(error),
        }
    }

    async fn commit_restored_session(
        &self,
        commit: RestoredSessionCommit,
    ) -> Result<BackendSessionSnapshot, AppError> {
        let RestoredSessionCommit {
            initial_epoch,
            url,
            mobile,
            refresh_key,
            access_token,
            expires_time,
            member,
            rotated_cookie,
            fallback_cookie,
            encoded_rotated,
        } = commit;
        let _refresh_guard = self.refresh_lock.lock().await;
        if self.handoff_aborted_restore_if_needed(
            initial_epoch,
            &url,
            &refresh_key,
            &access_token,
            rotated_cookie.as_ref(),
            &fallback_cookie,
        )? {
            return Err(AppError::new(SESSION_EXPIRED));
        }
        if let Some(encoded) = encoded_rotated {
            self.secrets.set(&refresh_key, &encoded)?;
        }

        let now = Timestamp::now();
        let snapshot = {
            let mut state = self.lock_state()?;
            if state.epoch != initial_epoch {
                if state.logout_waiting_without_session {
                    state.pending_restore_revocation = Some(PendingRestoreRevocation {
                        server_url: url,
                        refresh_key,
                        access_token,
                        refresh_cookie: rotated_cookie.or(Some(fallback_cookie)),
                    });
                }
                return Err(AppError::new(SESSION_EXPIRED));
            }
            state.session_seq = state.session_seq.saturating_add(1);
            state.generation_seq = state.generation_seq.saturating_add(1);
            state.epoch = state.epoch.saturating_add(1);
            let session_id = state.session_seq;
            let generation = state.generation_seq;
            let snapshot = build_snapshot(session_id, &url, member, now, Some(now), 1);
            state.session = Some(ActiveSession {
                session_id,
                generation,
                server_url: url.clone(),
                login_mobile: mobile,
                access_token,
                expires_time,
                refresh_key,
                snapshot: snapshot.clone(),
                logging_out: false,
                ended: tokio::sync::watch::channel(()).0,
                unconfirmed_rotation: None,
                revocation_handoff: None,
            });
            state.expired_notice = None;
            state.logout_waiting_without_session = false;
            state.pending_restore_revocation = None;
            state.last_logout = None;
            snapshot
        };
        tracing::info!(
            server = %url.as_str(),
            refresh_count = 1u32,
            "backend access token refreshed"
        );
        Ok(snapshot)
    }

    fn handoff_aborted_restore_if_needed(
        &self,
        initial_epoch: u64,
        url: &ServerUrl,
        refresh_key: &str,
        access_token: &SecretString,
        rotated_cookie: Option<&RefreshCookie>,
        fallback_cookie: &RefreshCookie,
    ) -> Result<bool, AppError> {
        let mut state = self.lock_state()?;
        if state.epoch == initial_epoch {
            return Ok(false);
        }
        if state.logout_waiting_without_session {
            let cookie = match rotated_cookie {
                Some(cookie) => cookie,
                None => fallback_cookie,
            };
            state.pending_restore_revocation = Some(PendingRestoreRevocation {
                server_url: url.clone(),
                refresh_key: refresh_key.to_owned(),
                access_token: access_token.clone(),
                refresh_cookie: Some(RefreshCookie {
                    name: cookie.name.clone(),
                    value: cookie.value.clone(),
                }),
            });
        }
        Ok(true)
    }

    /// 主动以单飞锁刷新当前会话的访问令牌，成功后返回新的令牌代数编号。
    ///
    /// 当前无活动会话或刷新失败时返回错误，并在终态失效时清理会话且触发过期监听器。
    pub async fn refresh_access_token(&self) -> Result<u64, AppError> {
        let (session_id, generation) = {
            let state = self.lock_state()?;
            let Some(session) = state.active_session() else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            (session.session_id, session.generation)
        };
        self.refresh_if_needed(session_id, generation).await
    }

    /// 向 `{server_url}/app-api{path}` 发起携带当前 Bearer 令牌的 JSON 请求并解包业务响应。
    ///
    /// 遇到令牌失效类错误时自动单飞续期并重试一次；未登录或续期后仍失效时返回错误并标记会话过期。
    pub async fn request_json<Req: Serialize + Sync, Resp: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&Req>,
    ) -> Result<Resp, AppError> {
        self.request_json_with_session(method, path, body)
            .await
            .map(|(_, _, _, data)| data)
    }

    /// 以当前活动会话发起 JSON 请求，并返回该次请求绑定的 `(session_id, server_url, user_id, data)`。
    pub async fn request_json_with_session<Req: Serialize + Sync, Resp: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&Req>,
    ) -> Result<(u64, ServerUrl, String, Resp), AppError> {
        let (session_id, user_id) = {
            let state = self.lock_state()?;
            let Some(session) = state.active_session() else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            (session.session_id, session.snapshot.user.id.clone())
        };
        let (server_url, data) = self
            .request_json_for_session(session_id, method, path, body)
            .await?;
        Ok((session_id, server_url, user_id, data))
    }

    /// 绑定指定 `expected_session_id` 发起 JSON 请求；若当前会话已切换或正在退出则直接返回 [`SESSION_EXPIRED`]。
    pub async fn request_json_for_session<Req: Serialize + Sync, Resp: DeserializeOwned>(
        &self,
        expected_session_id: u64,
        method: Method,
        path: &str,
        body: Option<&Req>,
    ) -> Result<(ServerUrl, Resp), AppError> {
        self.request_json_with_generation(expected_session_id, method, path, body)
            .await
            .map(|(url, _, data)| (url, data))
    }

    /// 绑定实际成功的那次请求使用的令牌代次，不能在收到响应后再读当前代次。
    pub(crate) async fn request_json_with_generation<
        Req: Serialize + Sync,
        Resp: DeserializeOwned,
    >(
        &self,
        expected_session_id: u64,
        method: Method,
        path: &str,
        body: Option<&Req>,
    ) -> Result<(ServerUrl, u64, Resp), AppError> {
        let (generation, url, access_token, refresh_key) = {
            let state = self.lock_state()?;
            let Some(session) = state
                .active_session()
                .filter(|item| item.session_id == expected_session_id)
            else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            (
                session.generation,
                session.server_url.clone(),
                session.access_token.clone(),
                session.refresh_key.clone(),
            )
        };

        // 读结果只属于发起会话。已确认的写不能因退出被误报为未提交。
        let is_read = method.is_safe();
        let publish = |url, generation, data| {
            if is_read {
                self.require_session(expected_session_id)?;
            }
            Ok((url, generation, data))
        };
        let first = self
            .send_authed_json::<Req, Resp>(&url, method.clone(), path, body, &access_token)
            .await;
        match first {
            Ok(data) => return publish(url, generation, data),
            Err(failure) if failure.error.code() == USER_DISABLED => {
                self.expire_session(
                    expected_session_id,
                    None,
                    Some(&refresh_key),
                    token_expired_notice(),
                )
                .await?;
                return Err(failure.error);
            }
            Err(failure) if !is_read && connect_failed(&failure.error) => {
                return Err(failure.error.with_param("delivery", "notSent"));
            }
            Err(failure) if !failure.token_failure => return Err(failure.error),
            Err(_) => {}
        }

        // 原请求已被鉴权拒绝。续期自身的网络结果不能当作业务写入的结果。
        if let Err(error) = self
            .refresh_if_needed(expected_session_id, generation)
            .await
        {
            if is_read || is_invalid_refresh_error(&error) || error.code() == ORIGIN_DENIED {
                return Err(error);
            }
            return Err(error.with_param("delivery", "authRejected"));
        }

        let (retry_generation, retry_url, retry_token, retry_refresh_key) = {
            let state = self.lock_state()?;
            let Some(session) = state
                .active_session()
                .filter(|item| item.session_id == expected_session_id)
            else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            (
                session.generation,
                session.server_url.clone(),
                session.access_token.clone(),
                session.refresh_key.clone(),
            )
        };

        match self
            .send_authed_json::<Req, Resp>(&retry_url, method, path, body, &retry_token)
            .await
        {
            Ok(data) => publish(retry_url, retry_generation, data),
            Err(retry_failure) if retry_failure.error.code() == USER_DISABLED => {
                self.expire_session(
                    expected_session_id,
                    None,
                    Some(&retry_refresh_key),
                    token_expired_notice(),
                )
                .await?;
                Err(retry_failure.error)
            }
            Err(retry_failure) if retry_failure.token_failure => {
                self.expire_session(
                    expected_session_id,
                    Some(retry_generation),
                    Some(&retry_refresh_key),
                    token_expired_notice(),
                )
                .await?;
                Err(retry_failure.error)
            }
            Err(retry_failure) if !is_read && connect_failed(&retry_failure.error) => {
                Err(retry_failure.error.with_param("delivery", "authRejected"))
            }
            Err(retry_failure) => Err(retry_failure.error),
        }
    }

    /// 安全拉取或校验头像地址，并编码为满足 WebView `img-src 'self' data:` 约束的 `data:` URL。
    ///
    /// 调用方必须显式传入本次请求绑定的 [`ServerUrl`]，以确保同源判定与 HTTPS 防降级策略不可绕过。
    /// 地址为空、下载失败、响应超限或格式不在 PNG/JPEG/WebP/GIF 白名单内时返回 `None`，不阻断主流程。
    pub async fn fetch_avatar_data_url(
        &self,
        raw_avatar: Option<&str>,
        server_url: &ServerUrl,
    ) -> Option<String> {
        avatar::fetch_avatar_data_url(
            &self.avatar_http,
            &self.cross_origin_avatar_http,
            raw_avatar,
            server_url,
        )
        .await
    }

    /// 向 `{server_url}/app-api{path}` 发起携带当前 Bearer 令牌的单文件 `multipart/form-data` POST 请求并解包业务响应。
    ///
    /// 使用 reqwest 原生 multipart 编码；遇到令牌失效类错误时自动单飞续期并重试一次。
    pub async fn request_multipart_json<Resp: DeserializeOwned>(
        &self,
        path: &str,
        field_name: &str,
        filename: &str,
        content_type: &str,
        bytes: Vec<u8>,
    ) -> Result<Resp, AppError> {
        self.request_multipart_json_inner(None, path, field_name, filename, content_type, bytes)
            .await
            .map(|(_, data)| data)
    }

    /// 绑定指定 `expected_session_id` 发起单文件 `multipart/form-data` POST 请求；会话切换时返回 [`SESSION_EXPIRED`]。
    pub async fn request_multipart_json_for_session<Resp: DeserializeOwned>(
        &self,
        expected_session_id: u64,
        path: &str,
        field_name: &str,
        filename: &str,
        content_type: &str,
        bytes: Vec<u8>,
    ) -> Result<(ServerUrl, Resp), AppError> {
        self.request_multipart_json_inner(
            Some(expected_session_id),
            path,
            field_name,
            filename,
            content_type,
            bytes,
        )
        .await
    }

    async fn request_multipart_json_inner<Resp: DeserializeOwned>(
        &self,
        expected_session_id: Option<u64>,
        path: &str,
        field_name: &str,
        filename: &str,
        content_type: &str,
        bytes: Vec<u8>,
    ) -> Result<(ServerUrl, Resp), AppError> {
        let initial_form = build_multipart_form(field_name, filename, content_type, &bytes)?;
        let (session_id, generation, url, access_token, refresh_key) = {
            let state = self.lock_state()?;
            let Some(session) = state.active_session().filter(|item| {
                expected_session_id.is_none_or(|expected| item.session_id == expected)
            }) else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            (
                session.session_id,
                session.generation,
                session.server_url.clone(),
                session.access_token.clone(),
                session.refresh_key.clone(),
            )
        };

        let first = self
            .send_authed_multipart::<Resp>(&url, path, initial_form, &access_token)
            .await;
        match first {
            Ok(data) => return Ok((url, data)),
            Err(failure) if failure.error.code() == USER_DISABLED => {
                self.expire_session(session_id, None, Some(&refresh_key), token_expired_notice())
                    .await?;
                return Err(failure.error);
            }
            Err(failure) if !failure.token_failure => return Err(failure.error),
            Err(_) => {}
        }

        self.refresh_if_needed(session_id, generation).await?;

        let (retry_generation, retry_url, retry_token, retry_refresh_key) = {
            let state = self.lock_state()?;
            let Some(session) = state
                .active_session()
                .filter(|item| item.session_id == session_id)
            else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            (
                session.generation,
                session.server_url.clone(),
                session.access_token.clone(),
                session.refresh_key.clone(),
            )
        };

        let retry_form = build_multipart_form(field_name, filename, content_type, &bytes)?;
        match self
            .send_authed_multipart::<Resp>(&retry_url, path, retry_form, &retry_token)
            .await
        {
            Ok(data) => Ok((retry_url, data)),
            Err(retry_failure) if retry_failure.error.code() == USER_DISABLED => {
                self.expire_session(
                    session_id,
                    None,
                    Some(&retry_refresh_key),
                    token_expired_notice(),
                )
                .await?;
                Err(retry_failure.error)
            }
            Err(retry_failure) if retry_failure.token_failure => {
                self.expire_session(
                    session_id,
                    Some(retry_generation),
                    Some(&retry_refresh_key),
                    token_expired_notice(),
                )
                .await?;
                Err(retry_failure.error)
            }
            Err(retry_failure) => Err(retry_failure.error),
        }
    }

    /// 仅当当前活动会话仍为 `expected_session_id` 时替换快照中的会员基础资料；会话已切换或正在退出时返回 [`SESSION_EXPIRED`]。
    pub fn replace_session_user_for_session(
        &self,
        expected_session_id: u64,
        user: BackendUser,
    ) -> Result<(), AppError> {
        let mut state = self.lock_state()?;
        let Some(session) = state
            .active_session_mut()
            .filter(|item| item.session_id == expected_session_id)
        else {
            return Err(AppError::new(SESSION_EXPIRED));
        };
        session.snapshot.user = user;
        Ok(())
    }

    /// 调用 `/member/user/get` 获取当前登录会员的最新基础资料并编码头像，核对主体一致后替换活动会话快照中的 `user`。
    ///
    /// 仅当请求返回时活动会话仍与发起请求时为同一会话（`session_id` 相同）才写入快照；
    /// 请求期间已退出或切换会话时不覆盖。通过 [`Self::request_json_with_session`] 同路径发送，令牌过期时自动续期重试。
    pub async fn refresh_member_user(&self) -> Result<BackendUser, AppError> {
        let (session_id, server_url, expected_user_id, member_wire) = self
            .request_json_with_session::<(), BackendUserWire>(Method::GET, "/member/user/get", None)
            .await?;
        validate_matching_subject(&expected_user_id, &member_wire.id)?;
        let avatar_data_url = self
            .fetch_avatar_data_url(member_wire.avatar.as_deref(), &server_url)
            .await;
        let user = member_wire.into_user(avatar_data_url);
        self.replace_session_user_for_session(session_id, user.clone())?;
        Ok(user)
    }

    /// 绑定指定 `expected_session_id` 刷新当前会员资料并更新快照；会话已切换时返回 [`SESSION_EXPIRED`]。
    pub async fn refresh_member_user_for_session(
        &self,
        expected_session_id: u64,
    ) -> Result<BackendUser, AppError> {
        let (_, expected_user_id) = self.require_session(expected_session_id)?;
        let (server_url, member_wire) = self
            .request_json_for_session::<(), BackendUserWire>(
                expected_session_id,
                Method::GET,
                "/member/user/get",
                None,
            )
            .await?;
        validate_matching_subject(&expected_user_id, &member_wire.id)?;
        self.require_session(expected_session_id)?;
        let avatar_data_url = self
            .fetch_avatar_data_url(member_wire.avatar.as_deref(), &server_url)
            .await;
        let user = member_wire.into_user(avatar_data_url);
        self.replace_session_user_for_session(expected_session_id, user.clone())?;
        Ok(user)
    }

    /// 立即登记有效退出意图，把目标会话标为退出中并阻断后续普通请求与续期结果发布。
    ///
    /// 指定 `expected_session_id` 与当前会话不匹配时直接返回 [`SESSION_EXPIRED`]，不改动任何状态。
    /// 返回登记时的会话序号。无内存会话也必须在排队后核对，避免撤销随后发布的登录。
    pub fn begin_logout_intent(&self, expected_session_id: Option<u64>) -> Result<u64, AppError> {
        let mut state = self.lock_state()?;
        let session_seq = state.session_seq;
        match (expected_session_id, state.session.as_mut()) {
            (Some(expected), Some(session)) if session.session_id != expected => {
                return Err(AppError::new(SESSION_EXPIRED));
            }
            (Some(expected), None) if session_seq != expected => {
                return Err(AppError::new(SESSION_EXPIRED));
            }
            (_, Some(session)) => {
                if !session.logging_out {
                    session.logging_out = true;
                    session.ended.send_replace(());
                    state.epoch = state.epoch.saturating_add(1);
                }
                state.expired_notice = None;
            }
            (_, None) => {
                state.epoch = state.epoch.saturating_add(1);
                state.expired_notice = None;
                state.logout_waiting_without_session = true;
            }
        }
        Ok(session_seq)
    }

    /// 尽力通知远端注销当前会话，并清空内存会话、过期通知与本机保存的刷新令牌。
    ///
    /// 远端注销网络失败不会阻止本地清理；若本机凭据删除失败（非缺失）则返回对应错误。
    pub async fn logout(&self) -> Result<(), AppError> {
        self.logout_with_fallback(None).await
    }

    /// 主动退出并在无活动内存会话时按本机记住的连接核验并清理残留的刷新令牌。
    ///
    /// 若本机删除失败（非 [`SECRET_NOT_FOUND`]），在清空内存态后返回该存储错误。
    pub async fn logout_with_fallback(
        &self,
        remembered: Option<RememberedConnection<'_>>,
    ) -> Result<(), AppError> {
        let cleanup = self.logout_session(None, remembered).await?;
        if let Some(error) = cleanup.secret_error {
            return Err(error);
        }
        Ok(())
    }

    /// 退出指定代次（或当前）会话并清理本机刷新凭据，返回内存清空后的远端确认与本机凭据删除结果。
    ///
    /// 指定 `expected_session_id` 且已有新会话建立或当前活动会话不匹配时，返回 [`SESSION_EXPIRED`] 且不做任何写操作。
    pub async fn logout_session(
        &self,
        expected_session_id: Option<u64>,
        remembered: Option<RememberedConnection<'_>>,
    ) -> Result<LogoutCleanup, AppError> {
        let target = self.begin_logout_intent(expected_session_id)?;
        let _refresh_guard = self.refresh_lock.lock().await;
        let remembered_key = remembered.map(remembered_secret_key);
        let active = {
            let mut state = self.lock_state()?;
            if state.session_seq != target {
                return Err(AppError::new(SESSION_EXPIRED));
            }
            state.session.as_mut().map(|session| ActiveLogoutContext {
                session_id: session.session_id,
                url: session.server_url.clone(),
                login_mobile: session.login_mobile.clone(),
                refresh_key: session.refresh_key.clone(),
                expected_user_id: session.snapshot.user.id.clone(),
                initial_token: session.access_token.clone(),
                expires_time: session.expires_time,
                rotation_uncertain: session.unconfirmed_rotation.is_some(),
                handoff: session.revocation_handoff.take(),
            })
        };
        if let Some(context) = active {
            self.logout_active_session(context, remembered_key.as_deref())
                .await
        } else {
            self.logout_without_active_session(
                expected_session_id,
                remembered,
                remembered_key.as_deref(),
            )
            .await
        }
    }

    async fn logout_active_session(
        &self,
        context: ActiveLogoutContext,
        remembered_key: Option<&str>,
    ) -> Result<LogoutCleanup, AppError> {
        let stored_cookie = self.load_verified_refresh_cookie(
            &context.refresh_key,
            &context.url,
            &context.login_mobile,
            &context.expected_user_id,
        );
        let (mut access_token, mut refresh_cookie, mut refresh_attempted) = match context.handoff {
            Some(handoff) => (
                Some(handoff.access_token),
                handoff.refresh_cookie.or(stored_cookie),
                true,
            ),
            None => (
                Some(context.initial_token),
                stored_cookie,
                context.rotation_uncertain,
            ),
        };

        let locally_expired = !refresh_attempted
            && (access_token
                .as_ref()
                .is_none_or(|token| token.expose_secret().trim().is_empty())
                || Timestamp::now().as_millis() >= context.expires_time);
        if locally_expired && refresh_cookie.is_some() {
            refresh_attempted = true;
            if let Some((new_token, rotated)) = self
                .try_refresh_for_logout(
                    &context.url,
                    refresh_cookie.as_ref(),
                    &context.expected_user_id,
                )
                .await
            {
                access_token = Some(new_token);
                if let Some(cookie) = rotated {
                    refresh_cookie = Some(cookie);
                }
            }
        }

        let remote_confirmed = self
            .revoke_active_credentials(
                &context.url,
                &context.expected_user_id,
                access_token,
                refresh_cookie,
                refresh_attempted,
            )
            .await;

        {
            let mut state = self.lock_state()?;
            if state
                .session
                .as_ref()
                .is_some_and(|item| item.session_id == context.session_id)
            {
                state.session = None;
            }
            state.expired_notice = None;
            state.epoch = state.epoch.saturating_add(1);
            state.logout_waiting_without_session = false;
            state.pending_restore_revocation = None;
            state.last_logout = Some(LastLogoutRecord {
                session_id: Some(context.session_id),
                remembered_key: Some(context.refresh_key.clone()),
                remote_confirmed,
            });
        }

        let primary_delete = self.delete_refresh_secret(&context.refresh_key);
        let fallback_delete = match remembered_key {
            Some(key) if key != context.refresh_key => self.delete_refresh_secret(key),
            _ => Ok(()),
        };
        let secret_error = primary_delete.err().or_else(|| fallback_delete.err());
        Ok(LogoutCleanup {
            had_active_session: true,
            remote_confirmed,
            secret_error,
        })
    }

    async fn revoke_active_credentials(
        &self,
        url: &ServerUrl,
        expected_user_id: &str,
        mut access_token: Option<SecretString>,
        mut refresh_cookie: Option<RefreshCookie>,
        refresh_attempted: bool,
    ) -> bool {
        let first = self
            .send_logout_request(url, access_token.as_ref(), refresh_cookie.as_ref())
            .await;
        match first {
            Ok(()) => true,
            Err(failure) => {
                if failure.business_code == Some(1_004_002)
                    && access_token.is_some()
                    && refresh_cookie.is_some()
                {
                    // 双凭据所属会话族冲突时服务端零写入；仅凭当前活动访问令牌撤销本会话族，避免误动其他族。
                    match self
                        .send_logout_request(url, access_token.as_ref(), None)
                        .await
                    {
                        Ok(()) => true,
                        Err(retry_failure) => {
                            tracing::debug!(
                                code = %retry_failure.error.code(),
                                "best-effort access-only logout after dual-credential conflict failed"
                            );
                            false
                        }
                    }
                } else if failure.token_failure
                    && !refresh_attempted
                    && let Some((new_token, rotated)) = self
                        .try_refresh_for_logout(url, refresh_cookie.as_ref(), expected_user_id)
                        .await
                {
                    access_token = Some(new_token);
                    if let Some(cookie) = rotated {
                        refresh_cookie = Some(cookie);
                    }
                    match self
                        .send_logout_request(url, access_token.as_ref(), refresh_cookie.as_ref())
                        .await
                    {
                        Ok(()) => true,
                        Err(retry_failure) => {
                            tracing::debug!(
                                code = %retry_failure.error.code(),
                                "best-effort remote logout retry failed"
                            );
                            false
                        }
                    }
                } else {
                    tracing::debug!(
                        code = %failure.error.code(),
                        "best-effort remote logout failed"
                    );
                    false
                }
            }
        }
    }

    async fn logout_without_active_session(
        &self,
        expected_session_id: Option<u64>,
        remembered: Option<RememberedConnection<'_>>,
        remembered_key: Option<&str>,
    ) -> Result<LogoutCleanup, AppError> {
        let (pending_restore, previous_logout, current_session_seq) = {
            let mut state = self.lock_state()?;
            state.expired_notice = None;
            state.epoch = state.epoch.saturating_add(1);
            state.logout_waiting_without_session = false;
            (
                state.pending_restore_revocation.take(),
                state.last_logout.clone(),
                state.session_seq,
            )
        };

        if let Some(pending) = pending_restore {
            let remote_confirmed = self
                .send_logout_request(
                    &pending.server_url,
                    Some(&pending.access_token),
                    pending.refresh_cookie.as_ref(),
                )
                .await
                .is_ok();
            let primary_delete = self.delete_refresh_secret(&pending.refresh_key);
            let fallback_delete = match remembered_key {
                Some(key) if key != pending.refresh_key => self.delete_refresh_secret(key),
                _ => Ok(()),
            };
            let secret_error = primary_delete.err().or_else(|| fallback_delete.err());
            self.lock_state()?.last_logout = Some(LastLogoutRecord {
                session_id: expected_session_id,
                remembered_key: Some(pending.refresh_key),
                remote_confirmed,
            });
            return Ok(LogoutCleanup {
                had_active_session: false,
                remote_confirmed,
                secret_error,
            });
        }

        let (remote_confirmed, record_outcome) = self
            .try_cookie_only_revocation(
                expected_session_id,
                remembered,
                remembered_key,
                previous_logout.as_ref(),
                current_session_seq,
            )
            .await;

        let secret_error = remembered_key.and_then(|key| self.delete_refresh_secret(key).err());
        if record_outcome {
            self.lock_state()?.last_logout = Some(LastLogoutRecord {
                session_id: expected_session_id,
                remembered_key: remembered_key.map(str::to_owned),
                remote_confirmed,
            });
        }
        Ok(LogoutCleanup {
            had_active_session: false,
            remote_confirmed,
            secret_error,
        })
    }

    async fn try_cookie_only_revocation(
        &self,
        expected_session_id: Option<u64>,
        remembered: Option<RememberedConnection<'_>>,
        remembered_key: Option<&str>,
        previous_logout: Option<&LastLogoutRecord>,
        current_session_seq: u64,
    ) -> (bool, bool) {
        let Some(conn) = remembered else {
            let reused = reuse_previous_logout_confirmation(
                expected_session_id,
                None,
                previous_logout,
                current_session_seq,
            );
            return (reused, false);
        };
        let Some(key) = remembered_key else {
            return (false, false);
        };

        match self.load_refresh_cookie(key) {
            RefreshCookieLoad::Missing => {
                let reused = reuse_previous_logout_confirmation(
                    expected_session_id,
                    Some(key),
                    previous_logout,
                    current_session_seq,
                );
                (reused, false)
            }
            RefreshCookieLoad::Present(stored) => {
                let Some(url) = verify_remembered_ownership(conn, &stored.owner) else {
                    return (false, true);
                };
                let confirmed = match self
                    .send_logout_request(&url, None, Some(&stored.cookie))
                    .await
                {
                    Ok(()) => true,
                    Err(failure) => {
                        tracing::debug!(
                            code = %failure.error.code(),
                            "best-effort cookie-only remote logout failed"
                        );
                        false
                    }
                };
                (confirmed, true)
            }
            RefreshCookieLoad::Corrupt | RefreshCookieLoad::StorageFailed => (false, true),
        }
    }

    fn load_verified_refresh_cookie(
        &self,
        key: &str,
        url: &ServerUrl,
        login_mobile: &str,
        expected_user_id: &str,
    ) -> Option<RefreshCookie> {
        match self.load_refresh_cookie(key) {
            RefreshCookieLoad::Present(stored)
                if cookie_owner_matches(&stored.owner, url, login_mobile, expected_user_id) =>
            {
                Some(stored.cookie)
            }
            RefreshCookieLoad::Present(_)
            | RefreshCookieLoad::Missing
            | RefreshCookieLoad::Corrupt
            | RefreshCookieLoad::StorageFailed => None,
        }
    }

    /// 返回当前活动会话的只读快照；未连接或正在退出时返回 `Ok(None)`。
    pub fn current_snapshot(&self) -> Result<Option<BackendSessionSnapshot>, AppError> {
        Ok(self
            .lock_state()?
            .active_session()
            .map(|session| session.snapshot.clone()))
    }

    /// 返回最近一次记录的会话过期通知；无过期记录时返回 `Ok(None)`。
    pub fn last_expired_notice(&self) -> Result<Option<SessionExpiredNotice>, AppError> {
        Ok(self.lock_state()?.expired_notice.clone())
    }

    /// 清除最近一次记录的会话过期通知。
    pub fn clear_expired_notice(&self) -> Result<(), AppError> {
        self.lock_state()?.expired_notice = None;
        Ok(())
    }

    /// 注册会话过期回调，在自动续期失败或来源被拒导致会话终结时收到 [`SessionExpiredNotice`]。
    pub fn on_session_expired(
        &self,
        listener: Arc<dyn Fn(SessionExpiredNotice) + Send + Sync>,
    ) -> Result<(), AppError> {
        self.lock_state()?.listeners.push(listener);
        Ok(())
    }

    async fn refresh_if_needed(
        &self,
        expected_session_id: u64,
        expected_generation: u64,
    ) -> Result<u64, AppError> {
        // 等锁仍可取消。拿到单飞锁后，轮换和退出交接由共享客户端完成。
        // 调用方丢弃 JoinHandle 只停止等待，不会中断续期或重放业务请求。
        let guard = self.refresh_lock.clone().lock_owned().await;
        let client = self.clone();
        tokio::spawn(async move {
            let mut pending_notification = None;
            let outcome = client
                .refresh_locked(
                    expected_session_id,
                    expected_generation,
                    &mut pending_notification,
                )
                .await;
            drop(guard);
            if let Some((listeners, notice)) = pending_notification {
                notify_listeners(&listeners, notice);
            }
            outcome
        })
        .await
        .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))?
    }

    async fn refresh_locked(
        &self,
        expected_session_id: u64,
        expected_generation: u64,
        pending_notification: &mut Option<(Vec<SessionExpiredListener>, SessionExpiredNotice)>,
    ) -> Result<u64, AppError> {
        let (url, login_mobile, refresh_key, expected_user_id) = {
            let state = self.lock_state()?;
            let Some(session) = state.active_session() else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            if session.session_id != expected_session_id {
                return Err(AppError::new(SESSION_EXPIRED));
            }
            if session.generation != expected_generation {
                return Ok(session.generation);
            }
            if let Some(code) = session.unconfirmed_rotation {
                return Err(AppError::new(code));
            }
            (
                session.server_url.clone(),
                session.login_mobile.clone(),
                session.refresh_key.clone(),
                session.snapshot.user.id.clone(),
            )
        };

        let stored = match self.secrets.get(&refresh_key) {
            Ok(secret) => match decode_cookie(&secret) {
                Ok(stored)
                    if cookie_owner_matches(
                        &stored.owner,
                        &url,
                        &login_mobile,
                        &expected_user_id,
                    ) =>
                {
                    stored
                }
                Ok(_) | Err(_) => {
                    *pending_notification = self.expire_session_locked(
                        expected_session_id,
                        Some(expected_generation),
                        Some(&refresh_key),
                        token_expired_notice(),
                    )?;
                    return Err(AppError::new(SESSION_EXPIRED));
                }
            },
            Err(error) if error.code() == SECRET_NOT_FOUND => {
                *pending_notification = self.expire_session_locked(
                    expected_session_id,
                    Some(expected_generation),
                    None,
                    token_expired_notice(),
                )?;
                return Err(AppError::new(SESSION_EXPIRED));
            }
            Err(error) => return Err(error),
        };

        // 从发出续期开始，直到校验、落盘和内存提交全部完成，能否再次使用
        // 旧凭据只由这一代的执行结果决定，与触发续期的入口无关。
        let outcome = self
            .call_refresh_endpoint(&url, &stored.cookie)
            .await
            .map_err(|failure| failure.error)
            .and_then(|(headers, login_resp)| {
                validate_login_resp(&login_resp)?;
                validate_matching_subject(&expected_user_id, &login_resp.user_id)?;

                let rotated_cookie = extract_refresh_cookie(&headers);
                let encoded_rotated = rotated_cookie
                    .as_ref()
                    .map(|item| {
                        encode_cookie(
                            item,
                            &RefreshCookieOwner {
                                server_url: url.as_str().to_owned(),
                                mobile: login_mobile.clone(),
                                user_id: expected_user_id.clone(),
                            },
                        )
                    })
                    .transpose()?;
                let new_access_token = SecretString::from(login_resp.access_token);

                self.commit_refreshed_tokens(RefreshedTokensCommit {
                    expected_session_id,
                    url,
                    refresh_key: refresh_key.clone(),
                    expected_user_id,
                    new_access_token,
                    expires_time: login_resp.expires_time,
                    rotated_cookie,
                    encoded_rotated,
                })
            });
        if let Err(error) = &outcome {
            if error.code() == ORIGIN_DENIED {
                *pending_notification = self.expire_session_locked(
                    expected_session_id,
                    Some(expected_generation),
                    None,
                    origin_denied_notice(),
                )?;
            } else if is_invalid_refresh_error(error) {
                *pending_notification = self.expire_session_locked(
                    expected_session_id,
                    Some(expected_generation),
                    Some(&refresh_key),
                    token_expired_notice(),
                )?;
            } else if !retryable_refresh(error)
                && let Some(session) = self.lock_state()?.session.as_mut().filter(|s| {
                    s.session_id == expected_session_id && s.generation == expected_generation
                })
            {
                session.unconfirmed_rotation = Some(error.code());
            }
        }
        outcome
    }

    fn commit_refreshed_tokens(&self, commit: RefreshedTokensCommit) -> Result<u64, AppError> {
        let RefreshedTokensCommit {
            expected_session_id,
            url,
            refresh_key,
            expected_user_id,
            new_access_token,
            expires_time,
            rotated_cookie,
            encoded_rotated,
        } = commit;
        {
            let mut state = self.lock_state()?;
            let Some(session) = state.session.as_mut().filter(|item| {
                item.session_id == expected_session_id && item.snapshot.user.id == expected_user_id
            }) else {
                return Err(AppError::new(SESSION_EXPIRED));
            };
            if session.logging_out {
                session.revocation_handoff = Some(RevocationCredentials {
                    access_token: new_access_token,
                    refresh_cookie: rotated_cookie,
                });
                return Err(AppError::new(SESSION_EXPIRED));
            }
        }

        if let Some(encoded) = encoded_rotated {
            self.secrets.set(&refresh_key, &encoded)?;
        }

        let (new_generation, refresh_count) = {
            let mut state = self.lock_state()?;
            let next_generation = state.generation_seq.saturating_add(1);
            let count = {
                let Some(session) = state.session.as_mut().filter(|item| {
                    item.session_id == expected_session_id
                        && item.snapshot.user.id == expected_user_id
                }) else {
                    return Err(AppError::new(SESSION_EXPIRED));
                };
                if session.logging_out {
                    session.revocation_handoff = Some(RevocationCredentials {
                        access_token: new_access_token,
                        refresh_cookie: rotated_cookie,
                    });
                    return Err(AppError::new(SESSION_EXPIRED));
                }
                session.generation = next_generation;
                session.unconfirmed_rotation = None;
                session.access_token = new_access_token;
                session.expires_time = expires_time;
                session.snapshot.last_refreshed_at = Some(Timestamp::now());
                session.snapshot.refresh_count = session.snapshot.refresh_count.saturating_add(1);
                session.snapshot.refresh_count
            };
            state.generation_seq = next_generation;
            state.expired_notice = None;
            (next_generation, count)
        };

        tracing::info!(
            server = %url.as_str(),
            refresh_count,
            "backend access token refreshed"
        );
        Ok(new_generation)
    }

    async fn try_refresh_for_logout(
        &self,
        url: &ServerUrl,
        cookie: Option<&RefreshCookie>,
        expected_user_id: &str,
    ) -> Option<(SecretString, Option<RefreshCookie>)> {
        let cookie = cookie?;
        let (headers, login_resp) = match self.call_refresh_endpoint(url, cookie).await {
            Ok(result) => result,
            Err(failure) => {
                tracing::debug!(
                    code = %failure.error.code(),
                    "best-effort refresh during logout failed"
                );
                return None;
            }
        };
        if let Err(error) = validate_login_resp(&login_resp)
            .and_then(|()| validate_matching_subject(expected_user_id, &login_resp.user_id))
        {
            tracing::debug!(
                code = %error.code(),
                "best-effort refresh during logout returned invalid subject"
            );
            return None;
        }
        let rotated = extract_refresh_cookie(&headers);
        Some((SecretString::from(login_resp.access_token), rotated))
    }

    async fn send_public_get<Resp: DeserializeOwned>(
        &self,
        url: &ServerUrl,
        path: &str,
    ) -> Result<(HeaderMap, Resp), RequestFailure> {
        let request = self.http.get(url.app_api_url(path));
        self.send_request(request).await
    }

    async fn send_authed_json<Req: Serialize + Sync, Resp: DeserializeOwned>(
        &self,
        url: &ServerUrl,
        method: Method,
        path: &str,
        body: Option<&Req>,
        access_token: &SecretString,
    ) -> Result<Resp, RequestFailure> {
        let bearer = bearer_header_value(access_token).map_err(|error| RequestFailure {
            error,
            token_failure: false,
            http_status: None,
            business_code: None,
        })?;
        let mut request = self
            .http
            .request(method, url.app_api_url(path))
            .header(AUTHORIZATION, bearer);
        if let Some(payload) = body {
            request = request.json(payload);
        }
        self.send_request::<Resp>(request)
            .await
            .map(|(_, data)| data)
    }

    async fn send_authed_multipart<Resp: DeserializeOwned>(
        &self,
        url: &ServerUrl,
        path: &str,
        form: reqwest::multipart::Form,
        access_token: &SecretString,
    ) -> Result<Resp, RequestFailure> {
        let bearer = bearer_header_value(access_token).map_err(|error| RequestFailure {
            error,
            token_failure: false,
            http_status: None,
            business_code: None,
        })?;
        let request = self
            .http
            .post(url.app_api_url(path))
            .header(AUTHORIZATION, bearer)
            .multipart(form);
        self.send_request::<Resp>(request)
            .await
            .map(|(_, data)| data)
    }

    async fn call_refresh_endpoint(
        &self,
        url: &ServerUrl,
        cookie: &RefreshCookie,
    ) -> Result<(HeaderMap, LoginResp), RequestFailure> {
        let mut cookie_header = cookie_header_value(cookie).map_err(|error| RequestFailure {
            error,
            token_failure: false,
            http_status: None,
            business_code: None,
        })?;
        cookie_header.set_sensitive(true);
        let origin_header = HeaderValue::from_static(webview_origin());
        let request = self
            .http
            .post(url.app_api_url("/member/auth/refresh-token"))
            .header(COOKIE, cookie_header)
            .header(ORIGIN, origin_header);
        self.send_request(request).await
    }

    async fn send_logout_request(
        &self,
        url: &ServerUrl,
        access_token: Option<&SecretString>,
        refresh_cookie: Option<&RefreshCookie>,
    ) -> Result<(), RequestFailure> {
        let mut request = self
            .http
            .post(url.app_api_url("/member/auth/logout"))
            .header(ORIGIN, HeaderValue::from_static(webview_origin()));
        if let Some(token) = access_token.filter(|item| !item.expose_secret().trim().is_empty())
            && let Ok(bearer) = bearer_header_value(token)
        {
            request = request.header(AUTHORIZATION, bearer);
        }
        if let Some(cookie) = refresh_cookie
            && let Ok(mut cookie_header) = cookie_header_value(cookie)
        {
            cookie_header.set_sensitive(true);
            request = request.header(COOKIE, cookie_header);
        }
        let (_, confirmed) = self.send_request::<bool>(request).await?;
        if !confirmed {
            return Err(RequestFailure {
                error: AppError::new(PROTOCOL_INVALID),
                token_failure: false,
                http_status: None,
                business_code: Some(0),
            });
        }
        Ok(())
    }

    async fn send_request<Resp: DeserializeOwned>(
        &self,
        request: reqwest::RequestBuilder,
    ) -> Result<(HeaderMap, Resp), RequestFailure> {
        let transport_failure = |error: reqwest::Error| RequestFailure {
            // 只有建连阶段可以确认尚未发出。响应读取中断和普通超时没有此标记。
            error: if error.is_connect() {
                map_transport_error(&error).with_param("transport", "connect")
            } else {
                map_transport_error(&error)
            },
            token_failure: false,
            http_status: None,
            business_code: None,
        };
        let (client, request) = request.build_split();
        let mut request = request.map_err(transport_failure)?;
        // 服务根地址可含部署前缀，拼图接口走同一客户端的 /admin-api/。
        if request.url().path().contains("/app-api/") {
            request
                .headers_mut()
                .insert("terminal", HeaderValue::from_static(DESKTOP_TERMINAL));
        }
        let response = client.execute(request).await.map_err(transport_failure)?;
        let status = response.status();
        let headers = response.headers().clone();
        let bytes = read_bounded_response_body(response, status, MAX_RESPONSE_BYTES).await?;
        let data = parse_api_response::<Resp>(status, &bytes)?;
        Ok((headers, data))
    }

    fn lock_state(&self) -> Result<MutexGuard<'_, ClientState>, AppError> {
        self.state
            .lock()
            .map_err(|_| AppError::new(INTERNAL_UNEXPECTED))
    }

    async fn expire_session(
        &self,
        session_id: u64,
        expected_generation: Option<u64>,
        delete_refresh_key: Option<&str>,
        notice: SessionExpiredNotice,
    ) -> Result<(), AppError> {
        let pending = {
            let _guard = self.refresh_lock.lock().await;
            self.expire_session_locked(session_id, expected_generation, delete_refresh_key, notice)?
        };
        if let Some((listeners, notice)) = pending {
            notify_listeners(&listeners, notice);
        }
        Ok(())
    }

    fn expire_session_locked(
        &self,
        session_id: u64,
        expected_generation: Option<u64>,
        delete_refresh_key: Option<&str>,
        notice: SessionExpiredNotice,
    ) -> Result<Option<(Vec<SessionExpiredListener>, SessionExpiredNotice)>, AppError> {
        let listeners = {
            let mut state = self.lock_state()?;
            if !state.active_session().is_some_and(|item| {
                item.session_id == session_id
                    && expected_generation.is_none_or(|generation| item.generation == generation)
            }) {
                return Ok(None);
            }
            state.session = None;
            state.epoch = state.epoch.saturating_add(1);
            state.expired_notice = Some(notice.clone());
            state.listeners.clone()
        };
        if let Some(key) = delete_refresh_key {
            self.clear_invalid_refresh_secret(key);
        }
        Ok(Some((listeners, notice)))
    }

    async fn record_restore_failure(
        &self,
        expected_epoch: u64,
        delete_refresh_key: Option<&str>,
        notice: SessionExpiredNotice,
    ) -> Result<(), AppError> {
        let pending = {
            let _guard = self.refresh_lock.lock().await;
            let listeners = {
                let mut state = self.lock_state()?;
                if state.epoch != expected_epoch {
                    None
                } else {
                    state.epoch = state.epoch.saturating_add(1);
                    state.expired_notice = Some(notice.clone());
                    Some(state.listeners.clone())
                }
            };
            if let Some(listeners) = listeners {
                if let Some(key) = delete_refresh_key {
                    self.clear_invalid_refresh_secret(key);
                }
                Some((listeners, notice))
            } else {
                None
            }
        };
        if let Some((listeners, notice)) = pending {
            notify_listeners(&listeners, notice);
        }
        Ok(())
    }

    fn rollback_refresh_secret(&self, key: &str, previous: PreviousSecret) {
        match previous {
            PreviousSecret::Present(secret) => {
                if let Err(error) = self.secrets.set(key, &secret) {
                    tracing::warn!(
                        code = %error.code(),
                        "failed to restore previous backend refresh secret after login persistence failure"
                    );
                }
            }
            PreviousSecret::Missing | PreviousSecret::Unreadable => {
                self.clear_invalid_refresh_secret(key);
            }
        }
    }

    fn load_refresh_cookie(&self, key: &str) -> RefreshCookieLoad {
        match self.secrets.get(key) {
            Ok(secret) => match decode_cookie(&secret) {
                Ok(cookie) => RefreshCookieLoad::Present(cookie),
                Err(_) => {
                    tracing::warn!("stored backend refresh secret is malformed during logout");
                    RefreshCookieLoad::Corrupt
                }
            },
            Err(error) if error.code() == SECRET_NOT_FOUND => RefreshCookieLoad::Missing,
            Err(error) => {
                tracing::warn!(
                    code = %error.code(),
                    "failed to read backend refresh secret during logout"
                );
                RefreshCookieLoad::StorageFailed
            }
        }
    }

    /// 产品更换地址时只清理本机凭据，不向旧地址发请求。
    pub fn forget_refresh_secret(&self, server_url: &str, mobile: &str) -> Result<(), AppError> {
        self.delete_refresh_secret(&refresh_secret_key(server_url, mobile))
    }

    fn delete_refresh_secret(&self, key: &str) -> Result<(), AppError> {
        match self.secrets.delete(key) {
            Ok(()) => Ok(()),
            Err(error) if error.code() == SECRET_NOT_FOUND => Ok(()),
            Err(error) => {
                tracing::warn!(code = %error.code(), "failed to delete backend refresh secret");
                Err(error)
            }
        }
    }

    fn clear_invalid_refresh_secret(&self, key: &str) {
        if let Err(error) = self.secrets.delete(key)
            && error.code() != SECRET_NOT_FOUND
        {
            tracing::warn!(code = %error.code(), "failed to delete backend refresh secret");
        }
    }
}

fn cookie_owner_matches(
    owner: &RefreshCookieOwner,
    url: &ServerUrl,
    mobile: &str,
    expected_user_id: &str,
) -> bool {
    owner.server_url == url.as_str() && owner.mobile == mobile && owner.user_id == expected_user_id
}

fn remembered_secret_key(conn: RememberedConnection<'_>) -> String {
    let canonical = ServerUrl::parse(conn.server_url);
    let url = canonical
        .as_ref()
        .map_or(conn.server_url, ServerUrl::as_str);
    refresh_secret_key(url, conn.mobile)
}

fn verify_remembered_ownership(
    conn: RememberedConnection<'_>,
    owner: &RefreshCookieOwner,
) -> Option<ServerUrl> {
    let Ok(parsed_url) = ServerUrl::parse(conn.server_url) else {
        return None;
    };
    if parsed_url.as_str() != conn.server_url {
        return None;
    }
    if conn.mobile.is_empty()
        || conn.mobile.trim() != conn.mobile
        || conn.mobile.chars().any(char::is_control)
    {
        return None;
    }
    let expected_user_id = conn.user_id.filter(|id| is_valid_subject_id(id))?;
    if !cookie_owner_matches(owner, &parsed_url, conn.mobile, expected_user_id) {
        return None;
    }
    Some(parsed_url)
}

fn reuse_previous_logout_confirmation(
    expected_session_id: Option<u64>,
    remembered_key: Option<&str>,
    previous_logout: Option<&LastLogoutRecord>,
    current_session_seq: u64,
) -> bool {
    let Some(previous) = previous_logout else {
        return false;
    };
    if let Some(expected) = expected_session_id {
        return previous.session_id == Some(expected) && previous.remote_confirmed;
    }
    if let Some(key) = remembered_key
        && previous.remembered_key.as_deref() == Some(key)
    {
        return previous.remote_confirmed;
    }
    current_session_seq > 0
        && previous.session_id == Some(current_session_seq)
        && previous.remote_confirmed
}

fn parse_api_response<Resp: DeserializeOwned>(
    status: StatusCode,
    bytes: &[u8],
) -> Result<Resp, RequestFailure> {
    let envelope = match serde_json::from_slice::<ApiResponse>(bytes) {
        Ok(envelope) => envelope,
        Err(_) => {
            let error = if !status.is_success() {
                map_http_status_error(status)
            } else {
                AppError::new(PROTOCOL_INVALID)
            };
            return Err(RequestFailure {
                error,
                token_failure: status == StatusCode::UNAUTHORIZED,
                http_status: Some(status),
                business_code: None,
            });
        }
    };

    let ApiResponse {
        code,
        data,
        message: _message,
    } = envelope;

    if code != 0 {
        let token_failure = is_token_failure_code(code);
        return Err(RequestFailure {
            error: map_business_error(code),
            token_failure,
            http_status: Some(status),
            business_code: Some(code),
        });
    }

    if !status.is_success() {
        return Err(RequestFailure {
            error: map_http_status_error(status),
            token_failure: status == StatusCode::UNAUTHORIZED,
            http_status: Some(status),
            business_code: Some(0),
        });
    }

    serde_json::from_value::<Resp>(data).map_err(|_| RequestFailure {
        error: AppError::new(PROTOCOL_INVALID),
        token_failure: false,
        http_status: Some(status),
        business_code: Some(0),
    })
}

fn validate_login_resp(resp: &LoginResp) -> Result<(), AppError> {
    if !is_valid_subject_id(&resp.user_id) || resp.access_token.trim().is_empty() {
        return Err(AppError::new(PROTOCOL_INVALID));
    }
    Ok(())
}

fn is_valid_subject_id(value: &str) -> bool {
    !value.is_empty() && value.trim() == value && !value.chars().any(char::is_control)
}

fn validate_matching_subject(expected_user_id: &str, actual_user_id: &str) -> Result<(), AppError> {
    if !is_valid_subject_id(actual_user_id) || actual_user_id != expected_user_id {
        return Err(AppError::new(PROTOCOL_INVALID));
    }
    Ok(())
}

fn build_multipart_form(
    field_name: &str,
    filename: &str,
    content_type: &str,
    bytes: &[u8],
) -> Result<reqwest::multipart::Form, AppError> {
    if field_name.is_empty() || field_name.chars().any(char::is_control) {
        return Err(AppError::new(INPUT_INVALID).with_param("path", "fieldName"));
    }
    if filename.is_empty()
        || matches!(filename, "." | "..")
        || filename
            .chars()
            .any(|ch| ch.is_control() || matches!(ch, '/' | '\\' | '"' | ';' | ':'))
    {
        return Err(AppError::new(INPUT_INVALID).with_param("path", "filename"));
    }
    let part = reqwest::multipart::Part::bytes(bytes.to_vec())
        .file_name(filename.to_owned())
        .mime_str(content_type)
        .map_err(|_| AppError::new(INPUT_INVALID).with_param("path", "contentType"))?;
    Ok(reqwest::multipart::Form::new().part(field_name.to_owned(), part))
}

fn bearer_header_value(token: &SecretString) -> Result<HeaderValue, AppError> {
    let raw = format!("Bearer {}", token.expose_secret());
    let mut value = HeaderValue::from_str(&raw).map_err(|_| AppError::new(PROTOCOL_INVALID))?;
    value.set_sensitive(true);
    Ok(value)
}

fn build_snapshot(
    session_id: u64,
    url: &ServerUrl,
    user: BackendUser,
    connected_at: Timestamp,
    last_refreshed_at: Option<Timestamp>,
    refresh_count: u32,
) -> BackendSessionSnapshot {
    BackendSessionSnapshot {
        deletion_cancelled: false,
        session_id: session_id.to_string(),
        server_url: url.as_str().to_owned(),
        user,
        connected_at,
        last_refreshed_at,
        refresh_count,
    }
}

fn token_expired_notice() -> SessionExpiredNotice {
    SessionExpiredNotice {
        kind: SessionExpiredKind::TokenExpired,
        origin: None,
    }
}

fn origin_denied_notice() -> SessionExpiredNotice {
    SessionExpiredNotice {
        kind: SessionExpiredKind::OriginDenied,
        origin: Some(webview_origin().to_owned()),
    }
}

fn retryable_refresh(error: &AppError) -> bool {
    error.code() == crate::RATE_LIMITED || connect_failed(error)
}

fn is_invalid_refresh_error(error: &AppError) -> bool {
    matches!(error.code(), SESSION_EXPIRED | USER_DISABLED)
}

fn notify_listeners(listeners: &[SessionExpiredListener], notice: SessionExpiredNotice) {
    for listener in listeners {
        listener(notice.clone());
    }
}

async fn read_bounded_response_body(
    mut response: reqwest::Response,
    status: StatusCode,
    max_bytes: usize,
) -> Result<Vec<u8>, RequestFailure> {
    let limit_error = || RequestFailure {
        error: AppError::new(PROTOCOL_INVALID),
        token_failure: false,
        http_status: None,
        business_code: None,
    };
    if let Some(content_length) = response.content_length()
        && content_length > max_bytes as u64
    {
        tracing::warn!(
            http_status = status.as_u16(),
            content_length,
            max_bytes,
            "backend response body exceeded limit via content-length"
        );
        return Err(limit_error());
    }
    let initial = match response.content_length().map(usize::try_from) {
        Some(Ok(len)) => len.min(INITIAL_RESPONSE_CAPACITY),
        _ => 0,
    };
    let mut body = Vec::with_capacity(initial);
    while let Some(chunk) = response.chunk().await.map_err(|error| RequestFailure {
        error: map_transport_error(&error),
        token_failure: false,
        http_status: None,
        business_code: None,
    })? {
        if body.len().saturating_add(chunk.len()) > max_bytes {
            tracing::warn!(
                http_status = status.as_u16(),
                received = body.len().saturating_add(chunk.len()),
                max_bytes,
                "backend response body exceeded limit while streaming"
            );
            return Err(limit_error());
        }
        body.extend_from_slice(&chunk);
    }
    Ok(body)
}
