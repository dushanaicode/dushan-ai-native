import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from framework.common.enums import StatusEnum, UserTypeEnum
from module_system.controller.admin.notification.vo.notice.notice_send_req_vo import (
    NoticeSendReqVO,
)
from module_system.controller.admin.notification.vo.notice_log.notice_publisher_info_vo import (
    NoticePublisherInfoVO,
)
from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.dal.dataobject.notification.notice_do import NoticeDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.definitions.enums.notification.notice_type_enum import NoticeTypeEnum
from module_system.definitions.enums.notification.notification_channel_enum import (
    NotificationChannelEnum,
)
from module_system.framework.notification.model.notification_dispatch_result import (
    NotificationDispatchResult,
)
from module_system.service.announcement.announcement_service_impl import (
    AnnouncementServiceImpl,
)
from module_system.service.notification.notice_service_impl import NoticeServiceImpl

pytestmark = pytest.mark.unit


def _admin_user(*, dept_id: int | None = 2001) -> AdminUserDO:
    return AdminUserDO(
        id=1001,
        username="admin",
        nickname="渡山管理员",
        avatar="/avatar.png",
        dept_id=dept_id,
    )


async def test_send_notice_records_publisher_snapshot_from_admin_user():
    """推送通知时，日志与分发上下文中的发布者快照包含账号、昵称、头像和部门 ID。"""
    service = NoticeServiceImpl()
    service.security = SimpleNamespace(current=lambda: SimpleNamespace(account_id="1001"))
    service.notice_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=NoticeDO(
                id=10,
                title="系统升级通知",
                content="<p>正文</p>",
                type=NoticeTypeEnum.SYSTEM.code,
                user_type=UserTypeEnum.ADMIN.code,
                channels=[NotificationChannelEnum.INTERNAL.code],
                publisher="渡山管理员",
                status=StatusEnum.ENABLE.code,
            )
        )
    )
    service.dept_service = SimpleNamespace()
    service.admin_user_service = SimpleNamespace(
        get_user=AsyncMock(return_value=_admin_user()),
        get_user_list=AsyncMock(return_value=[AdminUserDO(id=2002, status=StatusEnum.ENABLE.code)]),
    )
    service.notice_log_service = SimpleNamespace(create_notice_log=AsyncMock(return_value=99))
    service.notification_dispatcher = SimpleNamespace(
        validate_channels=lambda ch: list(ch),
        send_notification=AsyncMock(
            return_value=NotificationDispatchResult(
                total_count=1, delivered_user_ids={2002}, success_user_ids={2002}
            )
        ),
    )

    await service.send_notice(NoticeSendReqVO(id="10", user_ids=["2002"]))

    service.admin_user_service.get_user.assert_awaited_once_with(1001)
    log_bo = service.notice_log_service.create_notice_log.await_args.args[0]
    expected = {
        "id": 1001,
        "username": "admin",
        "nickname": "渡山管理员",
        "avatar": "/avatar.png",
        "dept_id": "2001",
    }
    assert log_bo.publisher_info == expected
    dispatch_ctx = service.notification_dispatcher.send_notification.await_args.args[2]
    assert dispatch_ctx.publisher_info.to_storage_dict() == expected

    vo = NoticePublisherInfoVO.model_validate(log_bo.publisher_info)
    assert vo.id == "1001"
    assert vo.username == "admin"
    assert vo.nickname == "渡山管理员"
    assert vo.avatar == "/avatar.png"
    assert vo.dept_id == "2001"
    assert vo.browser is None
    assert vo.os is None
    assert vo.ipaddr is None


async def test_publish_announcement_records_publisher_snapshot_from_admin_user():
    """发布公告时，站内信发布者快照包含当前管理员的账号、昵称、头像和部门 ID。"""
    service = AnnouncementServiceImpl()
    service.security = SimpleNamespace(current=lambda: SimpleNamespace(account_id="1001"))
    service.admin_user_service = SimpleNamespace(
        get_user_list_by_status=AsyncMock(return_value=[SimpleNamespace(id=2002)]),
        get_user=AsyncMock(return_value=_admin_user()),
    )
    service.notice_service = SimpleNamespace(send_notice_direct=AsyncMock(return_value=1))

    await service._publish_announcement_notice(
        AnnouncementDO(id=20, title="系统维护公告", content="<p>正文</p>")
    )

    service.admin_user_service.get_user.assert_awaited_once_with(1001)
    dto = service.notice_service.send_notice_direct.await_args.args[0]
    expected = {
        "id": 1001,
        "username": "admin",
        "nickname": "渡山管理员",
        "avatar": "/avatar.png",
        "dept_id": "2001",
    }
    assert dto.publisher_info == expected
    vo = NoticePublisherInfoVO.model_validate(dto.publisher_info)
    assert vo.username == "admin"
    assert vo.nickname == "渡山管理员"
    assert vo.dept_id == "2001"


async def test_publish_announcement_handles_anonymous_and_null_dept():
    """无登录身份时快照为 None；用户无部门或记录不存在时快照仍满足 VO 契约。"""
    service = AnnouncementServiceImpl()
    service.notice_service = SimpleNamespace(send_notice_direct=AsyncMock(return_value=1))

    service.security = SimpleNamespace(current=lambda: None)
    service.admin_user_service = SimpleNamespace(
        get_user_list_by_status=AsyncMock(return_value=[SimpleNamespace(id=2002)]),
        get_user=AsyncMock(),
    )
    await service._publish_announcement_notice(
        AnnouncementDO(id=21, title="定时公告", content="<p>正文</p>")
    )
    assert service.notice_service.send_notice_direct.await_args.args[0].publisher_info is None
    service.admin_user_service.get_user.assert_not_awaited()

    service.security = SimpleNamespace(current=lambda: SimpleNamespace(account_id="1001"))
    service.admin_user_service = SimpleNamespace(
        get_user_list_by_status=AsyncMock(return_value=[SimpleNamespace(id=2002)]),
        get_user=AsyncMock(return_value=_admin_user(dept_id=None)),
    )
    await service._publish_announcement_notice(
        AnnouncementDO(id=22, title="无部门发布人公告", content="<p>正文</p>")
    )
    info = service.notice_service.send_notice_direct.await_args.args[0].publisher_info
    assert info == {
        "id": 1001,
        "username": "admin",
        "nickname": "渡山管理员",
        "avatar": "/avatar.png",
        "dept_id": None,
    }
    assert NoticePublisherInfoVO.model_validate(info).dept_id is None


def test_notice_service_impl_has_no_module_level_functions():
    """NoticeServiceImpl 保持单类无模块级函数，build_publisher_info 收归为静态方法。"""
    impl_path = (
        Path(__file__).resolve().parents[2]
        / "dushan-backend"
        / "module_system"
        / "service"
        / "notification"
        / "notice_service_impl.py"
    )
    tree = ast.parse(impl_path.read_text(encoding="utf-8"))
    assert [node.name for node in tree.body if isinstance(node, ast.ClassDef)] == [
        "NoticeServiceImpl"
    ]
    assert [
        node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ] == []
    assert callable(NoticeServiceImpl.build_publisher_info)
