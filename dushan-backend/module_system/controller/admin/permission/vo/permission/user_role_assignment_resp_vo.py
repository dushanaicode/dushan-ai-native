from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class UserRoleAssignmentRespVO(BaseVO):
    """管理后台 - 用户角色授权基线 Response VO"""

    user_id: Annotated[SnowflakeIdStr, Field(..., description="用户编号")]
    role_ids: Annotated[list[SnowflakeIdStr], Field(..., description="用户已存储的角色编号列表")]
    authorization_revision: Annotated[int, Field(..., ge=0, description="授权基线版本")]
    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "userId": "1",
                    "roleIds": ["1", "3", "5"],
                    "authorizationRevision": 1,
                }
            ]
        }
    }
