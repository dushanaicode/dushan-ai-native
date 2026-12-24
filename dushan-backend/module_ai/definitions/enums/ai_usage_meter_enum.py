from framework.common.enums import BaseEnum


class AiUsageMeterEnum(BaseEnum):
    ACTUAL = ("actual", "实际")
    ESTIMATED = ("estimated", "估算")
    UNKNOWN = ("unknown", "未知")
