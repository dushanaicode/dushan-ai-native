from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr, ValidationError

from framework.common.enums import StatusEnum, UserTypeEnum
from framework.common.exception import IllegalArgumentException, ServiceException
from framework.starter_di.public import DiDependency
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from module_system.api.social.dto.social_user_bind_req_dto import SocialUserBindReqDTO
from module_system.api.social.dto.social_wx_qrcode_req_dto import SocialWxQrcodeReqDTO
from module_system.api.social.dto.social_wxa_order_notify_confirm_receive_req_dto import (
    SocialWxaOrderNotifyConfirmReceiveReqDTO,
)
from module_system.api.social.dto.social_wxa_order_upload_shipping_info_req_dto import (
    SocialWxaOrderUploadShippingInfoReqDTO,
)
from module_system.api.social.dto.social_wxa_subscribe_message_send_req_dto import (
    SocialWxaSubscribeMessageSendReqDTO,
)
from module_system.api.social.social_client_api import SocialClientApi
from module_system.api.social.social_client_api_impl import SocialClientApiImpl
from module_system.api.social.social_user_api_impl import SocialUserApiImpl
from module_system.controller.admin.social.social_client_controller import (
    social_client_controller,
)
from module_system.controller.admin.social.vo.client.social_client_save_req_vo import (
    SocialClientSaveReqVO,
)
from module_system.dal.cache.system_cache_key_constants import SystemCacheKeyConstants
from module_system.dal.dataobject.social.social_client_do import SocialClientDO
from module_system.dal.dataobject.social.social_user_bind_do import SocialUserBindDO
from module_system.dal.dataobject.social.social_user_do import SocialUserDO
from module_system.dal.mapper.social.social_user_bind_mapper import SocialUserBindMapper
from module_system.dal.mapper.social.social_user_mapper import SocialUserMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.definitions.enums.social.social_type_enum import SocialTypeEnum
from module_system.service.social.social_client_service_impl import SocialClientServiceImpl
from module_system.service.social.social_user_service_impl import SocialUserServiceImpl

_REAL_ASYNC_CLIENT = httpx.AsyncClient


