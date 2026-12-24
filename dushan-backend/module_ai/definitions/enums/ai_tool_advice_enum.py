from framework.common.enums import BaseEnum


class AiToolAdviceEnum(BaseEnum):
    RECOMMENDED = ("recommended", "推荐")
    OPTIONAL = ("optional", "按需开启")
    NOT_RECOMMENDED = ("not_recommended", "不建议开启")
    LOCKED = ("locked", "锁定")
