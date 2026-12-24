from datetime import date, datetime
from typing import Annotated

from pydantic import Field

from framework.common.contracts import SnowflakeIdStr
from framework.common.schemas import BaseVO


class MemberUserRespVO(BaseVO):
    """管理后台 - 会员用户 Response VO。"""

    id: Annotated[SnowflakeIdStr, Field(..., description="会员编号")]
    username: Annotated[str | None, Field(default=None, description="会员用户名")]
    mobile: Annotated[str | None, Field(default=None, description="手机号码")]
    email: Annotated[str | None, Field(default=None, description="邮箱")]
    status: Annotated[int, Field(..., description="状态，参见 StatusEnum")]
    nickname: Annotated[str | None, Field(default=None, description="会员昵称")]
    avatar: Annotated[str | None, Field(default=None, description="会员头像")]
    name: Annotated[str | None, Field(default=None, description="真实姓名")]
    sex: Annotated[int | None, Field(default=None, description="性别，参见 CommonSexEnum")]
    birthday: Annotated[date | None, Field(default=None, description="出生日期")]
    area_id: Annotated[int | None, Field(default=None, description="所在地编号")]
    area_name: Annotated[str | None, Field(default=None, description="所在地全称")]
    mark: Annotated[str | None, Field(default=None, description="会员备注")]
    point: Annotated[int, Field(default=0, description="积分余额")]
    experience: Annotated[int, Field(default=0, description="会员经验")]
    tag_ids: Annotated[
        list[SnowflakeIdStr], Field(default_factory=list, description="会员标签编号列表")
    ]
    tag_names: Annotated[list[str], Field(default_factory=list, description="会员标签名称列表")]
    level_id: Annotated[SnowflakeIdStr | None, Field(default=None, description="会员等级编号")]
    level_name: Annotated[str | None, Field(default=None, description="会员等级名称")]
    group_id: Annotated[SnowflakeIdStr | None, Field(default=None, description="会员分组编号")]
    group_name: Annotated[str | None, Field(default=None, description="会员分组名称")]
    register_ip: Annotated[str | None, Field(default=None, description="注册 IP")]
    register_terminal: Annotated[
        int | None, Field(default=None, description="注册终端，参见 TerminalEnum")
    ]
    login_ip: Annotated[str | None, Field(default=None, description="最后登录 IP")]
    login_date: Annotated[datetime | None, Field(default=None, description="最后登录时间")]
    create_time: Annotated[datetime | None, Field(default=None, description="创建时间")]