def _patch_httpx(monkeypatch, handler):
    transport = httpx.MockTransport(handler)

    def _factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_ASYNC_CLIENT(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", _factory)


def _make_social_client_service(
    *,
    client_do: SocialClientDO | None = None,
    cached_values: dict[str, object] | None = None,
):
    store = dict(cached_values) if cached_values is not None else {}
    published: list[tuple[str, object, int | None]] = []
    after_commit_callbacks: list = []

    async def _get(_cache_key, identifier: str):
        if identifier in store:
            return SimpleNamespace(hit=True, value=store[identifier])
        return SimpleNamespace(hit=False, value=None)

    async def _publish(_cache_key, identifier: str, value, _snapshot, ttl_seconds=None):
        store[identifier] = value
        published.append((identifier, value, ttl_seconds))
        return True

    service = SocialClientServiceImpl()
    service.social_client_mapper = SimpleNamespace(
        select_by_social_type_and_user_type=AsyncMock(return_value=client_do),
        select_by_id=AsyncMock(return_value=client_do),
        update_by_id=AsyncMock(),
        delete_by_id=AsyncMock(),
        delete_by_ids=AsyncMock(return_value=1),
    )
    service.cache_handler = SimpleNamespace(
        get=AsyncMock(side_effect=_get),
        capture_generation=AsyncMock(return_value=("gen-1",)),
        publish_loaded_value=AsyncMock(side_effect=_publish),
        delete_many=AsyncMock(return_value=2),
    )
    service.database = SimpleNamespace(
        after_commit=Mock(side_effect=lambda cb, **kw: after_commit_callbacks.append(cb))
    )
    return service, published, after_commit_callbacks


# ==================== 社交绑定、精确解绑与公开昵称 ====================


@pytest.mark.unit
def test_social_mappers_remove_unsafe_openid_and_unguarded_bind_delete_methods():
    """跨应用多命中的 openid 查询与不带用户条件的高危宽删方法均已移除。"""
    assert not hasattr(SocialUserMapper, "select_by_type_and_openid")
    assert not hasattr(SocialUserBindMapper, "delete_by_user_type_and_social_user_id")


@pytest.mark.unit
async def test_bind_social_user_deletes_only_own_existing_binding_and_never_broad_deletes():
    """重新绑定本人原社交记录仅按本人绑定主键精确删除；未查到绑定时不发宽删；绑定他人直接拒绝。"""
    service = SocialUserServiceImpl()
    service.permission_service = SimpleNamespace(require_user_writable=AsyncMock())
    service._auth_social_user = AsyncMock(
        return_value=SocialUserDO(id=801, type=SocialTypeEnum.GITHUB.code, openid="own-openid")
    )

    own_bind = SocialUserBindDO(
        id=501,
        user_id=10,
        user_type=UserTypeEnum.ADMIN.code,
        social_type=SocialTypeEnum.GITHUB.code,
        social_user_id=801,
    )
    service.social_user_bind_mapper = SimpleNamespace(
        select_by_user_type_and_social_user_id=AsyncMock(return_value=own_bind),
        delete_by_id_and_social_user_id=AsyncMock(return_value=1),
        delete_by_user_type_and_user_id_and_social_type=AsyncMock(),
        insert=AsyncMock(),
    )
    req = SocialUserBindReqDTO(
        user_id=10,
        user_type=UserTypeEnum.ADMIN.code,
        type=SocialTypeEnum.GITHUB.code,
        code="auth-code",
        state="auth-state",
    )
    assert await unwrap(SocialUserServiceImpl.bind_social_user)(service, req) == "own-openid"
    service.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_awaited_once_with(
        501, 801
    )
    service.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.assert_awaited_once_with(
        UserTypeEnum.ADMIN.code, 10, SocialTypeEnum.GITHUB.code
    )
    service.social_user_bind_mapper.insert.assert_awaited_once()

    # 首次绑定未查到已有绑定时，绝不按 social_user_id 发宽删，避免并发抢占删掉他人记录
    service.social_user_bind_mapper.select_by_user_type_and_social_user_id = AsyncMock(
        return_value=None
    )
    service.social_user_bind_mapper.delete_by_id_and_social_user_id.reset_mock()
    service.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.reset_mock()
    service.social_user_bind_mapper.insert.reset_mock()
    assert await unwrap(SocialUserServiceImpl.bind_social_user)(service, req) == "own-openid"
    service.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_not_awaited()
    service.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.assert_awaited_once_with(
        UserTypeEnum.ADMIN.code, 10, SocialTypeEnum.GITHUB.code
    )
    service.social_user_bind_mapper.insert.assert_awaited_once()

    # 已绑定其他用户时直接拒绝，零删除零写入
    other_bind = SocialUserBindDO(
        id=502,
        user_id=99,
        user_type=UserTypeEnum.ADMIN.code,
        social_type=SocialTypeEnum.GITHUB.code,
        social_user_id=801,
    )
    service.social_user_bind_mapper.select_by_user_type_and_social_user_id = AsyncMock(
        return_value=other_bind
    )
    service.social_user_bind_mapper.delete_by_id_and_social_user_id.reset_mock()
    service.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.reset_mock()
    service.social_user_bind_mapper.insert.reset_mock()
    with pytest.raises(ServiceException) as conflict:
        await unwrap(SocialUserServiceImpl.bind_social_user)(service, req)
    assert conflict.value.error_code == ErrorCodeConstants.SOCIAL_USER_ALREADY_BOUND
    service.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_not_awaited()
    service.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.assert_not_awaited()
    service.social_user_bind_mapper.insert.assert_not_awaited()


@pytest.mark.unit
async def test_bind_authenticated_social_user_deletes_only_own_binding_row():
    """认证回调绑定入口同样按本人绑定主键精确删除，不越权清理他人绑定。"""
    api = SocialUserApiImpl()
    api.permission_service = SimpleNamespace(require_user_writable=AsyncMock())
    api.security_settings = SimpleNamespace(application_id="dushan")
    social_user = SocialUserDO(id=901, type=SocialTypeEnum.GITHUB.code, openid="cb-openid")
    api.social_user_mapper = SimpleNamespace(
        read=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: social_user))
    )
    own_bind = SocialUserBindDO(
        id=601,
        user_id=20,
        user_type=UserTypeEnum.ADMIN.code,
        social_type=SocialTypeEnum.GITHUB.code,
        social_user_id=901,
    )
    api.social_user_bind_mapper = SimpleNamespace(
        select_by_user_type_and_social_user_id=AsyncMock(return_value=own_bind),
        delete_by_id_and_social_user_id=AsyncMock(return_value=1),
        delete_by_user_type_and_user_id_and_social_type=AsyncMock(),
        insert=AsyncMock(),
    )

    openid = await unwrap(SocialUserApiImpl.bind_authenticated_social_user)(
        api,
        user_id=20,
        user_type=UserTypeEnum.ADMIN.code,
        social_type=SocialTypeEnum.GITHUB.code,
        openid="cb-openid",
        code="c1",
        state="s1",
    )
    assert openid == "cb-openid"
    api.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_awaited_once_with(601, 901)
    api.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.assert_awaited_once_with(
        UserTypeEnum.ADMIN.code, 20, SocialTypeEnum.GITHUB.code
    )

    # 未查到已有绑定时不发 delete_by_id_and_social_user_id
    api.social_user_bind_mapper.select_by_user_type_and_social_user_id = AsyncMock(
        return_value=None
    )
    api.social_user_bind_mapper.delete_by_id_and_social_user_id.reset_mock()
    await unwrap(SocialUserApiImpl.bind_authenticated_social_user)(
        api,
        user_id=20,
        user_type=UserTypeEnum.ADMIN.code,
        social_type=SocialTypeEnum.GITHUB.code,
        openid="cb-openid",
        code="c1",
        state="s1",
    )
    api.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_not_awaited()

    # 已被他人绑定时拒绝且零删除
    api.social_user_bind_mapper.select_by_user_type_and_social_user_id = AsyncMock(
        return_value=SocialUserBindDO(
            id=602,
            user_id=99,
            user_type=UserTypeEnum.ADMIN.code,
            social_type=SocialTypeEnum.GITHUB.code,
            social_user_id=901,
        )
    )
    api.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.reset_mock()
    api.social_user_bind_mapper.insert.reset_mock()
    with pytest.raises(ServiceException) as conflict:
        await unwrap(SocialUserApiImpl.bind_authenticated_social_user)(
            api,
            user_id=20,
            user_type=UserTypeEnum.ADMIN.code,
            social_type=SocialTypeEnum.GITHUB.code,
            openid="cb-openid",
            code="c1",
            state="s1",
        )
    assert conflict.value.error_code == ErrorCodeConstants.SOCIAL_USER_ALREADY_BOUND
    api.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_not_awaited()
    api.social_user_bind_mapper.delete_by_user_type_and_user_id_and_social_type.assert_not_awaited()
    api.social_user_bind_mapper.insert.assert_not_awaited()


