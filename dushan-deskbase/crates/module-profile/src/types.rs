//! 个人中心模块 IPC 数据结构与会员端后端接口报文定义。

pub use deskbase_backend::PasswordPolicy;

use deskbase_backend::{BackendUser, PROTOCOL_INVALID};
use deskbase_framework::error::{AppError, IpcError};
use serde::{Deserialize, Serialize};
use ts_rs::TS;

/// 会员等级概要（对应后端 `AppMemberUserLevelRespVO`）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct ProfileLevel {
    pub id: String,
    pub name: String,
    pub level: i32,
    #[serde(default)]
    pub icon: Option<String>,
}

/// 启用的等级按后端顺序返回，经验为该等级的累计门槛。
#[derive(Debug, Serialize, Deserialize, TS)]
pub struct ProfileLevelThreshold {
    pub level: i32,
    pub experience: i32,
}

#[derive(Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfilePointPageInput {
    pub page: u32,
    pub page_size: u32,
}

#[derive(Debug, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct ProfilePointRecord {
    pub id: String,
    pub biz_type: i16,
    pub is_default_title: bool,
    pub title: String,
    pub point: i32,
    pub create_time: String,
}

#[derive(Debug, Serialize, Deserialize, TS)]
pub struct ProfilePointPage {
    pub items: Vec<ProfilePointRecord>,
    #[ts(type = "number")]
    pub total: u64,
}

#[derive(Debug, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct ProfileSignInSummary {
    pub continuous_day: u32,
    pub today_sign_in: bool,
}

#[derive(Debug, Serialize, Deserialize, TS)]
pub struct ProfileSignInReward {
    pub day: u32,
    pub point: u32,
    pub experience: u32,
}

#[derive(Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfileSessionInput {
    pub session_id: String,
}

/// 会员个人资料（对应后端 `AppMemberUserInfoRespVO` + 本地安全编码的头像 data URL）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct UserProfile {
    pub id: String,
    pub nickname: Option<String>,
    pub avatar: Option<String>,
    pub avatar_data_url: Option<String>,
    pub mobile: Option<String>,
    pub email: Option<String>,
    pub sex: Option<i32>,
    pub point: i32,
    pub experience: i32,
    pub level: Option<ProfileLevel>,
}

impl UserProfile {
    pub(crate) fn to_backend_user(&self) -> BackendUser {
        BackendUser {
            id: self.id.clone(),
            mobile: self.mobile.clone(),
            nickname: self.nickname.clone(),
            avatar: self.avatar.clone(),
            avatar_data_url: self.avatar_data_url.clone(),
        }
    }
}

/// 会员资料或头像写入结果：区分写入且刷新完成，以及写入已提交但后续刷新失败。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, TS)]
#[serde(tag = "status", rename_all = "camelCase")]
pub enum ProfileWriteResult {
    Synced { profile: UserProfile },
    RefreshFailed { error: IpcError },
}

/// 会员个人资料修改入参（对应后端 `AppMemberUserUpdateReqVO` 白名单字段）。
#[derive(Clone, Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfileUpdateInput {
    pub session_id: String,
    #[ts(optional)]
    pub nickname: Option<String>,
    #[ts(optional)]
    pub avatar: Option<String>,
    #[ts(optional)]
    pub sex: Option<i32>,
}

/// 会员头像上传入参（经 `app_file_pick` 获取的一次性文件令牌与发起会话标识）。
#[derive(Clone, Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfileAvatarUploadInput {
    pub session_id: String,
    pub file_token: String,
}

/// 发送改密短信验证码入参。
#[derive(Clone, Debug, PartialEq, Eq, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfilePasswordSmsSendInput {
    pub session_id: String,
}

/// 会员修改密码入参（对应后端 `AppMemberUserUpdatePasswordReqVO`：短信验证码 + 新密码）。
#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfilePasswordUpdateInput {
    pub session_id: String,
    pub code: String,
    pub password: String,
}

/// 向当前会话绑定的手机发送注销验证码。
#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfileDeletionSmsSendInput {
    pub session_id: String,
}

/// 短信确认注销，手机号由服务器从当前会员读取。
#[derive(Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct ProfileDeletionRequestInput {
    pub session_id: String,
    pub code: String,
}

/// 在线设备信息（对应后端 `AppMemberOnlineDeviceRespVO`）。
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize, TS)]
#[serde(rename_all = "camelCase")]
pub struct OnlineDevice {
    pub token_id: String,
    #[serde(default)]
    pub device_name: Option<String>,
    #[serde(default)]
    pub ip_address: Option<String>,
    #[serde(default)]
    pub login_location: Option<String>,
    #[serde(default)]
    pub browser: Option<String>,
    #[serde(default)]
    pub os: Option<String>,
    #[serde(default)]
    pub login_time: Option<String>,
    pub online: bool,
    pub is_current: bool,
}

/// 踢出在线设备入参。
#[derive(Clone, Debug, Deserialize, TS)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct KickoutDeviceInput {
    pub session_id: String,
    pub token_id: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct MemberProfileWire {
    pub(crate) id: String,
    #[serde(default)]
    pub(crate) nickname: Option<String>,
    #[serde(default)]
    pub(crate) avatar: Option<String>,
    #[serde(default)]
    pub(crate) mobile: Option<String>,
    #[serde(default)]
    pub(crate) email: Option<String>,
    #[serde(default)]
    pub(crate) sex: Option<i32>,
    pub(crate) point: i32,
    pub(crate) experience: i32,
    #[serde(default)]
    pub(crate) level: Option<ProfileLevel>,
}

impl MemberProfileWire {
    pub(crate) fn validate(&self) -> Result<(), AppError> {
        if self.id.trim().is_empty() {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        if let Some(sex) = self.sex
            && !matches!(sex, 0..=2)
        {
            return Err(AppError::new(PROTOCOL_INVALID));
        }
        Ok(())
    }

    pub(crate) fn into_profile(self, avatar_data_url: Option<String>) -> UserProfile {
        UserProfile {
            id: self.id.trim().to_owned(),
            nickname: self.nickname,
            avatar: self.avatar,
            avatar_data_url,
            mobile: self.mobile,
            email: self.email,
            sex: self.sex,
            point: self.point,
            experience: self.experience,
            level: self.level,
        }
    }
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct MemberProfileUpdateReq {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) nickname: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) avatar: Option<Option<String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) sex: Option<i32>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct MemberPasswordSmsSendReq {
    pub(crate) scene: i32,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct MemberPasswordUpdateReq<'a> {
    pub(crate) password: &'a str,
    pub(crate) code: &'a str,
}

#[derive(Serialize)]
pub(crate) struct MemberDeletionReq<'a> {
    pub(crate) code: &'a str,
}
