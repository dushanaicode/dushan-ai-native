from __future__ import annotations

import asyncio
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy.exc import NoResultFound

from framework.common.enums import StatusEnum
from framework.common.exception import ServiceException
from module_system.controller.admin.dict.dict_data_controller import dict_data_controller
from module_system.controller.admin.dict.dict_type_controller import dict_type_controller
from module_system.controller.admin.dict.vo.type.dict_type_save_req_vo import DictTypeSaveReqVO
from module_system.dal.dataobject.dict.dict_type_do import DictTypeDO
from module_system.dal.mapper.dict.dict_data_mapper import DictDataMapper
from module_system.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.dict.dict_type_service_impl import DictTypeServiceImpl


@pytest.mark.unit
async def test_update_dict_type_rejects_type_code_change_when_dict_data_exists():
    """已有字典数据引用时，修改字典类型编码必须被拒绝且不写库。"""
    existing = DictTypeDO(
        id=10, name="订单状态", type="order_status", status=StatusEnum.ENABLE.code
    )
    service = DictTypeServiceImpl()
    service.dict_type_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=existing),
        select_by_name=AsyncMock(return_value=None),
        select_by_type=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    service.dict_data_mapper = SimpleNamespace(select_count_by_dict_type=AsyncMock(return_value=2))

    request = DictTypeSaveReqVO(
        id="10",
        name="订单状态",
        type="order_status_v2",
        status=StatusEnum.ENABLE.code,
    )

    with pytest.raises(ServiceException) as error:
        await unwrap(DictTypeServiceImpl.update_dict_type)(service, request)

    assert error.value.error_code == ErrorCodeConstants.DICT_TYPE_HAS_CHILDREN
    service.dict_data_mapper.select_count_by_dict_type.assert_awaited_once_with("order_status")
    service.dict_type_mapper.update_by_id.assert_not_awaited()


@pytest.mark.unit
async def test_update_dict_type_allows_metadata_update_when_type_code_unchanged():
    """字典类型编码未变时，即使已有字典数据仍允许修改名称、状态和备注。"""
    existing = DictTypeDO(id=10, name="旧名称", type="order_status", status=StatusEnum.ENABLE.code)
    service = DictTypeServiceImpl()
    service.dict_type_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=existing),
        select_by_name=AsyncMock(return_value=None),
        select_by_type=AsyncMock(return_value=existing),
        update_by_id=AsyncMock(),
    )
    service.dict_data_mapper = SimpleNamespace(select_count_by_dict_type=AsyncMock(return_value=5))

    request = DictTypeSaveReqVO(
        id="10",
        name="新名称",
        type="order_status",
        status=StatusEnum.DISABLE.code,
        remark="补充说明",
    )

    await unwrap(DictTypeServiceImpl.update_dict_type)(service, request)

    service.dict_data_mapper.select_count_by_dict_type.assert_not_awaited()
    service.dict_type_mapper.update_by_id.assert_awaited_once()
    written = service.dict_type_mapper.update_by_id.await_args.args[0]
    assert written.type == "order_status"
    assert written.name == "新名称"


@pytest.mark.unit
async def test_update_dict_type_allows_type_code_change_when_unreferenced():
    """没有任何字典数据引用时，允许修改字典类型编码。"""
    existing = DictTypeDO(id=10, name="空字典", type="empty_old", status=StatusEnum.ENABLE.code)
    service = DictTypeServiceImpl()
    service.dict_type_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=existing),
        select_by_name=AsyncMock(return_value=None),
        select_by_type=AsyncMock(return_value=None),
        update_by_id=AsyncMock(),
    )
    service.dict_data_mapper = SimpleNamespace(select_count_by_dict_type=AsyncMock(return_value=0))

    request = DictTypeSaveReqVO(
        id="10",
        name="空字典",
        type="empty_new",
        status=StatusEnum.ENABLE.code,
    )

    await unwrap(DictTypeServiceImpl.update_dict_type)(service, request)

    service.dict_data_mapper.select_count_by_dict_type.assert_awaited_once_with("empty_old")
    service.dict_type_mapper.update_by_id.assert_awaited_once()
    written = service.dict_type_mapper.update_by_id.await_args.args[0]
    assert written.type == "empty_new"