@pytest.mark.unit
async def test_unbind_social_user_rejects_wrong_openid_without_deleting_actual_binding():
    """传入他人的 openid 或与本人绑定不符的 openid 时必须拒绝，且不得删除本人绑定。"""
    service = SocialUserServiceImpl()
    service.permission_service = SimpleNamespace(require_user_writable=AsyncMock())
    service.social_user_bind_mapper = SimpleNamespace(
        select_by_user_id_and_user_type_and_social_type=AsyncMock(
            return_value=SocialUserBindDO(
                id=501,
                user_id=10,
                user_type=UserTypeEnum.ADMIN.code,
                social_type=SocialTypeEnum.GITHUB.code,
                social_user_id=801,
            )
        ),
        delete_by_id_and_social_user_id=AsyncMock(return_value=1),
    )
    service.social_user_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=SocialUserDO(
                id=801,
                type=SocialTypeEnum.GITHUB.code,
                openid="owner-openid",
            )
        )
    )

    with pytest.raises(ServiceException) as error:
        await unwrap(SocialUserServiceImpl.unbind_social_user)(
            service, 10, UserTypeEnum.ADMIN.code, SocialTypeEnum.GITHUB.code, "victim-openid"
        )

    assert error.value.error_code == ErrorCodeConstants.SOCIAL_USER_NOT_FOUND
    service.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_not_awaited()


@pytest.mark.unit
async def test_unbind_social_user_deletes_only_matched_binding_row():
    """仅当用户、类型与 openid 精确匹配当前绑定记录时才按该记录主键软删。"""
    service = SocialUserServiceImpl()
    service.permission_service = SimpleNamespace(require_user_writable=AsyncMock())
    service.social_user_bind_mapper = SimpleNamespace(
        select_by_user_id_and_user_type_and_social_type=AsyncMock(
            return_value=SocialUserBindDO(
                id=501,
                user_id=10,
                user_type=UserTypeEnum.ADMIN.code,
                social_type=SocialTypeEnum.GITHUB.code,
                social_user_id=801,
            )
        ),
        delete_by_id_and_social_user_id=AsyncMock(return_value=1),
    )
    service.social_user_mapper = SimpleNamespace(
        select_by_id=AsyncMock(
            return_value=SocialUserDO(
                id=801,
                type=SocialTypeEnum.GITHUB.code,
                openid="owner-openid",
            )
        )
    )

    await unwrap(SocialUserServiceImpl.unbind_social_user)(
        service, 10, UserTypeEnum.ADMIN.code, SocialTypeEnum.GITHUB.code, "owner-openid"
    )

    service.social_user_bind_mapper.delete_by_id_and_social_user_id.assert_awaited_once_with(
        501, 801
    )


@pytest.mark.unit
async def test_auth_social_user_never_falls_back_nickname_to_external_subject():
    """第三方资料缺少昵称与用户名时，不得将外部主体标识写成公开昵称，查询 DTO 显式返回 None。"""
    inserted: list[SocialUserDO] = []

    async def _insert(row: SocialUserDO):
        row.id = 901
        inserted.append(row)
        return row

    service = SocialUserServiceImpl()
    service.permission_service = SimpleNamespace(has_any_roles=AsyncMock(return_value=False))
    service.social_client_service = SimpleNamespace(
        get_auth_user=AsyncMock(
            return_value=SimpleNamespace(
                identity=SimpleNamespace(
                    subject="ext-secret-openid-999",
                    client_id="gh-client",
                    subject_type="user",
                    application_id="dushan-admin",
                    nickname="   ",
                    username=None,
                    avatar=None,
                    raw={"id": "ext-secret-openid-999"},
                ),
                tokens=SimpleNamespace(
                    access_token=SecretStr("tok"), to_storage_json=lambda: SecretStr("{}")
                ),
            )
        )
    )
    service.social_user_mapper = SimpleNamespace(
        read=AsyncMock(return_value=SimpleNamespace(scalar_one_or_none=lambda: None)),
        insert=AsyncMock(side_effect=_insert),
        select_by_id=AsyncMock(side_effect=lambda _id: inserted[0]),
    )
    service.social_user_bind_mapper = SimpleNamespace(
        select_by_user_type_and_social_user_id=AsyncMock(return_value=None),
        select_by_user_id_and_user_type_and_social_type=AsyncMock(
            return_value=SocialUserBindDO(
                id=1, user_id=7, user_type=2, social_type=53, social_user_id=901
            )
        ),
    )

    saved = await unwrap(SocialUserServiceImpl._auth_social_user)(
        service, SocialTypeEnum.GITHUB.code, UserTypeEnum.ADMIN.code, "c1", "s1"
    )
    assert saved.nickname == ""
    assert "ext-secret-openid-999" not in saved.nickname

    dto = await service.get_social_user_by_user_id(
        UserTypeEnum.ADMIN.code, 7, SocialTypeEnum.GITHUB.code
    )
    assert dto is not None and dto.nickname is None and dto.openid == "ext-secret-openid-999"


