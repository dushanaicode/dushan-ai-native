from __future__ import annotations

import ast
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from inspect import unwrap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from framework.common.exception import IllegalArgumentException, ServiceException
from framework.starter_di.context.application_context import ApplicationContext
from framework.starter_job.public import JobContext, JobTriggerKind
from module_system.controller.admin.announcement.vo.announcement_save_req_vo import (
    AnnouncementSaveReqVO,
)
from module_system.dal.dataobject.announcement.announcement_do import AnnouncementDO
from module_system.dal.mapper.announcement.announcement_mapper import AnnouncementMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.announcement.announcement_status_enum import (
    AnnouncementStatusEnum,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)
from module_system.job.announcement.announcement_publish_job import AnnouncementPublishJob
from module_system.job.system_job_parameters import SystemJobParameters
from module_system.service.announcement.announcement_service_impl import AnnouncementServiceImpl

pytestmark = pytest.mark.unit


def _base_announcement_payload(**overrides):
    payload = {
        "title": "系统公告",
        "content": "<p>正文</p>",
        "isTop": False,
        "status": AnnouncementStatusEnum.DRAFT.code,
        "sort": 0,
        "publisher": "管理员",
        "category": 1,
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    "status",
    [
        AnnouncementStatusEnum.WAIT_PUBLISH.code,
        AnnouncementStatusEnum.PUBLISHED.code,
        AnnouncementStatusEnum.EXPIRED.code,
        99,
        None,
    ],
)
def test_announcement_save_vo_only_allows_draft_status(status):
    """创建和修改公告仅允许草稿状态，禁止绕过状态机直接写入待发布、已发布或已过期。"""
    with pytest.raises(ValidationError) as exc_info:
        AnnouncementSaveReqVO.model_validate(_base_announcement_payload(status=status))
    assert exc_info.value.errors()[0]["loc"] == ("status",)


@pytest.mark.parametrize(
    "current_status",
    [AnnouncementStatusEnum.PUBLISHED.code, AnnouncementStatusEnum.EXPIRED.code],
)
async def test_update_announcement_rejects_published_or_expired_records(current_status):
    """已发布或已过期的公告禁止通过编辑接口回退修改。"""
    existing = AnnouncementDO(id=42, status=current_status)
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        select_for_update=AsyncMock(return_value=existing),
        select_by_id=AsyncMock(return_value=existing),
        update_by_id=AsyncMock(),
    )
    service.rich_text_policy = SimpleNamespace(sanitize=lambda text: text)

    req = AnnouncementSaveReqVO.model_validate(_base_announcement_payload(id="42"))
    with pytest.raises(ServiceException) as exc_info:
        await unwrap(AnnouncementServiceImpl.update_announcement)(service, req)
    assert exc_info.value.error_code == ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR
    service.announcement_mapper.update_by_id.assert_not_awaited()


async def test_delete_announcement_batch_rejects_empty_ids():
    """批量删除公告拒绝空编号列表，不静默返回 0。"""
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(delete_by_ids=AsyncMock())
    with pytest.raises(IllegalArgumentException):
        await unwrap(AnnouncementServiceImpl.delete_announcement_batch)(service, [])
    service.announcement_mapper.delete_by_ids.assert_not_awaited()


async def test_schedule_and_manual_publish_reject_expired_announcement():
    """定时发布拒绝过期时间不晚于发布时间；手动发布拒绝已过有效期的公告。"""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    service = AnnouncementServiceImpl()
    service._publish_announcement_notice = AsyncMock()

    bad_schedule = AnnouncementDO(
        id=11,
        status=AnnouncementStatusEnum.DRAFT.code,
        publish_time=now + timedelta(hours=2),
        expire_time=now + timedelta(hours=2),
    )
    service.announcement_mapper = SimpleNamespace(
        select_for_update=AsyncMock(return_value=bad_schedule),
        select_by_id=AsyncMock(return_value=bad_schedule),
        update_by_id=AsyncMock(),
    )
    with pytest.raises(ServiceException) as sched_exc:
        await unwrap(AnnouncementServiceImpl.schedule_announcement_publish)(service, 11)
    assert sched_exc.value.error_code == ErrorCodeConstants.ANNOUNCEMENT_PUBLISH_TIME_INVALID

    expired_manual = AnnouncementDO(
        id=12,
        status=AnnouncementStatusEnum.DRAFT.code,
        visible_scope=AnnouncementVisibleScopeEnum.ADMIN.code,
        expire_time=now - timedelta(seconds=1),
    )
    service.announcement_mapper = SimpleNamespace(
        select_for_update=AsyncMock(return_value=expired_manual),
        update_by_id=AsyncMock(),
    )
    with pytest.raises(ServiceException) as manual_exc:
        await unwrap(AnnouncementServiceImpl.publish_announcement)(service, 12)
    assert manual_exc.value.error_code == ErrorCodeConstants.ANNOUNCEMENT_STATUS_ERROR
    service.announcement_mapper.update_by_id.assert_not_awaited()
    service._publish_announcement_notice.assert_not_awaited()


