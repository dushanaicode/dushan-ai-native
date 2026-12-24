//! 个人中心模块：会员资料读写、头像上传、短信验证码改密、等级、积分、签到与在线设备管理。

mod types;

pub use types::*;

use std::{fmt, sync::Arc};

use deskbase_backend::{
    BackendClient, PROTOCOL_INVALID, SESSION_EXPIRED, ServerUrl, default_avatar_filename,
    validate_avatar_bytes,
};
use deskbase_framework::{
    actor::ExecutionContext,
    error::{AppError, INPUT_INVALID},
    ipc,
    module::{Module, ModuleContext, ModuleDeclaration, ModuleFuture},
};
use reqwest::Method;
use secrecy::{ExposeSecret, SecretString};

const MAX_NICKNAME_CHARS: usize = 30;
const MAX_AVATAR_URL_CHARS: usize = 512;
const SMS_SCENE_MEMBER_UPDATE_PASSWORD: i32 = 3;
const SMS_SCENE_MEMBER_DELETE_ACCOUNT: i32 = 5;

pub const DECLARATION: ModuleDeclaration = ModuleDeclaration {
    id: "profile",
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

/// 个人中心用例入口；经由远端后端会员会话访问当前会员资料与改密接口。
pub struct ProfileService {
    backend: Arc<BackendClient>,
}

impl fmt::Debug for ProfileService {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter
            .debug_struct("ProfileService")
            .finish_non_exhaustive()
    }
}

impl Module for ProfileService {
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

impl ProfileService {
    pub fn new(backend: Arc<BackendClient>) -> Self {
        Self { backend }
    }

    /// 校验并核对外部传入的会话标识仍为当前活动会话（用于读档前的快速拦截）。
    pub fn verify_session_id(&self, raw: &str) -> Result<u64, AppError> {
        let session_id = BackendClient::parse_session_id(raw)?;
        self.backend.require_session(session_id)?;
        Ok(session_id)
    }

    pub async fn get(&self, _context: &ExecutionContext) -> Result<UserProfile, AppError> {
        let (session_id, server_url, _, wire) = self
            .backend
            .request_json_with_session::<(), MemberProfileWire>(
                Method::GET,
                "/member/user/get",
                None,
            )
            .await?;
        self.finalize_profile(session_id, &server_url, wire).await
    }

    async fn fetch_and_sync_profile(
        &self,
        expected_session_id: u64,
    ) -> Result<UserProfile, AppError> {
        let (server_url, wire) = self
            .backend
            .request_json_for_session::<(), MemberProfileWire>(
                expected_session_id,
                Method::GET,
                "/member/user/get",
                None,
            )
            .await?;
        self.finalize_profile(expected_session_id, &server_url, wire)
            .await
    }

    async fn finalize_profile(
        &self,
        session_id: u64,
        server_url: &ServerUrl,
        wire: MemberProfileWire,
    ) -> Result<UserProfile, AppError> {
        self.backend.verify_session_user(session_id, &wire.id)?;
        wire.validate()?;
        let avatar_data_url = self
            .backend
            .fetch_avatar_data_url(wire.avatar.as_deref(), server_url)
            .await;
        let profile = wire.into_profile(avatar_data_url);
        self.backend
            .replace_session_user_for_session(session_id, profile.to_backend_user())?;
        Ok(profile)
    }

