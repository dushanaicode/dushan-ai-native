from framework.common.enums import BaseEnum


class MemberProfileIndexCategoryEnum(BaseEnum):
    """会员画像指标分类枚举。"""

    BASIC = ("basic", "基础属性")
    BEHAVIOR = ("behavior", "行为指标")
    ASSET = ("asset", "资产指标")
    CUSTOM = ("custom", "自定义指标")
