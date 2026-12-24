from __future__ import annotations

from framework.common.page import PageResult
from module_member.controller.admin.level.vo.record.member_level_record_resp_vo import (
    MemberLevelRecordRespVO,
)
from module_member.dal.dataobject.level.member_level_record_do import MemberLevelRecordDO


class MemberLevelRecordConvert:
    """会员等级记录响应组装转换器。"""

    @staticmethod
    def to_resp_vo(
        record: MemberLevelRecordDO, nickname: str | None = None
    ) -> MemberLevelRecordRespVO:
        """将等级记录实体与会员昵称组装为后台响应 VO。"""
        resp = MemberLevelRecordRespVO.model_validate(record)
        resp.nickname = nickname
        return resp

    @staticmethod
    def convert_page(
        page_result: PageResult[MemberLevelRecordDO], nickname_map: dict[int, str | None]
    ) -> PageResult[MemberLevelRecordRespVO]:
        """将等级记录分页结果批量补全会员昵称，保留原始总数。"""
        return page_result.map(
            lambda item: MemberLevelRecordConvert.to_resp_vo(item, nickname_map.get(item.user_id))
        )
