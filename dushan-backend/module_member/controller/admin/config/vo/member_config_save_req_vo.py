from typing import Annotated, Any, ClassVar, Self

from pydantic import Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from framework.common.schemas import BaseRequestVO
from framework.common.validator import AssertTrue, InEnum, validate_field
from module_member.definitions.enums.config.member_point_expire_type_enum import (
    MemberPointExpireTypeEnum,
)

_MAX_INT32 = 2_147_483_647


class MemberConfigSaveReqVO(BaseRequestVO):
    """管理后台 - 会员配置字段 Request VO。"""

    MAX_FIXED_EXPIRE_DAYS: ClassVar[int] = 36_500
    MAX_FIXED_EXPIRE_MONTHS: ClassVar[int] = 1_200

    point_trade_deduct_enable: Annotated[
        bool, Field(default=False, strict=True, description="积分抵扣开关")
    ]
    point_trade_deduct_unit_price: Annotated[
        int, Field(default=0, ge=0, le=_MAX_INT32, description="1 积分抵扣金额（单位：分）")
    ]
    point_trade_deduct_max_price: Annotated[
        int, Field(default=0, ge=0, le=_MAX_INT32, description="单笔积分抵扣上限（单位：分）")
    ]
    point_trade_give_point: Annotated[
        int, Field(default=0, ge=0, le=_MAX_INT32, description="消费 1 元赠送积分数量")
    ]
    point_expire_type: Annotated[
        int,
        Field(
            default=MemberPointExpireTypeEnum.NEVER.code,
            description="积分过期策略，参见 MemberPointExpireTypeEnum",
        ),
    ]
    point_expire_value: Annotated[
        int, Field(default=0, ge=0, le=_MAX_INT32, description="积分过期数值（固定天数或固定月数）")
    ]

    deletion_retention_days: Annotated[
        int, Field(default=180, strict=True, ge=180, le=_MAX_INT32, description="注销后保留天数")
    ]

    @field_validator(
        "point_trade_deduct_unit_price",
        "point_trade_deduct_max_price",
        "point_trade_give_point",
        "point_expire_type",
        "point_expire_value",
        mode="before",
    )
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if isinstance(value, bool):
            raise PydanticCustomError(
                "validation.member.integer_required", "整数字段不能使用布尔值"
            )
        return value

    @field_validator("point_expire_type", mode="after")
    @classmethod
    def _validate_expire_type(cls, value: int) -> int:
        validate_field(
            "validation.member.expiry_policy",
            InEnum.require_in_enum,
            "point_expire_type",
            value,
            MemberPointExpireTypeEnum,
            "积分过期策略不在允许范围内",
        )
        return value

    @model_validator(mode="after")
    def _validate_expire_value(self) -> Self:
        """按积分过期策略校验可表示且可计算的过期数值边界。"""
        validate_field(
            "validation.member.expiry_pair",
            AssertTrue.require_true,
            field_name="point_expire_type",
            value=("point_expire_type" in self.model_fields_set)
            == ("point_expire_value" in self.model_fields_set),
            error_msg="积分过期策略和数值必须同时提交",
        )
        if self.point_expire_type == MemberPointExpireTypeEnum.FIXED_DAYS.code:
            if not (1 <= self.point_expire_value <= self.MAX_FIXED_EXPIRE_DAYS):
                raise PydanticCustomError(
                    "validation.member.expiry_days",
                    f"固定天数过期策略的过期天数必须在 1 到 {self.MAX_FIXED_EXPIRE_DAYS} 之间",
                )
        elif self.point_expire_type == MemberPointExpireTypeEnum.FIXED_MONTHS.code:
            if not (1 <= self.point_expire_value <= self.MAX_FIXED_EXPIRE_MONTHS):
                raise PydanticCustomError(
                    "validation.member.expiry_months",
                    f"固定月数过期策略的过期月数必须在 1 到 {self.MAX_FIXED_EXPIRE_MONTHS} 之间",
                )
        elif self.point_expire_value != 0:
            raise PydanticCustomError(
                "validation.member.expiry_zero", "永不过期或年底清零策略的过期数值必须为 0"
            )
        return self


class MemberConfigUpdateReqVO(MemberConfigSaveReqVO):
    """管理后台仅提交本次变更和对应原值。"""

    original: Annotated[MemberConfigSaveReqVO, Field(description="修改前的字段值")]

    @model_validator(mode="after")
    def _check_original(self) -> Self:
        validate_field(
            "validation.member.config_original_mismatch",
            AssertTrue.require_true,
            field_name="original",
            value=self.model_fields_set - {"original"} == self.original.model_fields_set,
            error_msg="会员配置变更字段与原值不匹配",
        )
        return self