@pytest.mark.unit
async def test_dict_data_count_uses_scalar_one_and_preserves_zero():
    """无分组 COUNT 查询必须直接读取唯一标量，保留 0 且在缺行时显式报错。"""
    mapper = DictDataMapper()

    mapper.read = AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: 0))
    assert await mapper.select_count_by_dict_type("empty_type") == 0

    mapper.read = AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: 3))
    assert await mapper.select_count_by_dict_type("used_type") == 3

    def _raise_missing():
        raise NoResultFound()

    mapper.read = AsyncMock(return_value=SimpleNamespace(scalar_one=_raise_missing))
    with pytest.raises(NoResultFound):
        await mapper.select_count_by_dict_type("broken_query")


@pytest.mark.unit
def test_dict_type_and_data_routes_use_slash_prefix():
    """核对字典类型与字典数据控制器路由前缀为 /dict/type 与 /dict/data。"""
    type_paths = {route.path for route in dict_type_controller.routes}
    data_paths = {route.path for route in dict_data_controller.routes}
    assert {"/dict/type/create", "/dict/type/update", "/dict/type/get"} <= type_paths
    assert "/dict/data/create" in data_paths


@pytest.mark.asyncio(loop_scope="module")
async def test_mysql_dict_type_rejects_type_rename_when_referenced_and_allows_when_unused(
    admin_client,
):
    """真库核验：被字典数据引用的字典类型禁止改码，允许改名；未被引用的允许改码。"""
    suffix = uuid4().hex[:8]
    used_code = f"used_{suffix}"
    unused_code = f"unused_{suffix}"
    async with asyncio.timeout(60):
        used_resp = (
            await admin_client.post(
                "/admin-api/system/dict/type/create",
                json={"name": f"已占用字典{suffix}", "type": used_code, "status": 1},
            )
        ).json()
        assert used_resp["code"] == 0, used_resp
        used_id = used_resp["data"]

        data_resp = (
            await admin_client.post(
                "/admin-api/system/dict/data/create",
                json={
                    "sort": 1,
                    "label": "选项甲",
                    "value": "a",
                    "dictType": used_code,
                    "status": 1,
                },
            )
        ).json()
        assert data_resp["code"] == 0, data_resp

        blocked = (
            await admin_client.put(
                "/admin-api/system/dict/type/update",
                json={
                    "id": used_id,
                    "name": f"已占用字典{suffix}",
                    "type": f"renamed_{suffix}",
                    "status": 1,
                },
            )
        ).json()
        assert blocked["code"] == ErrorCodeConstants.DICT_TYPE_HAS_CHILDREN.code, blocked

        reloaded = (
            await admin_client.get("/admin-api/system/dict/type/get", params={"id": used_id})
        ).json()
        assert reloaded["code"] == 0, reloaded
        assert reloaded["data"]["type"] == used_code

        same_code_rename = (
            await admin_client.put(
                "/admin-api/system/dict/type/update",
                json={
                    "id": used_id,
                    "name": f"已占用字典改名{suffix}",
                    "type": used_code,
                    "status": 1,
                },
            )
        ).json()
        assert same_code_rename["code"] == 0, same_code_rename

        unused_resp = (
            await admin_client.post(
                "/admin-api/system/dict/type/create",
                json={"name": f"未占用字典{suffix}", "type": unused_code, "status": 1},
            )
        ).json()
        assert unused_resp["code"] == 0, unused_resp
        unused_id = unused_resp["data"]

        renamed_code = f"unused_v2_{suffix}"
        allowed = (
            await admin_client.put(
                "/admin-api/system/dict/type/update",
                json={
                    "id": unused_id,
                    "name": f"未占用字典{suffix}",
                    "type": renamed_code,
                    "status": 1,
                },
            )
        ).json()
        assert allowed["code"] == 0, allowed
        reloaded_unused = (
            await admin_client.get("/admin-api/system/dict/type/get", params={"id": unused_id})
        ).json()
        assert reloaded_unused["data"]["type"] == renamed_code