# ==================== 小程序码 DTO、停用配置拒绝、上游 TTL 与缓存失效 ====================


@pytest.mark.unit
def test_wxa_qrcode_dto_enforces_user_type_width_and_boolean_defaults():
    """小程序码 DTO 必须携带有效用户类型，拒绝零宽或空开关，并统一缺省布尔语义。"""
    valid = SocialWxQrcodeReqDTO(
        user_type=UserTypeEnum.MEMBER.code,
        scene="order=1",
        path="pages/index/index",
    )
    assert valid.user_type == UserTypeEnum.MEMBER.code
    assert valid.width == 430
    assert valid.check_path is True
    assert valid.auto_color is False
    assert valid.hyaline is False

    invalid_payloads = [
        {"scene": "s", "path": "p"},  # 缺 user_type
        {"user_type": 99, "scene": "s", "path": "p"},  # 非法 user_type
        {"user_type": True, "scene": "s", "path": "p"},  # 布尔冒充 int
        {"user_type": 1, "scene": "  ", "path": "p"},  # 空白 scene
        {"user_type": 1, "scene": "s", "path": ""},  # 空 path
        {"user_type": 1, "scene": "s", "path": "p", "width": 0},  # 显式 0 宽
        {"user_type": 1, "scene": "s", "path": "p", "width": 279},  # 低于下限
        {"user_type": 1, "scene": "s", "path": "p", "width": 1281},  # 高于上限
        {"user_type": 1, "scene": "s", "path": "p", "width": None},  # 显式 None
        {"user_type": 1, "scene": "s", "path": "p", "auto_color": None},  # 显式 None
        {"user_type": 1, "scene": "s", "path": "p", "check_path": None},  # 显式 None
        {"user_type": 1, "scene": "s", "path": "p", "hyaline": None},  # 显式 None
    ]
    for payload in invalid_payloads:
        with pytest.raises(ValidationError):
            SocialWxQrcodeReqDTO.model_validate(payload)


@pytest.mark.unit
async def test_disabled_social_client_is_rejected_across_all_seven_wechat_calls(monkeypatch):
    """停用的社交客户端配置在全部七条微信业务调用入口均被直接拒绝，不发出任何上游请求。"""
    called = False

    def _forbidden_http(_request):
        nonlocal called
        called = True
        raise AssertionError("停用配置不得发起外部请求")

    _patch_httpx(monkeypatch, _forbidden_http)
    disabled = SocialClientDO(
        id=1,
        name="停用微信",
        social_type=SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-disabled",
        client_secret="sec",
        status=StatusEnum.DISABLE.code,
    )
    service, _, _ = _make_social_client_service(client_do=disabled)

    calls = [
        unwrap(SocialClientServiceImpl.create_wx_mp_jsapi_signature)(
            service, UserTypeEnum.MEMBER.code, "https://app.example/pay"
        ),
        service.get_wx_ma_phone_number_info(UserTypeEnum.MEMBER.code, "phone-code"),
        service.get_wxa_qrcode(
            SocialWxQrcodeReqDTO(
                user_type=UserTypeEnum.MEMBER.code, scene="s1", path="pages/home/index"
            )
        ),
        service.get_subscribe_template_list(UserTypeEnum.MEMBER.code),
        service.send_subscribe_message(
            SocialWxaSubscribeMessageSendReqDTO(
                user_id=1,
                user_type=UserTypeEnum.MEMBER.code,
                template_title="通知",
                page="pages/home/index",
                messages={"thing1": "测试"},
            ),
            "tmpl-1",
            "openid-1",
        ),
        service.upload_wxa_order_shipping_info(
            UserTypeEnum.MEMBER.code,
            SocialWxaOrderUploadShippingInfoReqDTO(
                openid="openid-1",
                transaction_id="tx-1",
                logistics_type=SocialWxaOrderUploadShippingInfoReqDTO.LOGISTICS_TYPE_VIRTUAL,
                item_desc="虚拟商品",
            ),
        ),
        service.notify_wxa_order_confirm_receive(
            UserTypeEnum.MEMBER.code,
            SocialWxaOrderNotifyConfirmReceiveReqDTO(
                transaction_id="tx-1",
                received_time=datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc),
            ),
        ),
    ]
    for coro in calls:
        with pytest.raises(ServiceException) as error:
            await coro
        assert error.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_AUTH_FAILURE
    assert called is False


