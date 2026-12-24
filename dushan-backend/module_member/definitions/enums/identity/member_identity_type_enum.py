from framework.common.enums import BaseEnum


class MemberIdentityTypeEnum(BaseEnum):
    """会员身份凭证类型枚举。"""

    MOBILE = (1, "手机号")
    EMAIL = (2, "邮箱")
    USERNAME = (3, "用户名")
    WECHAT = (4, "微信")
    SOCIAL = (5, "社交三方")