    pub async fn update(
        &self,
        context: &ExecutionContext,
        input: ProfileUpdateInput,
    ) -> Result<ProfileWriteResult, AppError> {
        let expected_session_id = BackendClient::parse_session_id(&input.session_id)?;
        let req = build_update_request(input)?;
        let (_, updated) = self
            .backend
            .request_json_for_session::<MemberProfileUpdateReq, bool>(
                expected_session_id,
                Method::PUT,
                "/member/user/update",
                Some(&req),
            )
            .await?;
        if !updated {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        match self.fetch_and_sync_profile(expected_session_id).await {
            Ok(profile) => Ok(ProfileWriteResult::Synced { profile }),
            Err(error) => Ok(ProfileWriteResult::RefreshFailed {
                error: ipc::project_error(error, &context.trace_id),
            }),
        }
    }

    /// 校验本地头像图片字节并上传至会员头像接口，写入会员资料后单次拉取最新资料并同步会话快照。
    ///
    /// 全流程绑定发起时的 `session_id`，任意步骤间发生换服、退出或同人重登均立即拒绝。
    pub async fn upload_avatar(
        &self,
        context: &ExecutionContext,
        session_id: &str,
        bytes: Vec<u8>,
    ) -> Result<ProfileWriteResult, AppError> {
        let expected_session_id = BackendClient::parse_session_id(session_id)?;
        let mime = validate_avatar_bytes(&bytes)?;
        self.backend.require_session(expected_session_id)?;
        let safe_name = default_avatar_filename(mime);
        let (_, raw_url) = self
            .backend
            .request_multipart_json_for_session::<String>(
                expected_session_id,
                "/infra/file/avatar-upload",
                "file",
                safe_name,
                mime,
                bytes,
            )
            .await?;
        let url = raw_url.trim().to_owned();
        if url.is_empty()
            || url.chars().count() > MAX_AVATAR_URL_CHARS
            || url.chars().any(char::is_control)
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        let req = MemberProfileUpdateReq {
            nickname: None,
            avatar: Some(Some(url)),
            sex: None,
        };
        let (_, updated) = self
            .backend
            .request_json_for_session::<MemberProfileUpdateReq, bool>(
                expected_session_id,
                Method::PUT,
                "/member/user/update",
                Some(&req),
            )
            .await?;
        if !updated {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        match self.fetch_and_sync_profile(expected_session_id).await {
            Ok(profile) => Ok(ProfileWriteResult::Synced { profile }),
            Err(error) => Ok(ProfileWriteResult::RefreshFailed {
                error: ipc::project_error(error, &context.trace_id),
            }),
        }
    }

    pub async fn password_policy(
        &self,
        _context: &ExecutionContext,
    ) -> Result<Option<PasswordPolicy>, AppError> {
        let Some(snapshot) = self.backend.current_snapshot()? else {
            return Err(AppError::new(SESSION_EXPIRED));
        };
        let session_id = BackendClient::parse_session_id(&snapshot.session_id)?;
        let policy = self.backend.password_policy(&snapshot.server_url).await?;
        self.backend.require_session(session_id)?;
        Ok(policy)
    }

    /// 向当前已登录会员绑定手机发送改密短信验证码（场景 3 = `MEMBER_UPDATE_PASSWORD`），返回验证码位数。
    pub async fn send_password_sms_code(
        &self,
        _context: &ExecutionContext,
        input: ProfilePasswordSmsSendInput,
    ) -> Result<u32, AppError> {
        self.send_member_sms(&input.session_id, SMS_SCENE_MEMBER_UPDATE_PASSWORD)
            .await
    }

    pub async fn send_deletion_sms_code(
        &self,
        _context: &ExecutionContext,
        input: ProfileDeletionSmsSendInput,
    ) -> Result<u32, AppError> {
        self.send_member_sms(&input.session_id, SMS_SCENE_MEMBER_DELETE_ACCOUNT)
            .await
    }

    async fn send_member_sms(&self, session_id: &str, scene: i32) -> Result<u32, AppError> {
        let expected_session_id = BackendClient::parse_session_id(session_id)?;
        let body = MemberPasswordSmsSendReq { scene };
        let (_, digits) = self
            .backend
            .request_json_for_session::<MemberPasswordSmsSendReq, u32>(
                expected_session_id,
                Method::POST,
                "/member/auth/send-member-sms-code",
                Some(&body),
            )
            .await?;
        Ok(digits)
    }

    pub async fn request_deletion(
        &self,
        _context: &ExecutionContext,
        input: ProfileDeletionRequestInput,
    ) -> Result<(), AppError> {
        let expected_session_id = BackendClient::parse_session_id(&input.session_id)?;
        let body = MemberDeletionReq {
            code: validate_sms_code(&input.code)?,
        };
        let (_, accepted) = self
            .backend
            .request_json_for_session::<MemberDeletionReq<'_>, bool>(
                expected_session_id,
                Method::POST,
                "/member/user/request-deletion",
                Some(&body),
            )
            .await?;
        if !accepted {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    pub async fn update_password(
        &self,
        _context: &ExecutionContext,
        input: ProfilePasswordUpdateInput,
    ) -> Result<(), AppError> {
        let expected_session_id = BackendClient::parse_session_id(&input.session_id)?;
        let code = validate_sms_code(&input.code)?;
        let password = validate_password(input.password, "password")?;
        let body = MemberPasswordUpdateReq {
            password: password.expose_secret(),
            code,
        };
        let (_, updated) = self
            .backend
            .request_json_for_session::<MemberPasswordUpdateReq<'_>, bool>(
                expected_session_id,
                Method::PUT,
                "/member/user/update-password",
                Some(&body),
            )
            .await?;
        if !updated {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    pub async fn levels(&self) -> Result<Vec<ProfileLevelThreshold>, AppError> {
        self.backend
            .request_json::<(), _>(Method::GET, "/member/level/list", None)
            .await
    }

    pub async fn point_page(
        &self,
        input: ProfilePointPageInput,
    ) -> Result<ProfilePointPage, AppError> {
        if input.page == 0 {
            return Err(invalid("page"));
        }
        if !(1..=100).contains(&input.page_size) {
            return Err(invalid("pageSize"));
        }
        let path = format!(
            "/member/point/record/page?page={}&pageSize={}",
            input.page, input.page_size
        );
        self.backend
            .request_json::<(), _>(Method::GET, &path, None)
            .await
    }

    pub async fn sign_in_summary(&self) -> Result<ProfileSignInSummary, AppError> {
        self.backend
            .request_json::<(), _>(Method::GET, "/member/sign-in/record/get-summary", None)
            .await
    }

    pub async fn sign_in(
        &self,
        input: ProfileSessionInput,
    ) -> Result<ProfileSignInReward, AppError> {
        let session_id = BackendClient::parse_session_id(&input.session_id)?;
        let (_, reward) = self
            .backend
            .request_json_for_session::<(), ProfileSignInReward>(
                session_id,
                Method::POST,
                "/member/sign-in/record/create",
                None,
            )
            .await?;
        Ok(reward)
    }

    /// 获取当前会员在线设备列表（`GET /member/user/online-devices`）。
    pub async fn online_devices(
        &self,
        _context: &ExecutionContext,
    ) -> Result<Vec<OnlineDevice>, AppError> {
        let (session_id, _, _, devices) = self
            .backend
            .request_json_with_session::<(), Vec<OnlineDevice>>(
                Method::GET,
                "/member/user/online-devices",
                None,
            )
            .await?;
        self.backend.require_session(session_id)?;
        Ok(devices)
    }

    /// 仅保留发起操作的登录会话，交由服务端按会话族撤销。
    pub async fn kickout_other_devices(&self, input: ProfileSessionInput) -> Result<(), AppError> {
        let session_id = BackendClient::parse_session_id(&input.session_id)?;
        let (_, kicked) = self
            .backend
            .request_json_for_session::<(), bool>(
                session_id,
                Method::DELETE,
                "/member/user/online-devices/others",
                None,
            )
            .await?;
        if !kicked {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    /// 强制下线当前会员的其他在线设备（`DELETE /member/user/online-devices/{tokenId}`）。
    pub async fn kickout_device(
        &self,
        _context: &ExecutionContext,
        input: KickoutDeviceInput,
    ) -> Result<(), AppError> {
        let expected_session_id = BackendClient::parse_session_id(&input.session_id)?;
        let token_id = validate_token_id(&input.token_id)?;
        let (_, devices) = self
            .backend
            .request_json_for_session::<(), Vec<OnlineDevice>>(
                expected_session_id,
                Method::GET,
                "/member/user/online-devices",
                None,
            )
            .await?;
        if devices
            .iter()
            .any(|device| device.token_id == token_id && device.is_current)
        {
            return Err(invalid("tokenId"));
        }
        let path = format!("/member/user/online-devices/{token_id}");
        let (_, kicked) = self
            .backend
            .request_json_for_session::<(), bool>(expected_session_id, Method::DELETE, &path, None)
            .await?;
        if !kicked {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }
}

fn invalid(path: &'static str) -> AppError {
    AppError::new(INPUT_INVALID).with_param("path", path)
}

fn build_update_request(input: ProfileUpdateInput) -> Result<MemberProfileUpdateReq, AppError> {
    let nickname = input
        .nickname
        .map(|value| validate_nickname(&value))
        .transpose()?;
    let avatar = input
        .avatar
        .map(|value| validate_nullable_avatar(&value))
        .transpose()?;
    let sex = input.sex.map(validate_sex).transpose()?;
    if nickname.is_none() && avatar.is_none() && sex.is_none() {
        return Err(AppError::new(INPUT_INVALID));
    }

    Ok(MemberProfileUpdateReq {
        nickname,
        avatar,
        sex,
    })
}

fn validate_nickname(raw: &str) -> Result<String, AppError> {
    let trimmed = raw.trim();
    if trimmed.is_empty()
        || trimmed.chars().count() > MAX_NICKNAME_CHARS
        || trimmed.chars().any(char::is_control)
    {
        return Err(invalid("nickname"));
    }
    Ok(trimmed.to_owned())
}

fn validate_nullable_avatar(raw: &str) -> Result<Option<String>, AppError> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(None);
    }
    if trimmed.chars().count() > MAX_AVATAR_URL_CHARS || trimmed.chars().any(char::is_control) {
        return Err(invalid("avatar"));
    }
    Ok(Some(trimmed.to_owned()))
}

fn validate_sex(value: i32) -> Result<i32, AppError> {
    if matches!(value, 0..=2) {
        Ok(value)
    } else {
        Err(invalid("sex"))
    }
}

fn validate_sms_code(raw: &str) -> Result<&str, AppError> {
    let trimmed = raw.trim();
    if !(4..=6).contains(&trimmed.len()) || !trimmed.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(invalid("code"));
    }
    Ok(trimmed)
}

fn validate_password(raw: String, path: &'static str) -> Result<SecretString, AppError> {
    if raw.is_empty() || raw.contains('\0') {
        return Err(invalid(path));
    }
    Ok(SecretString::from(raw))
}

fn validate_token_id(raw: &str) -> Result<&str, AppError> {
    let trimmed = raw.trim();
    if trimmed.is_empty()
        || trimmed.len() > 32
        || !trimmed.bytes().all(|byte| byte.is_ascii_digit())
    {
        return Err(invalid("tokenId"));
    }
    Ok(trimmed)
}

#[cfg(test)]
mod tests;
