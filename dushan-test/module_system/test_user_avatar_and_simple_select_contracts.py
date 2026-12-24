from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from typing import get_type_hints
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from framework.common.enums import StatusEnum
from framework.common.exception import GlobalErrorCodeConstants, IllegalArgumentException
from framework.common.page import PageResult
from framework.starter_di.public import DiDependency
from framework.starter_security.public import SecurityErrorCodes, SecurityRealm
from framework.starter_web.public import RoutePolicy
from module_system.controller.admin.user.user_controller import UserController, user_controller
from module_system.controller.admin.user.vo.profile.user_profile_update_req_vo import (
    UserProfileUpdateReqVO,
)
from module_system.controller.admin.user.vo.user import user_save_req_vo
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.controller.admin.user.vo.user.user_save_req_vo import (
    ADMIN_AVATAR_MAX_LENGTH,
    UserBaseReqVO,
)
from module_system.controller.admin.user.vo.user.user_simple_page_req_vo import (
    UserSimplePageReqVO,
)
from module_system.controller.admin.user.vo.user.user_update_req_vo import UserUpdateReqVO
from module_system.dal.dataobject.dept.dept_do import DeptDO
from module_system.dal.dataobject.user.admin_user_do import AdminUserDO
from module_system.service.dept.dept_service import DeptService
from module_system.service.user.admin_user_service import AdminUserService
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl


@pytest.mark.unit
def test_user_service_uses_distinct_create_and_update_models_without_legacy_save_model():
    """用户服务契约直接使用 UserCreateReqVO / UserUpdateReqVO，公共模块仅保留基类 UserBaseReqVO。"""
    defined_classes = [
        name
        for name, member in inspect.getmembers(user_save_req_vo, inspect.isclass)
        if member.__module__ == user_save_req_vo.__name__
    ]
    assert defined_classes == ["UserBaseReqVO"]
    assert issubclass(UserCreateReqVO, UserBaseReqVO)
    assert issubclass(UserUpdateReqVO, UserBaseReqVO)
    assert not hasattr(UserCreateReqVO, "to_save_vo")
    assert get_type_hints(AdminUserService.create_user)["create_req_vo"] is UserCreateReqVO
    assert get_type_hints(AdminUserService.update_user)["update_req_vo"] is UserUpdateReqVO
    assert get_type_hints(AdminUserServiceImpl.create_user)["create_req_vo"] is UserCreateReqVO
    assert get_type_hints(AdminUserServiceImpl.update_user)["update_req_vo"] is UserUpdateReqVO

    with pytest.raises(ValidationError):
        UserCreateReqVO.model_validate({"username": "alice01", "nickname": "无密码"})
    with pytest.raises(ValidationError):
        UserUpdateReqVO.model_validate({"username": "alice01", "nickname": "缺主键"})
    valid_update = UserUpdateReqVO.model_validate(
        {"id": "10", "username": "alice01", "nickname": "更新无需密码"}
    )
    assert valid_update.id == 10 and not hasattr(valid_update, "password")


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_avatar",
    [
        "",
        "   ",
        "not-a-url",
        "/admin-api/infra/file/1/get/avatar.png",
        "javascript:alert(1)",
        "ftp://example.com/avatar.png",
        "https://example.com/" + "a" * (ADMIN_AVATAR_MAX_LENGTH - len("https://example.com/") + 1),
    ],
)
def test_admin_avatar_validation_rejects_invalid_and_overlong_urls_consistently(bad_avatar):
    """新增用户、修改用户与个人资料更新对非法地址和超过 512 字符的头像统一拒绝。"""
    with pytest.raises(ValidationError) as create_err:
        UserCreateReqVO.model_validate(
            {
                "username": "avatar01",
                "nickname": "头像校验",
                "password": "ValidPassword1!",
                "avatar": bad_avatar,
            }
        )
    assert any(item["loc"] == ("avatar",) for item in create_err.value.errors())

    with pytest.raises(ValidationError) as update_err:
        UserUpdateReqVO.model_validate(
            {"id": "10", "username": "avatar01", "nickname": "头像校验", "avatar": bad_avatar}
        )
    assert any(item["loc"] == ("avatar",) for item in update_err.value.errors())

    with pytest.raises(ValidationError) as profile_err:
        UserProfileUpdateReqVO.model_validate({"avatar": bad_avatar})
    assert any(item["loc"] == ("avatar",) for item in profile_err.value.errors())