@pytest.mark.unit
async def test_access_token_and_ticket_honor_upstream_expires_in_and_mutations_invalidate_cache(
    monkeypatch,
):
    """访问令牌与票据按上游 expires_in 预留余量缓存；客户端更新、停用与删除均提交后精准失效缓存。"""

    def _handler(request: httpx.Request):
        if request.url.path == "/cgi-bin/token":
            return httpx.Response(200, json={"access_token": "tok-live", "expires_in": 1800})
        if request.url.path == "/cgi-bin/ticket/getticket":
            return httpx.Response(
                200, json={"errcode": 0, "ticket": "ticket-live", "expires_in": 120}
            )
        raise AssertionError(request.url.path)

    _patch_httpx(monkeypatch, _handler)
    enabled = SocialClientDO(
        id=42,
        name="公众号",
        social_type=SocialTypeEnum.WECHAT_MP.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-app-old",
        client_secret="sec-1",
        status=StatusEnum.ENABLE.code,
        auth_config={},
    )
    service, published, callbacks = _make_social_client_service(client_do=enabled)

    sig = await unwrap(SocialClientServiceImpl.create_wx_mp_jsapi_signature)(
        service, UserTypeEnum.MEMBER.code, "https://app.example/h5"
    )
    assert sig.app_id == "wx-app-old"
    assert ("access_token:wx-app-old", "tok-live", 1500) in published
    assert ("jsapi_ticket:wx-app-old", "ticket-live", 60) in published

    # 更新 client_id 时同时失效新旧两个标识的令牌和票据缓存
    service.social_client_mapper.select_by_social_type_and_user_type = AsyncMock(return_value=None)
    await unwrap(SocialClientServiceImpl.update_social_client)(
        service,
        SocialClientSaveReqVO(
            id="42",
            name="公众号",
            social_type=SocialTypeEnum.WECHAT_MP.code,
            user_type=UserTypeEnum.MEMBER.code,
            client_id="wx-app-new",
            status=StatusEnum.ENABLE.code,
        ),
    )
    assert len(callbacks) == 1
    await callbacks.pop()()
    service.cache_handler.delete_many.assert_awaited_once_with(
        SystemCacheKeyConstants.SOCIAL_CLIENT,
        (
            "access_token:wx-app-new",
            "jsapi_ticket:wx-app-new",
            "access_token:wx-app-old",
            "jsapi_ticket:wx-app-old",
        ),
    )

    # 停用与删除均注册提交后清理
    service.cache_handler.delete_many.reset_mock()
    await unwrap(SocialClientServiceImpl.update_status)(service, 42, StatusEnum.DISABLE.code)
    await callbacks.pop()()
    service.cache_handler.delete_many.assert_awaited_once_with(
        SystemCacheKeyConstants.SOCIAL_CLIENT,
        ("access_token:wx-app-old", "jsapi_ticket:wx-app-old"),
    )

    service.cache_handler.delete_many.reset_mock()
    await unwrap(SocialClientServiceImpl.delete_social_client)(service, 42)
    await callbacks.pop()()
    service.cache_handler.delete_many.assert_awaited_once_with(
        SystemCacheKeyConstants.SOCIAL_CLIENT,
        ("access_token:wx-app-old", "jsapi_ticket:wx-app-old"),
    )

    # 批量删除为全部被删客户端的 client_id 注册提交后清理
    second = SocialClientDO(
        id=43,
        name="公众号乙",
        social_type=SocialTypeEnum.WECHAT_MP.code,
        user_type=UserTypeEnum.ADMIN.code,
        client_id="wx-app-second",
        client_secret="sec-2",
        status=StatusEnum.ENABLE.code,
        auth_config={},
    )
    by_id = {42: enabled, 43: second}
    service.social_client_mapper.select_by_id = AsyncMock(side_effect=lambda cid: by_id.get(cid))
    service.social_client_mapper.delete_by_ids = AsyncMock(return_value=2)
    service.cache_handler.delete_many.reset_mock()
    deleted_count = await unwrap(SocialClientServiceImpl.delete_social_client_batch)(
        service, [42, 43]
    )
    assert deleted_count == 2
    await callbacks.pop()()
    service.cache_handler.delete_many.assert_awaited_once_with(
        SystemCacheKeyConstants.SOCIAL_CLIENT,
        (
            "access_token:wx-app-old",
            "jsapi_ticket:wx-app-old",
            "access_token:wx-app-second",
            "jsapi_ticket:wx-app-second",
        ),
    )


