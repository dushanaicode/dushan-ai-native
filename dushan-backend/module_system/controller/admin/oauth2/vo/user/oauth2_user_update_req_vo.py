from typing import Annotated, Any

from pydantic import Field, field_validator

from framework.common.schemas import BaseRequestVO
from framework.common.validator import NotEmpty, Size, validate_field


class OAuth2UserUpdateReqVO(BaseRequestVO):
    """管理后台 - OAuth2 更新用户基本信息 Request VO"""

    nickname: Annotated[str, Field(..., description="用户昵称")]
    sex: Annotated[int | None, Field(None, description="用户性别，参见 CommonSexEnum 枚举类")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "nickname": "渡山",
                    "sex": 1,
                }
            ]
        }
    }

    @field_validator("nickname", mode="before")
    @classmethod
    def _validate_nickname(cls, v: Any) -> Any:
        validate_field(
            "validation.system.nickname_required",
            NotEmpty.require_not_empty,
            field_name="nickname",
            value=v,
            error_msg="用户昵称不能为空",
        )
        validate_field(
            "validation.system.profile_nickname_length",
            Size.require_size,
            field_name="nickname",
            value=v,
            min_length=0,
            max_length=30,
            error_msg="用户昵称长度不能超过 30 个字符",
        )
        return v
