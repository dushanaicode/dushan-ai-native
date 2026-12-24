from __future__ import annotations

from framework.common.page import PageResult
from module_member.controller.admin.signin.vo.record.member_sign_in_record_resp_vo import (
    MemberSignInRecordRespVO,
)
from module_member.dal.dataobject.signin.member_sign_in_record_do import MemberSignInRecordDO


class MemberSignInRecordConvert:
    """会员签到记录响应组装转换器。"""

    @staticmethod
    def to_resp_vo(
        record: MemberSignInRecordDO, nickname: str | None = None
    ) -> MemberSignInRecordRespVO:
        """将签到记录实体与会员昵称组装为后台响应 VO。"""
        resp = MemberSignInRecordRespVO.model_validate(record)
        resp.nickname = nickname
        return resp

    @staticmethod
    def convert_page(
        page_result: PageResult[MemberSignInRecordDO], nickname_map: dict[int, str | None]
    ) -> PageResult[MemberSignInRecordRespVO]:
        """将签到记录分页结果批量补全会员昵称，保留原始总数。"""
        return page_result.map(
            lambda item: MemberSignInRecordConvert.to_resp_vo(item, nickname_map.get(item.user_id))
        )