# ==================== 第三方成功响应严格校验、脱敏错误与物流配对 ====================


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"errcode": 0},
        {"errcode": 0, "phone_info": "bad"},
        {"errcode": 0, "phone_info": {"phoneNumber": "13800138000"}},
        {
            "errcode": 0,
            "phone_info": {
                "phoneNumber": "13800138000",
                "purePhoneNumber": "13800138000",
                "countryCode": "86",
                "watermark": {"timestamp": 0, "appid": "wx-1"},
            },
        },
        {
            "errcode": 0,
            "phone_info": {
                "phoneNumber": "13800138000",
                "purePhoneNumber": "13800138000",
                "countryCode": "86",
                "watermark": {"timestamp": True, "appid": "wx-1"},
            },
        },
        {
            "errcode": 0,
            "phone_info": {
                "phoneNumber": "",
                "purePhoneNumber": "13800138000",
                "countryCode": "86",
                "watermark": {"timestamp": 1700000000, "appid": "wx-1"},
            },
        },
        {"errcode": 40029, "errmsg": "internal-upstream-secret-hint"},
    ],
)
async def test_phone_number_rejects_malformed_success_and_never_leaks_upstream_errmsg(
    monkeypatch, payload
):
    """手机号响应缺字段、伪时间戳或上游报错时均显式失败，且绝不泄露上游 errmsg 或捏造未知错误。"""
    _patch_httpx(monkeypatch, lambda _req: httpx.Response(200, json=payload))
    client_do = SocialClientDO(
        id=1,
        social_type=SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-1",
        client_secret="sec",
        status=StatusEnum.ENABLE.code,
    )
    service, _, _ = _make_social_client_service(
        client_do=client_do, cached_values={"access_token:wx-1": "cached-tok"}
    )

    with pytest.raises(ServiceException) as error:
        await service.get_wx_ma_phone_number_info(UserTypeEnum.MEMBER.code, "code-1")
    assert (
        error.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_PHONE_CODE_ERROR
    )
    assert "internal-upstream-secret-hint" not in error.value.msg
    assert "未知错误" not in error.value.msg


@pytest.mark.unit
@pytest.mark.parametrize(
    ("headers", "body"),
    [
        ({}, b"raw"),
        ({"Content-Type": "text/html"}, b"<html>error</html>"),
        ({"Content-Type": "application/json"}, b'{"errcode": 41030, "errmsg": "secret-page"}'),
        ({"Content-Type": "image/png"}, b""),
    ],
)
async def test_wxa_qrcode_rejects_non_image_or_empty_responses(monkeypatch, headers, body):
    """小程序码响应必须为允许的图片媒体类型且内容非空，JSON 错误不透传上游描述。"""
    _patch_httpx(monkeypatch, lambda _req: httpx.Response(200, headers=headers, content=body))
    client_do = SocialClientDO(
        id=1,
        social_type=SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-1",
        client_secret="sec",
        status=StatusEnum.ENABLE.code,
    )
    service, _, _ = _make_social_client_service(
        client_do=client_do, cached_values={"access_token:wx-1": "cached-tok"}
    )
    req = SocialWxQrcodeReqDTO(
        user_type=UserTypeEnum.MEMBER.code, scene="s1", path="pages/home/index"
    )

    with pytest.raises(ServiceException) as error:
        await service.get_wxa_qrcode(req)
    assert error.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_QRCODE_ERROR
    assert "secret-page" not in error.value.msg
    assert "text/html" not in error.value.msg
    assert "未知错误" not in error.value.msg
    if headers.get("Content-Type") == "text/html":
        assert error.value.msg.endswith("获取小程序码响应媒体类型不受支持")


@pytest.mark.unit
async def test_wxa_qrcode_returns_valid_image_bytes_and_passes_exact_dto_flags(monkeypatch):
    """合法图片响应原样返回字节，且完整透传显式 False 标志，不虚构 scene 或 width。"""
    captured_payload: dict[str, object] = {}

    def _handler(request: httpx.Request):
        import json

        captured_payload.update(json.loads(request.content))
        return httpx.Response(
            200, headers={"Content-Type": "image/png; charset=binary"}, content=b"\x89PNG"
        )

    _patch_httpx(monkeypatch, _handler)
    client_do = SocialClientDO(
        id=1,
        social_type=SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-1",
        client_secret="sec",
        status=StatusEnum.ENABLE.code,
    )
    service, _, _ = _make_social_client_service(
        client_do=client_do, cached_values={"access_token:wx-1": "cached-tok"}
    )
    req = SocialWxQrcodeReqDTO(
        user_type=UserTypeEnum.MEMBER.code,
        scene="oid=42",
        path="pages/order/detail",
        width=320,
        check_path=False,
        auto_color=True,
        hyaline=False,
    )

    image = await service.get_wxa_qrcode(req)
    assert image == b"\x89PNG"
    assert captured_payload == {
        "scene": "oid=42",
        "page": "pages/order/detail",
        "check_path": False,
        "env_version": "release",
        "width": 320,
        "auto_color": True,
        "is_hyaline": False,
    }


