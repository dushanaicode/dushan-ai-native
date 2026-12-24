from framework.common.exception import ErrorCode, error_code


@error_code
class ErrorCodeConstants:
    # ========== 会员用户 1-003-001-000 ==========
    USER_NOT_EXISTS = ErrorCode(
        code=1_003_001_000,
        description="会员用户不存在",
        message_key="member.user.not_exists",
    )
    USER_MOBILE_NOT_EXISTS = ErrorCode(
        code=1_003_001_001,
        description="手机号未注册会员",
        message_key="member.user.mobile_not_exists",
    )
    USER_MOBILE_USED = ErrorCode(
        code=1_003_001_002,
        description="修改手机失败，该手机号【{}】已经被使用",
        message_key="member.user.mobile_used",
    )
    USER_EMAIL_USED = ErrorCode(
        code=1_003_001_003,
        description="修改邮箱失败，该邮箱【{}】已经被使用",
        message_key="member.user.email_used",
    )
    USER_POINT_NOT_ENOUGH = ErrorCode(
        code=1_003_001_004,
        description="会员积分余额不足",
        message_key="member.user.point_not_enough",
    )
    USER_POINT_ACCOUNT_NOT_EXISTS = ErrorCode(
        code=1_003_001_005,
        description="会员积分账户不存在",
        message_key="member.user.point_account_not_exists",
    )
    USER_POINT_FROZEN_NOT_ENOUGH = ErrorCode(
        code=1_003_001_006,
        description="会员冻结积分不足",
        message_key="member.user.point_frozen_not_enough",
    )
    USER_AVATAR_INVALID = ErrorCode(
        code=1_003_001_007,
        description="头像必须是本系统上传的图片，请重新上传",
        message_key="member.user.avatar_invalid",
    )
    USER_MOBILE_DELETION_PENDING = ErrorCode(
        code=1_003_001_008,
        description="该会员已申请注销，请先撤销注销申请再修改手机号",
        message_key="member.user.mobile_deletion_pending",
    )

    # ========== 会员认证 1-003-003-000 ==========
    AUTH_LOGIN_BAD_CREDENTIALS = ErrorCode(
        code=1_003_003_000,
        description="登录失败，手机号或密码不正确",
        message_key="member.auth.login_bad_credentials",
    )
    AUTH_LOGIN_USER_DISABLED = ErrorCode(
        code=1_003_003_001,
        description="登录失败，会员账号已被禁用",
        message_key="member.auth.login_user_disabled",
    )
    AUTH_LOGIN_CAPTCHA_CODE_ERROR = ErrorCode(
        code=1_003_003_002,
        description="验证码校验失败",
        message_key="member.auth.login_captcha_code_error",
    )
    AUTH_LOGIN_LOCKED = ErrorCode(
        code=1_003_003_003,
        description="账号已临时锁定，请 {} 分钟后再试",
        message_key="member.auth.login_locked",
    )
    AUTH_SOCIAL_USER_NOT_FOUND = ErrorCode(
        code=1_003_003_004,
        description="登录失败，解析不到三方登录信息",
        message_key="member.auth.social_user_not_found",
    )
    AUTH_MOBILE_USED = ErrorCode(
        code=1_003_003_005,
        description="该手机号已被其他会员绑定",
        message_key="member.auth.mobile_used",
    )
    AUTH_SMS_SCENE_NOT_ALLOWED = ErrorCode(
        code=1_003_003_006,
        description="当前入口不支持该短信场景",
        message_key="member.auth.sms_scene_not_allowed",
    )
    AUTH_RESET_CODE_INVALID = ErrorCode(
        code=1_003_003_007,
        description="验证码错误或已失效",
        message_key="member.auth.reset_code_invalid",
    )
    AUTH_TERMINAL_INVALID = ErrorCode(
        code=1_003_003_008,
        description="terminal 请求头缺失或无效",
        message_key="member.auth.terminal_invalid",
    )

    # ========== 会员收件地址 1-003-004-000 ==========
    ADDRESS_NOT_EXISTS = ErrorCode(
        code=1_003_004_000,
        description="会员收件地址不存在",
        message_key="member.address.not_exists",
    )

    # ========== 会员标签 1-003-006-000 ==========
    TAG_NOT_EXISTS = ErrorCode(
        code=1_003_006_000,
        description="会员标签不存在",
        message_key="member.tag.not_exists",
    )
    TAG_NAME_EXISTS = ErrorCode(
        code=1_003_006_001,
        description="会员标签名称已存在",
        message_key="member.tag.name_exists",
    )
    TAG_HAS_USER = ErrorCode(
        code=1_003_006_002,
        description="会员标签下存在会员，无法删除",
        message_key="member.tag.has_user",
    )

    # ========== 会员积分记录 1-003-008-000 ==========
    POINT_RECORD_BIZ_NOT_SUPPORT = ErrorCode(
        code=1_003_008_000,
        description="会员积分记录业务类型不支持",
        message_key="member.point_record.biz_not_support",
    )

    # ========== 签到配置 1-003-009-000 ==========
    SIGN_IN_CONFIG_NOT_EXISTS = ErrorCode(
        code=1_003_009_000,
        description="签到天数规则不存在",
        message_key="member.sign_in_config.not_exists",
    )
    SIGN_IN_CONFIG_EXISTS = ErrorCode(
        code=1_003_009_001,
        description="签到天数规则已存在",
        message_key="member.sign_in_config.exists",
    )

    # ========== 签到记录 1-003-010-000 ==========
    SIGN_IN_RECORD_TODAY_EXISTS = ErrorCode(
        code=1_003_010_000,
        description="今日已签到，请勿重复签到",
        message_key="member.sign_in_record.today_exists",
    )

    # ========== 会员等级与经验 1-003-011-000 ==========
    LEVEL_NOT_EXISTS = ErrorCode(
        code=1_003_011_000,
        description="会员等级不存在",
        message_key="member.level.not_exists",
    )
    LEVEL_NAME_EXISTS = ErrorCode(
        code=1_003_011_001,
        description="会员等级名称【{}】已被使用",
        message_key="member.level.name_exists",
    )
    LEVEL_VALUE_EXISTS = ErrorCode(
        code=1_003_011_002,
        description="会员等级值【{}】已被【{}】使用",
        message_key="member.level.value_exists",
    )
    LEVEL_EXPERIENCE_MIN = ErrorCode(
        code=1_003_011_003,
        description="升级经验必须大于上一个等级【{}】设置的升级经验【{}】",
        message_key="member.level.experience_min",
    )
    LEVEL_EXPERIENCE_MAX = ErrorCode(
        code=1_003_011_004,
        description="升级经验必须小于下一个等级【{}】设置的升级经验【{}】",
        message_key="member.level.experience_max",
    )
    LEVEL_HAS_USER = ErrorCode(
        code=1_003_011_005,
        description="会员等级下存在会员，无法删除",
        message_key="member.level.has_user",
    )
    LEVEL_RECORD_NOT_EXISTS = ErrorCode(
        code=1_003_011_006,
        description="会员等级记录不存在",
        message_key="member.level_record.not_exists",
    )
    EXPERIENCE_BIZ_NOT_SUPPORT = ErrorCode(
        code=1_003_011_201,
        description="会员经验业务类型不支持",
        message_key="member.experience.biz_not_support",
    )
    EXPERIENCE_RECORD_NOT_EXISTS = ErrorCode(
        code=1_003_011_202,
        description="会员经验记录不存在",
        message_key="member.experience_record.not_exists",
    )

    # ========== 会员分组 1-003-012-000 ==========
    GROUP_NOT_EXISTS = ErrorCode(
        code=1_003_012_000,
        description="会员分组不存在",
        message_key="member.group.not_exists",
    )
    GROUP_HAS_USER = ErrorCode(
        code=1_003_012_001,
        description="会员分组下存在会员，无法删除",
        message_key="member.group.has_user",
    )
    GROUP_NAME_EXISTS = ErrorCode(
        code=1_003_012_002,
        description="会员分组名称已存在",
        message_key="member.group.name_exists",
    )

    # ========== 会员画像指标 1-003-013-000 ==========
    PROFILE_INDEX_NOT_EXISTS = ErrorCode(
        code=1_003_013_000,
        description="画像指标定义不存在",
        message_key="member.profile_index.not_exists",
    )
    PROFILE_INDEX_CODE_EXISTS = ErrorCode(
        code=1_003_013_001,
        description="画像指标代码已存在",
        message_key="member.profile_index.code_exists",
    )

    # ========== 会员身份凭证 1-003-014-000 ==========
    IDENTITY_TYPE_NOT_SUPPORT = ErrorCode(
        code=1_003_014_000,
        description="身份凭证类型不支持",
        message_key="member.identity.type_not_support",
    )
    IDENTITY_ALREADY_BOUND = ErrorCode(
        code=1_003_014_001,
        description="该身份凭证已被其他会员绑定",
        message_key="member.identity.already_bound",
    )
    IDENTITY_NOT_EXISTS = ErrorCode(
        code=1_003_014_002,
        description="身份凭证不存在",
        message_key="member.identity.not_exists",
    )
    IDENTITY_USER_MISMATCH = ErrorCode(
        code=1_003_014_003,
        description="身份凭证不属于当前会员",
        message_key="member.identity.user_mismatch",
    )

    # ========== 会员动态分群 1-003-015-000 ==========
    SEGMENT_NOT_EXISTS = ErrorCode(
        code=1_003_015_000,
        description="会员分群不存在",
        message_key="member.segment.not_exists",
    )
    SEGMENT_NAME_EXISTS = ErrorCode(
        code=1_003_015_001,
        description="会员分群名称已存在",
        message_key="member.segment.name_exists",
    )
    SEGMENT_RULE_INVALID = ErrorCode(
        code=1_003_015_002,
        description="会员分群规则不合法",
        message_key="member.segment.rule_invalid",
    )
