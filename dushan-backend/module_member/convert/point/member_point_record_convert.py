from __future__ import annotations

from framework.common.page import PageResult
from module_member.controller.admin.point.vo.member_point_record_resp_vo import (
    MemberPointRecordRespVO,
)
from module_member.dal.dataobject.point.member_point_record_do import MemberPointRecordDO


class MemberPointRecordConvert:
    """会员积分记录响应组装转换器。"""

    @staticmethod
    def to_resp_vo(
        record: MemberPointRecordDO, nickname: str | None = None
    ) -> MemberPointRecordRespVO:
        """将积分记录实体与会员昵称组装为后台响应 VO。"""
        resp = MemberPointRecordRespVO.model_validate(record)
        resp.nickname = nickname
        return resp

    @staticmethod
    def convert_page(
        page_result: PageResult[MemberPointRecordDO], nickname_map: dict[int, str | None]
    ) -> PageResult[MemberPointRecordRespVO]:
        """将积分记录分页结果批量补全会员昵称，保留原始总数。"""
        return page_result.map(
            lambda item: MemberPointRecordConvert.to_resp_vo(item, nickname_map.get(item.user_id))
        )
