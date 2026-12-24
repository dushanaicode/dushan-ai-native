from framework.common.enums import BaseEnum


class MemberExperienceBizTypeEnum(BaseEnum):
    """会员经验业务类型枚举。"""

    ADMIN = (0, "管理员调整")
    INVITE_REGISTER = (1, "邀新奖励")
    SIGN_IN = (4, "签到奖励")
    LOTTERY = (5, "抽奖奖励")
    ORDER_GIVE = (11, "下单奖励")
    ORDER_GIVE_CANCEL = (12, "下单退款")

    @property
    def is_add(self) -> bool:
        """返回该业务类型是否为增加经验动作。"""
        return self is not MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL

    def format_description(self, experience: int) -> str:
        """按业务类型生成默认经验变更描述。"""
        templates = {
            MemberExperienceBizTypeEnum.ADMIN: "管理员调整 {} 经验",
            MemberExperienceBizTypeEnum.INVITE_REGISTER: "邀请好友获得 {} 经验",
            MemberExperienceBizTypeEnum.SIGN_IN: "签到获得 {} 经验",
            MemberExperienceBizTypeEnum.LOTTERY: "抽奖获得 {} 经验",
            MemberExperienceBizTypeEnum.ORDER_GIVE: "下单获得 {} 经验",
            MemberExperienceBizTypeEnum.ORDER_GIVE_CANCEL: "订单退款扣除 {} 经验",
        }
        return templates[self].format(experience)
