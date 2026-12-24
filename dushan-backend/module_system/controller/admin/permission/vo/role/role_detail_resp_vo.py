from typing import Annotated

from pydantic import Field

from module_system.controller.admin.permission.vo.role.role_resp_vo import RoleRespVO


class RoleDetailRespVO(RoleRespVO):
    """管理后台 - 角色详情及授权基线 Response VO"""

    authorization_revision: Annotated[int, Field(..., ge=0, description="授权基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "id": "1",
                    "name": "管理员",
                    "code": "admin",
                    "sort": 1024,
                    "status": 1,
                    "remark": "我是一个角色",
                    "dataScope": 1,
                    "dataScopeDeptIds": ["1"],
                    "createTime": "2020-05-20T05:20:00Z",
                    "builtin": 1,
                    "authorizationRevision": 1,
                }
            ]
        }
    }