@pytest.mark.unit
async def test_subscribe_template_list_validates_required_fields_and_preserves_optional_example(
    monkeypatch,
):
    """订阅模板响应校验 data 列表及每项必有字段，保留合法 0 型别与空 example。"""
    client_do = SocialClientDO(
        id=1,
        social_type=SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-1",
        client_secret="sec",
        status=StatusEnum.ENABLE.code,
    )
    service, _, _ = _make_social_client_service(
        client_do=client_do, cached_values={"access_token:wx-1": "cached-tok"}
    )

    for bad_body in (
        {"errcode": 0},
        {"errcode": 0, "data": "not-list"},
        {"errcode": 0, "data": [{"title": "缺编号", "content": "c", "type": 2}]},
        {"errcode": 0, "data": [{"priTmplId": "t1", "title": "t", "content": "c", "type": True}]},
        {
            "errcode": 0,
            "data": [{"priTmplId": "t1", "title": "t", "content": "c", "type": 2, "example": 123}],
        },
    ):
        _patch_httpx(monkeypatch, lambda _req, b=bad_body: httpx.Response(200, json=b))
        with pytest.raises(ServiceException) as error:
            await service.get_subscribe_template_list(UserTypeEnum.MEMBER.code)
        assert (
            error.value.error_code
            == ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_SUBSCRIBE_TEMPLATE_ERROR
        )

    _patch_httpx(
        monkeypatch,
        lambda _req: httpx.Response(
            200,
            json={
                "errcode": 0,
                "data": [{"priTmplId": "t1", "title": "发货通知", "content": "内容", "type": 0}],
            },
        ),
    )
    templates = await service.get_subscribe_template_list(UserTypeEnum.MEMBER.code)
    assert len(templates) == 1
    assert templates[0].pri_tmpl_id == "t1"
    assert templates[0].type == 0
    assert templates[0].example is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "payload",
    [
        {"logistics_type": 1, "logistics_no": "SF123", "express_company": None},
        {"logistics_type": 1, "logistics_no": None, "express_company": "SF"},
        {"logistics_type": 1, "logistics_no": "  ", "express_company": "SF"},
        {"logistics_type": 1, "logistics_no": None, "express_company": None},
        {"logistics_type": 3, "logistics_no": "SF123", "express_company": None},
    ],
)
def test_wxa_shipping_list_enforces_paired_logistics_fields(payload):
    """物流单号与物流公司必须成对提供且非空白；实体物流缺少物流信息报错，虚拟商品允许空列表。"""
    dto = SocialWxaOrderUploadShippingInfoReqDTO(
        openid="o1", transaction_id="tx1", item_desc="商品", **payload
    )
    with pytest.raises(IllegalArgumentException):
        SocialClientServiceImpl._build_wxa_shipping_list(dto)

    virtual_dto = SocialWxaOrderUploadShippingInfoReqDTO(
        openid="o1",
        transaction_id="tx1",
        item_desc="虚拟商品",
        logistics_type=SocialWxaOrderUploadShippingInfoReqDTO.LOGISTICS_TYPE_VIRTUAL,
    )
    assert SocialClientServiceImpl._build_wxa_shipping_list(virtual_dto) == []


@pytest.mark.unit
async def test_validate_social_client_unique_rejects_unknown_social_type_without_synthetic_label():
    """未知社交类型直接报不支持，不合成伪类型名。"""
    service, _, _ = _make_social_client_service()
    with pytest.raises(ServiceException) as error:
        await service._validate_social_client_unique(None, UserTypeEnum.ADMIN.code, 9999)
    assert error.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_NOT_SUPPORTED
    assert "类型9999" not in error.value.msg


# ==================== 订阅消息被拒绝（43101）不得返回成功 ====================


@pytest.mark.unit
async def test_subscribe_message_rejection_43101_raises_non_retryable_error_and_controller_never_returns_success(
    monkeypatch,
):
    """微信返回 43101（用户拒绝接收）时服务报错且标记不可重试，控制器不得返回 code=0/data=True。"""
    _patch_httpx(
        monkeypatch,
        lambda _req: httpx.Response(
            200,
            json={"errcode": 43101, "errmsg": "user refuse to accept the msg rid: sensitive-rid"},
        ),
    )
    client_do = SocialClientDO(
        id=1,
        social_type=SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
        user_type=UserTypeEnum.MEMBER.code,
        client_id="wx-1",
        client_secret="sec",
        status=StatusEnum.ENABLE.code,
    )
    service, _, _ = _make_social_client_service(
        client_do=client_do, cached_values={"access_token:wx-1": "cached-tok"}
    )
    req_dto = SocialWxaSubscribeMessageSendReqDTO(
        user_id=7,
        user_type=UserTypeEnum.MEMBER.code,
        template_title="发货提醒",
        page="pages/order/detail",
        messages={"thing1": "已发货"},
    )

    with pytest.raises(ServiceException) as error:
        await service.send_subscribe_message(req_dto, "tmpl-1", "openid-1")
    assert (
        error.value.error_code
        == ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_SUBSCRIBE_MESSAGE_ERROR
    )
    assert "43101" in error.value.msg
    assert "sensitive-rid" not in error.value.msg
    assert error.value.context["retryable"] is False

    # 端到端验证控制器在 43101 时绝不返回成功码
    api = SocialClientApiImpl()
    api.social_client_service = service
    api.social_user_service = SimpleNamespace(
        get_social_user_by_user_id=AsyncMock(
            return_value=SimpleNamespace(openid="openid-1", nickname="会员", avatar=None, user_id=7)
        )
    )
    service.get_subscribe_template_list = AsyncMock(
        return_value=[
            SimpleNamespace(
                pri_tmpl_id="tmpl-1", title="发货提醒", content="c", example=None, type=2
            )
        ]
    )

    app = FastAPI()
    handler = GlobalExceptionHandler(debug=False)
    app.add_exception_handler(ServiceException, handler.handle_business_exception)
    app.include_router(social_client_controller, prefix="/admin-api/system")
    for route in social_client_controller.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        for dep in dependant.dependencies:
            if isinstance(dep.call, DiDependency) and dep.call.component is SocialClientApi:
                app.dependency_overrides[dep.call] = lambda: api

    async with asyncio.timeout(30):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = (
                await client.post(
                    "/admin-api/system/social/client/send-subscribe-message",
                    json={
                        "userId": "7",
                        "userType": UserTypeEnum.MEMBER.code,
                        "templateTitle": "发货提醒",
                        "page": "pages/order/detail",
                        "messages": {"thing1": "已发货"},
                    },
                )
            ).json()
            assert (
                resp["code"]
                == ErrorCodeConstants.SOCIAL_CLIENT_WEIXIN_MINI_APP_SUBSCRIBE_MESSAGE_ERROR.code
            ), resp
            assert resp["data"] is None
            assert "sensitive-rid" not in resp["message"]


