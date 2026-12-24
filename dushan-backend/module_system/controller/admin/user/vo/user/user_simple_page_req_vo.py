from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdInput
from framework.common.page import PageQuery


class UserSimplePageReqVO(PageQuery):
    """管理后台 - 员工用户精简分页查询 Request VO。"""

    dept_id: Annotated[
        SnowflakeIdInput | None,
        Field(default=None, description="部门编号，同时筛选子部门"),
    ]
    keyword: Annotated[
        str | None,
        Field(
            default=None,
            max_length=50,
            description="关键词，按用户账号或用户昵称模糊匹配",
        ),
    ]
