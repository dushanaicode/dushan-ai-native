from framework.common.enums import BaseEnum


class MemberPointActionEnum(BaseEnum):
    """会员积分流水动作枚举。"""

    ADD = (1, "获取")
    REDUCE = (2, "扣减")
    EXPIRE = (3, "过期")
    FREEZE = (4, "冻结")
    UNFREEZE = (5, "解冻")
