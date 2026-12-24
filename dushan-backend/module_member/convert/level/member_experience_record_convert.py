from __future__ import annotations

from framework.common.page import PageResult
from module_member.controller.admin.level.vo.experience.member_experience_record_resp_vo import (
    MemberExperienceRecordRespVO,
)
from module_member.dal.dataobject.level.member_experience_record_do import MemberExperienceRecordDO


class MemberExperienceRecordConvert:
    """会员经验记录响应组装转换器。"""

    @staticmethod
    def to_resp_vo(
        record: MemberExperienceRecordDO, nickname: str | None = None
    ) -> MemberExperienceRecordRespVO:
        """将经验记录实体与会员昵称组装为后台响应 VO。"""
        resp = MemberExperienceRecordRespVO.model_validate(record)
        resp.nickname = nickname
        return resp

    @staticmethod
    def convert_page(
        page_result: PageResult[MemberExperienceRecordDO], nickname_map: dict[int, str | None]
    ) -> PageResult[MemberExperienceRecordRespVO]:
        """将经验记录分页结果批量补全会员昵称，保留原始总数。"""
        return page_result.map(
            lambda item: MemberExperienceRecordConvert.to_resp_vo(
                item, nickname_map.get(item.user_id)
            )
        )
