from framework.common.enums import BaseEnum


class AnnouncementVisibleScopeEnum(BaseEnum):
    """公告可见范围"""

    ALL = (0, "全部")
    MEMBER = (1, "仅会员")
    ADMIN = (2, "仅管理员")
