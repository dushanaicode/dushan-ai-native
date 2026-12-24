from framework.common.enums import BaseEnum


class MemberProfileIndexDataTypeEnum(BaseEnum):
    """会员画像指标数据类型枚举。"""

    STRING = ("string", "文本")
    NUMBER = ("number", "数值")
    BOOLEAN = ("boolean", "布尔")
    DATE = ("date", "日期")
    ARRAY = ("array", "数组")
