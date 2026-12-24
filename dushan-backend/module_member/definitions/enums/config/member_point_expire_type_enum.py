from framework.common.enums import BaseEnum


class MemberPointExpireTypeEnum(BaseEnum):
    """会员积分过期策略枚举。"""

    NEVER = (0, "永不过期")
    FIXED_DAYS = (1, "固定天数")
    FIXED_MONTHS = (2, "固定月数")
    END_OF_YEAR = (3, "年底清零")
