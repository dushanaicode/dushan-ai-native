from framework.common.enums import BaseEnum


class MemberTagActionEnum(BaseEnum):
    """会员标签批量打标操作枚举。"""

    ADD = ("add", "打标")
    REMOVE = ("remove", "移出")
