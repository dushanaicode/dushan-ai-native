from __future__ import annotations

from typing import override

from sqlalchemy import bindparam, select

from framework.starter_database.public import AuthenticationReader, SessionProvider
from framework.starter_di.public import Inject, service
from module_member.dal.dataobject.user.member_user_do import MemberUserDO
from module_system.spi.member.dto.member_auth_subject_dto import MemberAuthSubjectDTO
from module_system.spi.member.member_auth_subject_provider import MemberAuthSubjectProvider

_member = MemberUserDO.__table__
_read_subject = AuthenticationReader.prepare(
    (MemberUserDO,),
    select(
        _member.c.id,
        _member.c.status,
        _member.c.credential_revision,
        _member.c.nickname,
        _member.c.avatar,
        _member.c.mobile,
    ).where(_member.c.id == bindparam("subject_id")),
)


@service(interface=MemberAuthSubjectProvider)
class MemberAuthSubjectProviderAdapter(MemberAuthSubjectProvider):
    """通过受限认证读取器从主库查询会员认证主体投影。"""

    database: SessionProvider = Inject()

    @override
    async def get_subject(self, user_id: int) -> MemberAuthSubjectDTO | None:
        """按会员编号查询主库会员状态与凭据版本。"""
        rows = await _read_subject(self.database, subject_id=user_id)
        if len(rows) > 1:
            raise ValueError("会员认证主体不唯一")
        if not rows:
            return None
        row = rows[0]
        return MemberAuthSubjectDTO(
            id=int(row["id"]),
            status=int(row["status"]),
            credential_revision=int(row["credential_revision"]),
            nickname=row["nickname"],
            avatar=row["avatar"],
            mobile=row["mobile"],
        )