async def test_scheduled_publish_rechecks_withdrawn_postponed_and_expired_under_lock(monkeypatch):
    """定时发布在加行锁后重查实时状态与期限：撤回草稿、延后发布不发布，已过期直接转已过期。"""
    now = datetime(2026, 12, 13, 12, 0, 0)

    @asynccontextmanager
    async def transaction(**_options):
        yield

    monkeypatch.setattr(
        ApplicationContext, "lookup", Mock(return_value=SimpleNamespace(transaction=transaction))
    )

    withdrawn = AnnouncementDO(
        id=1,
        status=AnnouncementStatusEnum.DRAFT.code,
        publish_time=now - timedelta(minutes=1),
        expire_time=now + timedelta(hours=1),
        visible_scope=AnnouncementVisibleScopeEnum.ADMIN.code,
    )
    postponed = AnnouncementDO(
        id=2,
        status=AnnouncementStatusEnum.WAIT_PUBLISH.code,
        publish_time=now + timedelta(minutes=10),
        expire_time=now + timedelta(hours=2),
        visible_scope=AnnouncementVisibleScopeEnum.ADMIN.code,
    )
    expired = AnnouncementDO(
        id=3,
        status=AnnouncementStatusEnum.WAIT_PUBLISH.code,
        publish_time=now - timedelta(hours=2),
        expire_time=now - timedelta(seconds=5),
        visible_scope=AnnouncementVisibleScopeEnum.ADMIN.code,
    )
    valid = AnnouncementDO(
        id=4,
        status=AnnouncementStatusEnum.WAIT_PUBLISH.code,
        publish_time=now - timedelta(minutes=1),
        expire_time=now + timedelta(hours=1),
        visible_scope=AnnouncementVisibleScopeEnum.ADMIN.code,
    )

    candidates = [
        AnnouncementDO(id=1),
        AnnouncementDO(id=2),
        AnnouncementDO(id=3),
        AnnouncementDO(id=4),
    ]
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        select_pending_announcements=AsyncMock(return_value=candidates),
        select_for_update=AsyncMock(side_effect=[withdrawn, postponed, expired, valid]),
        update_by_id=AsyncMock(),
    )
    service._publish_announcement_notice = AsyncMock()

    published_count = await service.publish_due_announcements(now)
    assert published_count == 1
    assert withdrawn.status == AnnouncementStatusEnum.DRAFT.code
    assert postponed.status == AnnouncementStatusEnum.WAIT_PUBLISH.code
    assert expired.status == AnnouncementStatusEnum.EXPIRED.code
    assert valid.status == AnnouncementStatusEnum.PUBLISHED.code
    service._publish_announcement_notice.assert_awaited_once_with(valid)


