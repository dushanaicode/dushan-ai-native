from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.contracts import SnowflakeIdInput
from framework.common.schemas import BaseRequestVO
from framework.common.validator import Mobile, NotBlank, validate_field


class AppAddressUpdateReqVO(BaseRequestVO):
    """用户 App - 更新收件地址 Request VO。"""

    id: Annotated[SnowflakeIdInput, Field(..., description="收件地址编号")]
    name: Annotated[str, Field(..., max_length=32, description="收件人名称")]
    mobile: Annotated[str, Field(..., max_length=32, description="手机号")]
    area_id: Annotated[int, Field(..., ge=1, description="地区编号")]
    detail_address: Annotated[str, Field(..., max_length=256, description="收件详细地址")]
    default_status: Annotated[bool, Field(..., strict=True, description="是否默认地址")]

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "name": "渡山",
                    "mobile": "13312341234",
                    "areaId": 1,
                    "detailAddress": "科技园路 1 号",
                    "defaultStatus": True,
                }
            ]
        }
    }

    @field_validator("name", mode="before")
    @classmethod
    def _validate_name(cls, v: Any) -> Any:
        validate_field(
            "validation.member.recipient_required",
            NotBlank.require_not_blank,
            "name",
            v,
            "收件人名称不能为空白",
        )
        return v

    @field_validator("mobile", mode="before")
    @classmethod
    def _validate_mobile(cls, v: Any) -> Any:
        validate_field(
            "validation.member.mobile_required",
            NotBlank.require_not_blank,
            "mobile",
            v,
            "手机号不能为空",
        )
        validate_field(
            "validation.member.invalid_mobile",
            Mobile.require_mobile,
            "mobile",
            v,
            "手机号格式不正确",
        )
        return v

    @field_validator("detail_address", mode="before")
    @classmethod
    def _validate_detail_address(cls, v: Any) -> Any:
        validate_field(
            "validation.member.address_required",
            NotBlank.require_not_blank,
            "detail_address",
            v,
            "收件详细地址不能为空白",
        )
        return v
