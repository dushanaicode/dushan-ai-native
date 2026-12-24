from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class RoleMenuAssignmentRespVO(BaseVO):
    """管理后台 - 角色菜单授权基线 Response VO"""

    role_id: Annotated[SnowflakeIdStr, Field(..., description="角色编号")]
    menu_ids: Annotated[list[SnowflakeIdStr], Field(..., description="角色已存储的菜单编号列表")]
    authorization_revision: Annotated[int, Field(..., ge=0, description="授权基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "roleId": "1",
                    "menuIds": ["1", "3", "5"],
                    "authorizationRevision": 1,
                }
            ]
        }
    }
