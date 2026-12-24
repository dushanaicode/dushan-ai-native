from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.starter_security.public import DiffField
from module_system.controller.admin.user.vo.user.user_save_req_vo import UserBaseReqVO


class UserUpdateReqVO(UserBaseReqVO):
    """管理后台 - 用户修改 Request VO（必须提供主键，禁止传入密码）"""

    id: Annotated[
        SnowflakeIdInput,
        DiffField(name="", ignore=True),
        Field(..., description="用户编号"),
    ]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1024",
                    "username": "dushan",
                    "nickname": "渡山",
                    "remark": "我是一个用户",
                    "deptId": "1024",
                    "postIds": ["1"],
                    "email": "example@example.com",
                    "mobile": "18888888888",
                    "sex": 1,
                    "avatar": "https://www.dushan.info/xxx.png",
                }
            ]
        }
    }