# ==================== 真库核验（由总管私有实例运行） ====================


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_social_unbind_wrong_openid_and_disabled_wechat_client(
    admin_client, system_app, system_database
):
    """真库核验：错 openid 解绑不误删当前绑定；停用微信配置在真实服务链路被拒绝。"""
    suffix = uuid4().hex[:8]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    async with asyncio.timeout(60):
        # 1. 创建停用的微信小程序配置，验证服务层直接拒绝
        create_client = (
            await admin_client.post(
                "/admin-api/system/social/client/create",
                json={
                    "name": f"停用小程序{suffix}",
                    "socialType": SocialTypeEnum.WECHAT_MINI_PROGRAM.code,
                    "userType": UserTypeEnum.MEMBER.code,
                    "clientId": f"wxa-{suffix}",
                    "clientSecret": "test-secret-value",
                    "status": StatusEnum.DISABLE.code,
                },
            )
        ).json()
        assert create_client["code"] == 0, create_client

        application = system_app.state.application_context
        with application.execution():
            from module_system.service.social.social_client_service import SocialClientService

            social_client_service = application.container.get(SocialClientService)
            with pytest.raises(ServiceException) as disabled_err:
                await social_client_service.get_wxa_qrcode(
                    SocialWxQrcodeReqDTO(
                        user_type=UserTypeEnum.MEMBER.code,
                        scene="s1",
                        path="pages/home/index",
                    )
                )
            assert disabled_err.value.error_code == ErrorCodeConstants.SOCIAL_CLIENT_AUTH_FAILURE

        # 2. 写入两条同渠道不同 openid 社交用户记录并绑定给当前 admin，验证错 openid 拒绝、真 openid 精确解绑
        owner_openid = f"own-{suffix}"
        other_openid = f"oth-{suffix}"
        with system_database[2].cursor() as cursor:
            cursor.execute(
                "INSERT INTO system_social_user "
                "(id, type, openid, token, raw_token_info, nickname, avatar, raw_user_info, code, state, client_id, subject_type, application_id, creator, create_time, updater, update_time, deleted) "
                "VALUES "
                "(%s, %s, %s, 't1', '{}', '本人昵称', NULL, '{}', 'c1', 's1', 'cid', 'user', 'dushan-admin', 'sys', %s, 'sys', %s, 0), "
                "(%s, %s, %s, 't2', '{}', '他人昵称', NULL, '{}', 'c2', 's2', 'cid', 'user', 'dushan-admin', 'sys', %s, 'sys', %s, 0)",
                (
                    9800001,
                    SocialTypeEnum.GITHUB.code,
                    owner_openid,
                    now,
                    now,
                    9800002,
                    SocialTypeEnum.GITHUB.code,
                    other_openid,
                    now,
                    now,
                ),
            )
            cursor.execute(
                "INSERT INTO system_social_user_bind "
                "(id, user_id, user_type, social_type, social_user_id, creator, create_time, updater, update_time, deleted) "
                "VALUES (%s, 10100000010001, %s, %s, %s, 'sys', %s, 'sys', %s, 0)",
                (
                    9800101,
                    UserTypeEnum.ADMIN.code,
                    SocialTypeEnum.GITHUB.code,
                    9800001,
                    now,
                    now,
                ),
            )

        wrong_unbind = (
            await admin_client.request(
                "DELETE",
                "/admin-api/system/social/user/unbind",
                json={"type": SocialTypeEnum.GITHUB.code, "openid": other_openid},
            )
        ).json()
        assert wrong_unbind["code"] == ErrorCodeConstants.SOCIAL_USER_NOT_FOUND.code, wrong_unbind

        with system_database[2].cursor() as cursor:
            cursor.execute("SELECT deleted FROM system_social_user_bind WHERE id = %s", (9800101,))
            assert cursor.fetchone() == (0,)

        right_unbind = (
            await admin_client.request(
                "DELETE",
                "/admin-api/system/social/user/unbind",
                json={"type": SocialTypeEnum.GITHUB.code, "openid": owner_openid},
            )
        ).json()
        assert right_unbind["code"] == 0, right_unbind

        with system_database[2].cursor() as cursor:
            cursor.execute("SELECT deleted FROM system_social_user_bind WHERE id = %s", (9800101,))
            assert cursor.fetchone() == (1,)
