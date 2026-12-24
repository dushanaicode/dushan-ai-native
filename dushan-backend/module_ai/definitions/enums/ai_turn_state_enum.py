from framework.common.enums import BaseEnum


class AiTurnStateEnum(BaseEnum):
    RUNNING = ("running", "进行中")
    WAITING = ("waiting", "待确认")
    COMPLETED = ("completed", "已完成")
    FAILED = ("failed", "失败")
    CANCELLED = ("cancelled", "已取消")
    UNKNOWN = ("unknown", "待核实")
