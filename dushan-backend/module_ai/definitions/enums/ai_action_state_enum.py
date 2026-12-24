from framework.common.enums import BaseEnum


class AiActionStateEnum(BaseEnum):
    PENDING = ("pending", "待确认")
    EXECUTING = ("executing", "执行中")
    REJECTED = ("rejected", "已拒绝")
    EXPIRED = ("expired", "已过期")
    SUCCEEDED = ("succeeded", "已成功")
    NOT_EXECUTED = ("not_executed", "未执行")
    ROLLED_BACK = ("rolled_back", "已回滚")
    FAILED = ("failed", "未成功")
    UNKNOWN = ("unknown", "待核实")
