from __future__ import annotations

import asyncio
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from openpyxl import load_workbook

from fixtures.config_factory import ConfigFactory
from framework.common.exception import GlobalErrorCodeConstants
from framework.common.page import PageSettings
from framework.starter_di.public import DiDependency
from framework.starter_excel.config.excel_settings import ExcelSettings
from framework.starter_excel.public import ExcelWriter
from module_system.controller.admin.user.user_controller import UserController, user_controller
from module_system.controller.admin.user.vo.user.user_create_req_vo import UserCreateReqVO
from module_system.controller.admin.user.vo.user.user_export_req_vo import UserExportReqVO
from module_system.controller.admin.user.vo.user.user_page_req_vo import UserPageReqVO
from module_system.controller.admin.user.vo.user.user_update_req_vo import UserUpdateReqVO
from module_system.dal.mapper.user.admin_user_mapper import AdminUserMapper
from module_system.service.dept.dept_service import DeptService
from module_system.service.permission.permission_service_impl import PermissionServiceImpl
from module_system.service.user.admin_user_service import AdminUserService
from module_system.service.user.admin_user_service_impl import AdminUserServiceImpl


@pytest.mark.unit
async def test_empty_role_filter_returns_empty_page_and_empty_excel_export():
    """筛选无成员角色时，分页与导出均返回空集合，不扩大为全部用户。"""
    perm_service = PermissionServiceImpl()
    perm_service.user_role_mapper = SimpleNamespace(select_list_by_role_ids=AsyncMock())
    assert await perm_service.get_user_role_id_list_by_role_id(set()) == set()
    perm_service.user_role_mapper.select_list_by_role_ids.assert_not_awaited()

    mapper = AdminUserMapper()
    mapper.paginate_query = AsyncMock()
    empty_from_mapper = await mapper.select_page(
        UserPageReqVO(page=1, page_size=10, role_id="9001"),
        dept_ids=set(),
        user_ids=set(),
    )
    assert empty_from_mapper.items == []
    assert empty_from_mapper.total == 0
    mapper.paginate_query.assert_not_awaited()

    user_service = AdminUserServiceImpl()
    user_service.permission_service = SimpleNamespace(
        get_user_role_id_list_by_role_id=AsyncMock(return_value=set())
    )
    user_service.user_mapper = SimpleNamespace(select_page=AsyncMock())
    empty_page = await user_service.get_user_page(
        UserPageReqVO(page=1, page_size=10, role_id="9001")
    )
    assert empty_page.items == []
    assert empty_page.total == 0
    user_service.user_mapper.select_page.assert_not_awaited()

    dept_service = SimpleNamespace(get_dept_map=AsyncMock(return_value={}))
    page_resp = await UserController.get_user_page(
        UserPageReqVO(page=1, page_size=10, role_id="9001"),
        user_service=user_service,
        dept_service=dept_service,
    )
    assert page_resp.data.items == []
    assert page_resp.data.total == 0

    writer = ExcelWriter(
        ExcelSettings.model_validate(ConfigFactory.values()["config"]["models"]["excel"]),
        ConfigFactory.build(PageSettings, "page"),
    )
    captured: dict[str, object] = {}

    def capture_excel_stream(file_data, *, file_name: str):
        captured["file_data"] = file_data
        captured["file_name"] = file_name
        return SimpleNamespace(file_data=file_data, file_name=file_name)

    await UserController.export_user_list(
        UserExportReqVO(page=1, page_size=10, role_id="9001"),
        user_service=user_service,
        dept_service=dept_service,
        excel_writer=writer,
        files=SimpleNamespace(excel_stream=capture_excel_stream),
        posts=SimpleNamespace(names=AsyncMock(return_value={})),
    )
    file_data = captured["file_data"]
    raw_bytes = file_data if isinstance(file_data, bytes) else file_data.read()
    workbook = load_workbook(BytesIO(raw_bytes))
    sheet = workbook.active
    assert sheet.max_row == 1, "空角色筛选导出只能包含表头，不能包含任何用户数据行"


