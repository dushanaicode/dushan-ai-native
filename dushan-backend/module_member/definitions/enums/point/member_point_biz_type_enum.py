from framework.common.enums import BaseEnum


class MemberPointBizTypeEnum(BaseEnum):
    """会员积分业务类型枚举。"""

    SIGN = (1, "签到")
    ADMIN = (2, "管理员修改")
    ORDER_USE = (11, "订单积分抵扣")
    ORDER_USE_CANCEL = (12, "订单积分抵扣退还")
    ORDER_GIVE = (13, "订单积分奖励")
    ORDER_GIVE_CANCEL = (14, "订单积分奖励退还")
    EXPIRE = (21, "积分过期")

    @property
    def is_add(self) -> bool:
        """返回该业务类型默认是否为增加积分动作。"""
        return self in (
            MemberPointBizTypeEnum.SIGN,
            MemberPointBizTypeEnum.ADMIN,
            MemberPointBizTypeEnum.ORDER_USE_CANCEL,
            MemberPointBizTypeEnum.ORDER_GIVE,
        )

    def format_description(self, point: int) -> str:
        """按业务类型生成默认积分流水描述。"""
        templates = {
            MemberPointBizTypeEnum.SIGN: "签到获得 {} 积分",
            MemberPointBizTypeEnum.ADMIN: "管理员修改 {} 积分",
            MemberPointBizTypeEnum.ORDER_USE: "下单使用 {} 积分",
            MemberPointBizTypeEnum.ORDER_USE_CANCEL: "订单取消，退还 {} 积分",
            MemberPointBizTypeEnum.ORDER_GIVE: "下单获得 {} 积分",
            MemberPointBizTypeEnum.ORDER_GIVE_CANCEL: "订单退款，扣除 {} 积分",
            MemberPointBizTypeEnum.EXPIRE: "积分过期，扣除 {} 积分",
        }
        return templates[self].format(point)
