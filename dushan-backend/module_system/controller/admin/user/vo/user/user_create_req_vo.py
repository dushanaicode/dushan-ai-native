from typing import Annotated, Any

from pydantic import Field, field_validator
from pydantic_core import PydanticCustomError

from framework.common.validator import NotEmpty, validate_field
from framework.starter_security.public import (
    DiffField,
    PasswordEncoder,
)
from module_system.controller.admin.user.vo.user.user_save_req_vo import (
    UserBaseReqVO,
)


class UserCreateReqVO(UserBaseReqVO):
    """管理后台 - 用户创建 Request VO（禁止传入主键，必须提供密码）"""

    password: Annotated[
        str,
        DiffField(name="", ignore=True),
        Field(..., description="密码"),
    ]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "username": "dushan",
                    "nickname": "渡山",
                    "remark": "我是一个用户",
                    "deptId": "1024",
                    "postIds": ["1"],
                    "email": "example@example.com",
                    "mobile": "18888888888",
                    "sex": 1,
                    "avatar": "https://www.dushan.info/xxx.png",
                    "password": "ValidPassword1!",
                }
            ]
        }
    }

    @field_validator("password", mode="before")
    @classmethod
    def _validate_password_not_empty(cls, value: Any) -> Any:
        validate_field(
            "validation.system.create_password_required",
            NotEmpty.require_not_empty,
            "password",
            value,
            "创建用户时密码不能为空",
        )
        return value

    @field_validator("password")
    @classmethod
    def validate_password_bytes(cls, value: str) -> str:
        if not 1 <= len(value.encode("utf-8")) <= PasswordEncoder.MAX_BYTES:
            raise PydanticCustomError(
                "validation.system.password_bytes",
                f"密码必须为 1 到 {PasswordEncoder.MAX_BYTES} 个 UTF-8 字节",
                {"args": (PasswordEncoder.MAX_BYTES,)},
            )
        return value
