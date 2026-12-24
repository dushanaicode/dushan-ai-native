import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.public import Result
from module_system.controller.admin.announcement.vo.announcement_save_req_vo import (
    AnnouncementSaveReqVO,
)
from module_system.definitions.enums.announcement.announcement_visible_scope_enum import (
    AnnouncementVisibleScopeEnum,
)

pytestmark = pytest.mark.unit


def _base_payload(**overrides):
    payload = {
        "title": "系统维护公告",
        "content": "<p>公告正文</p>",
        "isTop": False,
        "status": 0,
        "sort": 0,
        "publisher": "管理员",
        "category": 1,
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    ("publish_time", "expire_time"),
    [
        ("2026-12-08 10:00:00", "2026-12-06 10:00:00"),
        ("2026-12-08T10:00:00Z", "2026-12-08T09:59:59Z"),
        ("2026-12-08T18:00:00+08:00", "2026-12-08T09:59:59Z"),
        ("2026-12-08T10:00:00", "2026-12-08T09:59:59Z"),
        ("2026-12-08T10:00:00Z", "2026-12-08T09:59:59"),
    ],
)
def test_announcement_save_vo_rejects_expire_time_before_publish_time(publish_time, expire_time):
    """过期时间早于发布时间时，模型在 expireTime 字段上抛出校验错误。"""
    with pytest.raises(ValidationError) as exc_info:
        AnnouncementSaveReqVO.model_validate(
            _base_payload(publishTime=publish_time, expireTime=expire_time)
        )
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("expireTime",)
    assert errors[0]["type"] == "validation.system.expiry_before_publish"
    assert "过期时间不能早于发布时间" in errors[0]["msg"]


@pytest.mark.parametrize(
    ("publish_time", "expire_time"),
    [
        ("2026-12-08 10:00:00", "2026-12-08 10:00:00"),
        ("2026-12-08 10:00:00", "2026-12-09 10:00:00"),
        ("2026-12-08T10:00:00", "2026-12-08T18:00:00+08:00"),
        ("2026-12-08 10:00:00", None),
        (None, "2026-12-08 10:00:00"),
        (None, None),
    ],
)
def test_announcement_save_vo_accepts_valid_time_ranges(publish_time, expire_time):
    """过期时间等于、晚于发布时间或任一为空时校验通过。"""
    vo = AnnouncementSaveReqVO.model_validate(
        _base_payload(publishTime=publish_time, expireTime=expire_time)
    )
    assert vo.publisher == "管理员"


async def test_announcement_expire_before_publish_returns_field_level_422():
    """HTTP 接口收到过期早于发布的请求时返回字段级 422 校验错误。"""
    app = FastAPI()
    GlobalExceptionHandler().register(app)

    @app.post("/announcement/create")
    async def create_endpoint(req_vo: AnnouncementSaveReqVO) -> Result[bool]:
        return Result.success(data=True)

    @app.put("/announcement/update")
    async def update_endpoint(req_vo: AnnouncementSaveReqVO) -> Result[bool]:
        return Result.success(data=True)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        for method, path in (("POST", "/announcement/create"), ("PUT", "/announcement/update")):
            response = await client.request(
                method,
                path,
                json=_base_payload(
                    publishTime="2026-12-08 10:00:00",
                    expireTime="2026-12-06 10:00:00",
                ),
            )
            assert response.status_code == 200
            body = response.json()
            assert body["code"] == 422
            assert body["error"]["fields"] == [
                {"field": "expireTime", "message": "过期时间不能早于发布时间"}
            ]


def test_announcement_save_vo_defaults_visible_scope_to_admin():
    """未传 visibleScope 时默认为仅管理员（2）。"""
    vo = AnnouncementSaveReqVO.model_validate(_base_payload())
    assert vo.visible_scope == AnnouncementVisibleScopeEnum.ADMIN.code


@pytest.mark.parametrize("visible_scope", [0, 1, 2])
def test_announcement_save_vo_accepts_valid_visible_scope(visible_scope):
    """可见范围 0/1/2 均通过校验。"""
    vo = AnnouncementSaveReqVO.model_validate(_base_payload(visibleScope=visible_scope))
    assert vo.visible_scope == visible_scope


@pytest.mark.parametrize("visible_scope", [-1, 3, "1", True, None])
def test_announcement_save_vo_rejects_invalid_visible_scope(visible_scope):
    """非法可见范围（越界、字符串、布尔、空值）被模型校验拒绝。"""
    with pytest.raises(ValidationError) as exc_info:
        AnnouncementSaveReqVO.model_validate(_base_payload(visibleScope=visible_scope))
    errors = exc_info.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == ("visibleScope",)