async def test_publish_job_expires_before_publishing_and_mapper_enforces_time_bounds():
    """定时任务先过期再发布；Mapper 过期覆盖待发布公告并拦截未到发布时间的读取。"""
    call_order: list[str] = []

    async def expire(current_time):
        call_order.append("expire")
        return 2

    async def publish_due(current_time):
        call_order.append("publish")
        return 1

    job = AnnouncementPublishJob()
    job.announcement_service = SimpleNamespace(
        expire_announcements=AsyncMock(side_effect=expire),
        publish_due_announcements=AsyncMock(side_effect=publish_due),
    )
    context = JobContext(
        job_id="1",
        handler_key="system.announcement.publish",
        request_id="req-1",
        attempt=1,
        trigger=JobTriggerKind.MANUAL,
        scheduled_at=datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc),
    )
    summary = await job.execute(SystemJobParameters(), context)
    assert call_order == ["expire", "publish"]
    assert summary == "公告任务完成：发布 1 条，过期 2 条"

    mapper = AnnouncementMapper()
    write_result = SimpleNamespace(rowcount=1)
    mapper.write = AsyncMock(return_value=write_result)
    now = datetime(2026, 12, 13, 12, 0, 0)
    await mapper.expire_published(now)
    expire_sql = str(mapper.write.await_args.args[0])
    assert "IN" in expire_sql

    read_result = SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
    mapper.read = AsyncMock(return_value=read_result)
    await mapper.select_pending_announcements(now)
    pending_sql = str(mapper.read.await_args.args[0])
    assert "expire_time" in pending_sql


async def test_expire_announcements_normalizes_aware_time_and_rejects_null_without_assert():
    """过期清理归一化带时区时间为 UTC 朴素时间，空时间报参数错误，且实现中无 assert。"""
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        expire_published=AsyncMock(return_value=1),
        select_pending_announcements=AsyncMock(return_value=[]),
    )

    aware_time = datetime(2026, 12, 13, 20, 0, 0, tzinfo=timezone(timedelta(hours=8)))
    assert await service.expire_announcements(aware_time) == 1
    passed_time = service.announcement_mapper.expire_published.await_args.args[0]
    assert passed_time == datetime(2026, 12, 13, 12, 0, 0)
    assert passed_time.tzinfo is None

    with pytest.raises(IllegalArgumentException):
        await service.expire_announcements(None)
    with pytest.raises(IllegalArgumentException):
        await service.publish_due_announcements(None)

    impl_path = (
        Path(__file__).resolve().parents[2]
        / "dushan-backend"
        / "module_system"
        / "service"
        / "announcement"
        / "announcement_service_impl.py"
    )
    tree = ast.parse(impl_path.read_text(encoding="utf-8"))
    assert [node for node in ast.walk(tree) if isinstance(node, ast.Assert)] == []


@pytest.mark.parametrize("clear", [False, True])
async def test_update_title_preserves_announcement_options(clear):
    old = dict(
        visible_scope=AnnouncementVisibleScopeEnum.ALL.code,
        publish_time=datetime(2030, 1, 1),
        expire_time=datetime(2030, 1, 2),
        is_top=True,
        sort=17,
    )
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        select_for_update=AsyncMock(return_value=AnnouncementDO(id=42, status=0, **old)),
        update_by_id=AsyncMock(),
    )
    service.rich_text_policy = SimpleNamespace(sanitize=lambda content: content)
    payload = _base_announcement_payload(id="42", title="新标题")
    del payload["isTop"], payload["sort"]
    if clear:
        payload.update(publishTime=None, expireTime=None)

    await unwrap(service.update_announcement)(service, AnnouncementSaveReqVO(**payload))

    written = vars(service.announcement_mapper.update_by_id.await_args.args[0])
    assert written["title"] == "新标题"
    expected = old | (dict(publish_time=None, expire_time=None) if clear else {})
    assert (old | written).items() >= expected.items()


@pytest.mark.parametrize(
    "change",
    [{"publishTime": "2030-01-03T00:00:00Z"}, {"expireTime": "2029-12-31T23:59:59Z"}],
)
async def test_announcement_validates_against_retained_time(change):
    service = AnnouncementServiceImpl()
    service.announcement_mapper = SimpleNamespace(
        select_for_update=AsyncMock(
            return_value=AnnouncementDO(
                id=42,
                status=0,
                publish_time=datetime(2030, 1, 1),
                expire_time=datetime(2030, 1, 2),
            )
        ),
        update_by_id=AsyncMock(),
    )
    request = AnnouncementSaveReqVO(**_base_announcement_payload(id="42", **change))
    with pytest.raises(IllegalArgumentException):
        await unwrap(service.update_announcement)(service, request)
    service.announcement_mapper.update_by_id.assert_not_awaited()