@pytest.mark.unit
async def test_user_create_and_update_endpoints_enforce_distinct_id_and_password_contracts():
    """新增端点禁止传入主键且必须提供密码；修改端点必须提供主键且禁止传入密码。"""
    created_requests = []
    updated_requests = []

    async def fake_create(req_vo):
        created_requests.append(req_vo)
        return 1001

    async def fake_update(req_vo):
        updated_requests.append(req_vo)

    fake_service = SimpleNamespace(
        create_user=AsyncMock(side_effect=fake_create),
        update_user=AsyncMock(side_effect=fake_update),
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
                    app.dependency_overrides[dep.call] = lambda: fake_service
                elif dep.call.component is DeptService:
                    app.dependency_overrides[dep.call] = lambda: SimpleNamespace()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. 新增带 id（无密码）：不得借主键绕过密码必填
        resp_create_id_no_pwd = await client.post(
            "/admin-api/system/user/create",
            json={"id": "999", "username": "alice01", "nickname": "甲"},
        )
        assert resp_create_id_no_pwd.status_code == 422

        # 2. 新增带 id（即使有密码）：明确禁止外部传入主键
        resp_create_with_id = await client.post(
            "/admin-api/system/user/create",
            json={
                "id": "999",
                "username": "alice02",
                "nickname": "乙",
                "password": "ValidPassword1!",
            },
        )
        assert resp_create_with_id.status_code == 422

        # 3. 新增缺密码或空密码：拒绝
        for bad_create in (
            {"username": "alice03", "nickname": "丙"},
            {"username": "alice03", "nickname": "丙", "password": ""},
            {"username": "alice03", "nickname": "丙", "password": None},
        ):
            resp = await client.post("/admin-api/system/user/create", json=bad_create)
            assert resp.status_code == 422

        # 4. 修改缺 id 或 id 为 null：拒绝
        for bad_update in (
            {"username": "alice04", "nickname": "丁"},
            {"id": None, "username": "alice04", "nickname": "丁"},
        ):
            resp = await client.put("/admin-api/system/user/update", json=bad_update)
            assert resp.status_code == 422

        # 5. 修改携带 password（含 null）：在请求入口直接拒绝
        for bad_update_pwd in (
            {"id": "10", "username": "alice05", "nickname": "戊", "password": "NewPassword1!"},
            {"id": "10", "username": "alice05", "nickname": "戊", "password": None},
        ):
            resp = await client.put("/admin-api/system/user/update", json=bad_update_pwd)
            assert resp.status_code == 422

        assert created_requests == []
        assert updated_requests == []

        # 6. 合法新增（无 id、有密码）直接传递 UserCreateReqVO 放行
        resp_create_ok = await client.post(
            "/admin-api/system/user/create",
            json={"username": "alice06", "nickname": "己", "password": "ValidPassword1!"},
        )
        assert resp_create_ok.status_code == 200
        assert resp_create_ok.json()["code"] == 0
        assert len(created_requests) == 1
        assert isinstance(created_requests[0], UserCreateReqVO)
        assert not hasattr(UserCreateReqVO, "to_save_vo")
        write_values = created_requests[0].to_write_dict(
            fields={
                "username",
                "nickname",
                "remark",
                "dept_id",
                "post_ids",
                "email",
                "mobile",
                "sex",
                "avatar",
                "password",
            },
            exclude_unset=False,
        )
        assert "id" not in write_values
        assert write_values["password"] == "ValidPassword1!"

        # 7. 合法修改（有 id、无密码）放行并保留差量字段集合
        resp_update_ok = await client.put(
            "/admin-api/system/user/update",
            json={"id": "10", "username": "alice06", "nickname": "更新昵称"},
        )
        assert resp_update_ok.status_code == 200
        assert resp_update_ok.json()["code"] == 0
        assert len(updated_requests) == 1
        assert isinstance(updated_requests[0], UserUpdateReqVO)
        assert updated_requests[0].id == 10
        assert updated_requests[0].model_fields_set == {"id", "username", "nickname"}
        assert (
            UserCreateReqVO.model_validate(
                UserCreateReqVO.model_json_schema()["examples"][0]
            ).username
            == "dushan"
        )
        assert (
            UserUpdateReqVO.model_validate(UserUpdateReqVO.model_json_schema()["examples"][0]).id
            == 1024
        )


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_empty_role_filter_and_user_create_update_contracts(admin_client):
    """真库核验：空角色筛选分页与导出均为空，且新增/修改请求边界生效。"""
    suffix = uuid4().hex[:8]
    async with asyncio.timeout(60):
        role_resp = (
            await admin_client.post(
                "/admin-api/system/permission/role/create",
                json={"name": f"空角色{suffix}", "code": f"empty_{suffix}", "sort": 1},
            )
        ).json()
        assert role_resp["code"] == 0, role_resp
        empty_role_id = role_resp["data"]

        page_resp = (
            await admin_client.get(
                "/admin-api/system/user/page",
                params={"page": 1, "pageSize": 10, "roleId": empty_role_id},
            )
        ).json()
        assert page_resp["code"] == 0, page_resp
        assert page_resp["data"]["items"] == []
        assert page_resp["data"]["total"] == 0

        export_http = await admin_client.get(
            "/admin-api/system/user/export-excel",
            params={"page": 1, "pageSize": 10, "roleId": empty_role_id},
        )
        assert export_http.status_code == 200
        workbook = load_workbook(BytesIO(export_http.content))
        assert workbook.active.max_row == 1

        # 新增带 id 与缺密码在完整应用下经全局异常处理器返回 VALIDATION_ERROR 且不落库
        bad_create = await admin_client.post(
            "/admin-api/system/user/create",
            json={
                "id": "999",
                "username": f"bad{suffix}",
                "nickname": "非法新增",
                "password": "ValidPassword1!",
            },
        )
        assert bad_create.status_code == 200
        bad_create_body = bad_create.json()
        assert bad_create_body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
        assert "id" in {item["field"] for item in bad_create_body["error"]["fields"]}

        bad_create_no_pwd = await admin_client.post(
            "/admin-api/system/user/create",
            json={"username": f"nopwd{suffix}", "nickname": "无密码"},
        )
        assert bad_create_no_pwd.status_code == 200
        bad_create_no_pwd_body = bad_create_no_pwd.json()
        assert bad_create_no_pwd_body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
        assert "password" in {item["field"] for item in bad_create_no_pwd_body["error"]["fields"]}

        # 合法新增后验证修改缺 id 或带 password 拒绝，以及合法差量修改成功
        ok_create = (
            await admin_client.post(
                "/admin-api/system/user/create",
                json={
                    "username": f"ok{suffix}",
                    "nickname": "合法新增",
                    "password": "ValidPassword1!",
                },
            )
        ).json()
        assert ok_create["code"] == 0, ok_create
        user_id = ok_create["data"]

        bad_update_no_id = await admin_client.put(
            "/admin-api/system/user/update",
            json={"username": f"ok{suffix}", "nickname": "无主键"},
        )
        assert bad_update_no_id.status_code == 200
        bad_update_no_id_body = bad_update_no_id.json()
        assert bad_update_no_id_body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
        assert "id" in {item["field"] for item in bad_update_no_id_body["error"]["fields"]}

        bad_update_pwd = await admin_client.put(
            "/admin-api/system/user/update",
            json={
                "id": user_id,
                "username": f"ok{suffix}",
                "nickname": "带密码",
                "password": "AnotherPassword1!",
            },
        )
        assert bad_update_pwd.status_code == 200
        bad_update_pwd_body = bad_update_pwd.json()
        assert bad_update_pwd_body["code"] == GlobalErrorCodeConstants.VALIDATION_ERROR.code
        assert "password" in {item["field"] for item in bad_update_pwd_body["error"]["fields"]}

        ok_update = (
            await admin_client.put(
                "/admin-api/system/user/update",
                json={"id": user_id, "username": f"ok{suffix}", "nickname": "修改后昵称"},
            )
        ).json()
        assert ok_update["code"] == 0, ok_update
        reloaded = (
            await admin_client.get("/admin-api/system/user/get", params={"id": user_id})
        ).json()["data"]
        assert reloaded["nickname"] == "修改后昵称"
