import inspect
from datetime import datetime

import pytest

from framework.common.enums import UserTypeEnum
from framework.common.page import PageResult
from framework.common.utils import ConversionUtils
from module_system.api.user.dto.admin_user_resp_dto import AdminUserRespDTO
from module_system.controller.admin.logger.vo.login_log.login_log_resp_vo import LoginLogRespVO
from module_system.controller.admin.logger.vo.operate_log.operate_log_resp_vo import (
    OperateLogRespVO,
)
from module_system.convert.notification.notice_log_convert import NoticeLogConvert
from module_system.dal.dataobject.logger.login_log_do import LoginLogDO
from module_system.dal.dataobject.logger.operate_log_do import OperateLogDO
from module_system.dal.dataobject.notification.notice_log_do import NoticeLogDO
from module_system.dal.dataobject.notification.notice_message_do import NoticeMessageDO
from module_system.definitions.enums.logger.logger_login_result_enum import LoggerLoginResultEnum
from module_system.definitions.enums.logger.login_log_type_enum import LoginLogTypeEnum
from module_system.spi.member.dto.member_recipient_dto import MemberRecipientDTO


@pytest.mark.parametrize("with_user", [True, False])
def test_notice_log_detail_converts_message_entities(with_user):
    created = datetime(2026, 10, 5, 10, 30)
    user_id = 9_007_199_254_740_995
    message = NoticeMessageDO(
        id=9_007_199_254_740_996,
        user_id=user_id,
        user_type=2,
        read_status=True,
        read_time=created,
        create_time=created,
    )
    log = NoticeLogDO(
        id=9_007_199_254_740_997,
        notice_id=9_007_199_254_740_998,
        notice_title="通知明细",
        notice_type=2,
        push_target_type=1,
        push_channels=["INTERNAL"],
        total_count=1,
        success_count=1,
        fail_count=0,
        partial_fail_count=0,
        skipped_count=0,
        partial_skipped_count=0,
        unknown_count=0,
        final_delivered_count=0,
        push_status=1,
        create_time=created,
    )
    user_map = (
        {user_id: AdminUserRespDTO(id=user_id, username="demo", nickname="演示用户", status=1)}
        if with_user
        else {}
    )

    response = NoticeLogConvert.convert_detail(log, [message], user_map, {}).to_response()

    assert response["id"] == str(log.id)
    assert response["messages"] == [
        {
            "id": str(message.id),
            "userId": str(user_id),
            "username": "demo" if with_user else None,
            "nickname": "演示用户" if with_user else None,
            "userType": 2,
            "readStatus": True,
            "readTime": "2026-10-05T10:30:00",
            "createTime": "2026-10-05T10:30:00",
        }
    ]


def test_notice_log_detail_requires_member_map_and_isolates_user_types():
    """convert_detail 要求显式传入 member_map，且按 user_type 分别回填管理员与会员信息。"""
    param = inspect.signature(NoticeLogConvert.convert_detail).parameters["member_map"]
    assert param.default is inspect.Parameter.empty

    created = datetime(2026, 10, 5, 10, 30)
    shared_id = 9_007_199_254_740_995
    admin_msg = NoticeMessageDO(
        id=9_007_199_254_740_996,
        user_id=shared_id,
        user_type=UserTypeEnum.ADMIN.code,
        read_status=False,
        read_time=None,
        create_time=created,
    )
    member_msg = NoticeMessageDO(
        id=9_007_199_254_740_997,
        user_id=shared_id,
        user_type=UserTypeEnum.MEMBER.code,
        read_status=True,
        read_time=created,
        create_time=created,
    )
    log = NoticeLogDO(
        id=9_007_199_254_740_998,
        notice_id=9_007_199_254_740_999,
        notice_title="通知明细",
        notice_type=2,
        push_target_type=1,
        push_channels=["INTERNAL"],
        total_count=2,
        success_count=2,
        fail_count=0,
        partial_fail_count=0,
        skipped_count=0,
        partial_skipped_count=0,
        unknown_count=0,
        final_delivered_count=0,
        push_status=1,
        create_time=created,
    )
    user_map = {
        shared_id: AdminUserRespDTO(id=shared_id, username="admin_u", nickname="管理员", status=1)
    }
    member_map = {
        shared_id: MemberRecipientDTO(id=shared_id, username="member_u", nickname="会员", status=1)
    }

    with pytest.raises(TypeError):
        NoticeLogConvert.convert_detail(log, [admin_msg], user_map)

    response = NoticeLogConvert.convert_detail(
        log, [admin_msg, member_msg], user_map, member_map
    ).to_response()
    assert [(m["userType"], m["username"], m["nickname"]) for m in response["messages"]] == [
        (UserTypeEnum.ADMIN.code, "admin_u", "管理员"),
        (UserTypeEnum.MEMBER.code, "member_u", "会员"),
    ]

    empty_member_response = NoticeLogConvert.convert_detail(
        log, [member_msg], user_map, {}
    ).to_response()
    assert [
        (m["userType"], m["username"], m["nickname"]) for m in empty_member_response["messages"]
    ] == [
        (UserTypeEnum.MEMBER.code, None, None),
    ]


def test_login_log_page_and_export_preserve_empty_username():
    logs = [
        LoginLogDO(
            id=log_id,
            log_type=LoginLogTypeEnum.LOGOUT_SELF.code,
            user_id=7,
            user_type=UserTypeEnum.ADMIN.code,
            username=username,
            result=LoggerLoginResultEnum.SUCCESS.code,
            user_ip="127.0.0.1",
            create_time=datetime(2026, 10, 5, 10, 30),
        )
        for log_id, username in ((1, "admin"), (2, ""))
    ]
    page = PageResult(items=logs, total=len(logs))

    assert [log.username for log in page.convert(LoginLogRespVO).items] == ["admin", ""]
    export_rows = ConversionUtils.list_to_vo_list(page.items, LoginLogRespVO)
    assert [log.username for log in export_rows] == ["admin", ""]


def test_operate_log_page_and_export_preserve_empty_request_method():
    logs = [
        OperateLogDO(
            id=log_id,
            trace_id="trace",
            user_id=7,
            type="SYSTEM 用户",
            sub_type="查询用户",
            biz_id=0,
            request_method=method,
            request_url=url,
            user_ip="",
            user_agent="",
            create_time=datetime(2026, 10, 5, 10, 30),
        )
        for log_id, method, url in ((1, "GET", "/admin-api/system/user/page"), (2, "", ""))
    ]
    page = PageResult(items=logs, total=len(logs))

    assert [log.request_method for log in page.convert(OperateLogRespVO).items] == ["GET", ""]
    export_rows = ConversionUtils.list_to_vo_list(page.items, OperateLogRespVO)
    assert [log.request_method for log in export_rows] == ["GET", ""]