@pytest.mark.unit
def test_admin_avatar_validation_accepts_none_and_boundary_512_http_urls():
    """三条管理员头像写入入口统一接受 None 和长度不超过 512 的 HTTP/HTTPS 地址。"""
    exact_512 = "https://example.com/" + "a" * (
        ADMIN_AVATAR_MAX_LENGTH - len("https://example.com/")
    )
    assert len(exact_512) == ADMIN_AVATAR_MAX_LENGTH

    for value in (None, "https://example.com/avatar.png", exact_512):
        created = UserCreateReqVO.model_validate(
            {
                "username": "avatar02",
                "nickname": "头像边界",
                "password": "ValidPassword1!",
                "avatar": value,
            }
        )
        updated = UserUpdateReqVO.model_validate(
            {"id": "10", "username": "avatar02", "nickname": "头像边界", "avatar": value}
        )
        profile = UserProfileUpdateReqVO.model_validate({"avatar": value})
        assert created.avatar == value
        assert updated.avatar == value
        assert profile.avatar == value
        if value is not None:
            assert isinstance(created.avatar, str)
            assert isinstance(updated.avatar, str)
            assert isinstance(profile.avatar, str)


@pytest.mark.unit
async def test_simple_user_selection_endpoints_require_no_full_user_query_and_limit_projection():
    """精简选人分页和批量回显端点不要求 system:user:query，仅投影最小字段并限制单批上限。"""
    simple_page_policy = getattr(UserController.get_simple_user_page, RoutePolicy.ATTRIBUTE)
    simple_ids_policy = getattr(UserController.get_simple_user_list_by_ids, RoutePolicy.ATTRIBUTE)
    assert simple_page_policy.realm == SecurityRealm.ACCOUNT
    assert simple_page_policy.permissions == ()
    assert simple_ids_policy.realm == SecurityRealm.ACCOUNT
    assert simple_ids_policy.permissions == ()

    visible_users = [
        AdminUserDO(
            id=101,
            username="alice",
            nickname="爱丽丝",
            dept_id=201,
            mobile="13800138000",
            email="alice@example.com",
            status=StatusEnum.ENABLE.code,
        )
    ]
    fake_user_service = SimpleNamespace(
        get_simple_user_page=AsyncMock(return_value=PageResult(items=visible_users, total=1)),
        get_user_list=AsyncMock(return_value=visible_users),
    )
    fake_dept_service = SimpleNamespace(
        get_dept_map=AsyncMock(return_value={201: DeptDO(id=201, name="研发部")})
    )

    app = FastAPI()
    app.include_router(user_controller, prefix="/admin-api/system")
    for route in user_controller.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        for dep in dependant.dependencies:
            if isinstance(dep.call, DiDependency):
                if dep.call.component is AdminUserService:
                    app.dependency_overrides[dep.call] = lambda: fake_user_service
                elif dep.call.component is DeptService:
                    app.dependency_overrides[dep.call] = lambda: fake_dept_service

    async with asyncio.timeout(30):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            page_resp = (
                await client.get(
                    "/admin-api/system/user/simple-page",
                    params={"page": 1, "pageSize": 10, "keyword": "alice", "deptId": "201"},
                )
            ).json()
            assert page_resp["code"] == 0, page_resp
            assert page_resp["data"] == {
                "items": [
                    {"id": "101", "nickname": "爱丽丝", "deptId": "201", "deptName": "研发部"}
                ],
                "total": 1,
            }
            called_req = fake_user_service.get_simple_user_page.await_args.args[0]
            assert isinstance(called_req, UserSimplePageReqVO)
            assert called_req.dept_id == 201 and called_req.keyword == "alice"

            ids_resp = (
                await client.get(
                    "/admin-api/system/user/simple-list-by-ids",
                    params=[("ids", "101"), ("ids", "999")],
                )
            ).json()
            assert ids_resp["code"] == 0, ids_resp
            assert ids_resp["data"] == [
                {"id": "101", "nickname": "爱丽丝", "deptId": "201", "deptName": "研发部"}
            ]
            # 响应中不得包含手机号、邮箱、登录账号等完整详情字段
            assert "mobile" not in ids_resp["data"][0]
            assert "email" not in ids_resp["data"][0]
            assert "username" not in ids_resp["data"][0]

    with pytest.raises(IllegalArgumentException):
        await UserController.get_simple_user_list_by_ids(
            SimpleNamespace(ids=list(range(1, 102))),
            user_service=fake_user_service,
            dept_service=fake_dept_service,
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_avatar_length_and_restricted_simple_user_selection(
    admin_client, system_app, system_database
):
    """真库核验：超长与非法头像被入口拒绝；无完整用户查询权的受限员工仅可通过精简端点看到允许范围内的可选员工。"""
    suffix = uuid4().hex[:8]
    overlong_avatar = "https://example.com/" + "a" * 500
    valid_avatar = "https://example.com/" + "a" * (
        ADMIN_AVATAR_MAX_LENGTH - len("https://example.com/")
    )

    async with asyncio.timeout(90):
        bad_create = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"avbad{suffix}",
                    "nickname": "超长头像",
                    "password": "ValidPassword1!",
                    "avatar": overlong_avatar,
                },
            )
        ).json()
        assert bad_create["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code, bad_create

        dept_a = (
            await admin_client.post(
                "/admin-api/system/dept/create",
                json={"name": f"可选部{suffix}", "sort": 1, "status": 1},
            )
        ).json()["data"]
        dept_b = (
            await admin_client.post(
                "/admin-api/system/dept/create",
                json={"name": f"外部门{suffix}", "sort": 2, "status": 1},
            )
        ).json()["data"]

        peer_a = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"peera{suffix}",
                    "nickname": f"同部门同事{suffix}",
                    "password": "ValidPassword1!",
                    "deptId": dept_a,
                    "avatar": valid_avatar,
                },
            )
        ).json()["data"]
        disabled_a = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"disa{suffix}",
                    "nickname": f"同部门停用同事{suffix}",
                    "password": "ValidPassword1!",
                    "deptId": dept_a,
                },
            )
        ).json()["data"]
        disable_resp = (
            await admin_client.put(
                "/admin-api/system/user/update-status",
                json={"id": disabled_a, "status": StatusEnum.DISABLE.code},
            )
        ).json()
        assert disable_resp["code"] == 0, disable_resp
        outsider_b = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"outb{suffix}",
                    "nickname": f"外部门同事{suffix}",
                    "password": "ValidPassword1!",
                    "deptId": dept_b,
                },
            )
        ).json()["data"]

        # 修改用户带超长头像拒绝
        bad_update = (
            await admin_client.put(
                "/admin-api/system/user/update",
                json={
                    "id": peer_a,
                    "username": f"peera{suffix}",
                    "nickname": f"同部门同事{suffix}",
                    "avatar": overlong_avatar,
                },
            )
        ).json()
        assert bad_update["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code, bad_update

        # 为仅拥有通知发送权且数据范围为本部门的员工登录并验证选人边界
        role_id = (
            await admin_client.post(
                "/admin-api/system/permission/role/create",
                json={"name": f"通知员{suffix}", "code": f"notify_{suffix}", "sort": 1},
            )
        ).json()["data"]
        with system_database[2].cursor() as cursor:
            cursor.execute("SELECT id, parent_id, permission FROM system_menu WHERE deleted = 0")
            menu_rows = cursor.fetchall()
        parent_map = {row[0]: row[1] for row in menu_rows}
        selected_menus: set[int] = set()
        for menu_id, _, perm in menu_rows:
            if perm == "system:notification:send":
                current = menu_id
                while current and current != 0:
                    selected_menus.add(current)
                    current = parent_map.get(current, 0)
        menu_ids = [str(mid) for mid in sorted(selected_menus)]
        assert menu_ids, "缺少 system:notification:send 权限种子"
        role_menu_state = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()
        assert role_menu_state["code"] == 0, role_menu_state
        assert (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-menu",
                json={
                    "roleId": role_id,
                    "menuIds": menu_ids,
                    "authorizationRevision": role_menu_state["data"]["authorizationRevision"],
                },
            )
        ).json()["code"] == 0
        role_scope_state = (
            await admin_client.get(
                "/admin-api/system/permission/list-role-menus", params={"roleId": role_id}
            )
        ).json()
        assert role_scope_state["code"] == 0, role_scope_state
        assert (
            await admin_client.post(
                "/admin-api/system/permission/assign-role-data-scope",
                json={
                    "roleId": role_id,
                    "dataScope": 3,
                    "dataScopeDeptIds": [],
                    "authorizationRevision": role_scope_state["data"]["authorizationRevision"],
                },
            )
        ).json()["code"] == 0

        sender_name = f"sender{suffix}"
        sender_id = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": sender_name,
                    "nickname": f"发送员{suffix}",
                    "password": "ValidPassword1!",
                    "deptId": dept_a,
                },
            )
        ).json()["data"]
        user_role_state = (
            await admin_client.get(
                "/admin-api/system/permission/list-user-roles", params={"userId": sender_id}
            )
        ).json()
        assert user_role_state["code"] == 0, user_role_state
        assert (
            await admin_client.post(
                "/admin-api/system/permission/assign-user-role",
                json={
                    "userId": sender_id,
                    "roleIds": [role_id],
                    "authorizationRevision": user_role_state["data"]["authorizationRevision"],
                },
            )
        ).json()["code"] == 0

        async with AsyncClient(
            transport=ASGITransport(app=system_app), base_url="http://testserver"
        ) as sender_client:
            login = (
                await sender_client.post(
                    "/admin-api/system/auth/login",
                    json={"username": sender_name, "password": "ValidPassword1!"},
                )
            ).json()
            assert login["code"] == 0, login
            sender_client.headers["Authorization"] = "Bearer " + login["data"]["accessToken"]

            # 无 system:user:query 时，完整分页与详情端点仍按系统权限不足错误码拒绝
            denied_page = (
                await sender_client.get(
                    "/admin-api/system/user/page", params={"page": 1, "pageSize": 10}
                )
            ).json()
            assert denied_page["code"] == SecurityErrorCodes.DENIED.code, denied_page

            denied_get = (
                await sender_client.get("/admin-api/system/user/get", params={"id": peer_a})
            ).json()
            assert denied_get["code"] == SecurityErrorCodes.DENIED.code, denied_get

            # 个人资料超长头像同样被拒绝
            bad_profile = (
                await sender_client.put(
                    "/admin-api/system/user/profile/update", json={"avatar": overlong_avatar}
                )
            ).json()
            assert bad_profile["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code, (
                bad_profile
            )

            # 精简分页可见同部门启用员工，不可见同部门停用员工与外部门员工
            simple_page = (
                await sender_client.get(
                    "/admin-api/system/user/simple-page",
                    params={"page": 1, "pageSize": 50, "keyword": suffix},
                )
            ).json()
            assert simple_page["code"] == 0, simple_page
            visible_ids = {item["id"] for item in simple_page["data"]["items"]}
            assert peer_a in visible_ids
            assert disabled_a not in visible_ids
            assert outsider_b not in visible_ids

            # 批量回显只返回可见范围内员工，外部门编号不回显
            simple_by_ids = (
                await sender_client.get(
                    "/admin-api/system/user/simple-list-by-ids",
                    params=[("ids", peer_a), ("ids", outsider_b)],
                )
            ).json()
            assert simple_by_ids["code"] == 0, simple_by_ids
            assert [item["id"] for item in simple_by_ids["data"]] == [peer_a]
