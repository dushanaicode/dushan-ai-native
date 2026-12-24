from inspect import signature
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from framework.common.exception import IllegalArgumentException
from framework.starter_web.exception.error_log_recorder import ErrorLogRecorder
from framework.starter_web.exception.global_exception_handler import GlobalExceptionHandler
from framework.starter_web.middleware.request_context_middleware import RequestContextMiddleware
from module_infra.controller.admin.codegen.codegen_controller import (
    CodegenController,
    codegen_controller,
)
from module_infra.controller.admin.codegen.vo.codegen_update_req_vo import CodegenUpdateReqVO
from module_infra.dal.dataobject.codegen.codegen_column_do import CodegenColumnDO
from module_infra.dal.dataobject.codegen.codegen_table_do import CodegenTableDO
from module_infra.service.codegen.codegen_service_impl import CodegenServiceImpl
from module_infra.util.codegen.codegen_engine_utils import CodegenEngineUtils

pytestmark = pytest.mark.unit


def _make_table(**overrides) -> CodegenTableDO:
    defaults = {
        "id": 1,
        "table_name": "billing_invoice",
        "module_name": "billing",
        "business_name": "invoice",
        "class_name": "Invoice",
        "template_type": 1,
        "front_type": 0,
    }
    defaults.update(overrides)
    return CodegenTableDO(**defaults)


def _make_id_column(**overrides) -> CodegenColumnDO:
    defaults = {
        "id": 1,
        "table_id": 1,
        "column_name": "id",
        "field_name": "id",
        "primary_key": True,
        "data_type": "bigint",
        "field_type": "int",
        "type_metadata_synced": True,
    }
    defaults.update(overrides)
    return CodegenColumnDO(**defaults)


@pytest.mark.parametrize(
    ("table_kwargs", "column_kwargs", "expected_key"),
    [
        ({"module_name": "class"}, {}, "infra.codegen.identifiers"),
        ({"class_name": "123Invalid"}, {}, "infra.codegen.identifiers"),
        ({}, {"field_name": "from"}, "infra.codegen.identifiers"),
        ({}, {"primary_key": False}, "infra.codegen.primary_key"),
        ({}, {"type_metadata_synced": False}, "infra.codegen.sync_metadata"),
    ],
)
def test_codegen_engine_validation_raises_illegal_argument(
    table_kwargs, column_kwargs, expected_key
):
    """代码生成引擎校验不通过时抛出 IllegalArgumentException 并携带具体原因。"""
    table = _make_table(**table_kwargs)
    column = _make_id_column(**column_kwargs)

    with pytest.raises(IllegalArgumentException) as raised:
        CodegenEngineUtils().generate(table, [column])
    assert raised.value.message_key == expected_key


async def test_codegen_update_mismatched_column_raises_illegal_argument():
    """提交不属于当前代码生成表的列时抛出 IllegalArgumentException 并携带具体原因。"""
    service = CodegenServiceImpl()
    service.codegen_engine = CodegenEngineUtils()
    service.codegen_table_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=_make_table(id=1)),
        update_by_id=AsyncMock(),
    )
    service.codegen_column_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=_make_id_column(id=99, table_id=2)),
        update_by_id=AsyncMock(),
    )
    request = CodegenUpdateReqVO.model_validate(
        {
            "table": {
                "id": "1",
                "dataSourceConfigId": "7",
                "tableName": "billing_invoice",
                "className": "Invoice",
            },
            "columns": [
                {
                    "id": "99",
                    "tableId": "1",
                    "columnName": "id",
                    "dataType": "bigint",
                }
            ],
        }
    )

    with pytest.raises(IllegalArgumentException) as raised:
        await CodegenServiceImpl.update_codegen_table.__wrapped__(service, request)
    assert raised.value.message_key == "infra.codegen.wrong_table"


@pytest.mark.parametrize(
    ("locale", "reason"), [("zh-CN", "Python 标识符"), ("en-US", "valid Python identifiers")]
)
async def test_codegen_preview_validation_error_returns_400_with_reason_and_no_error_log(
    infra_translator, locale, reason
):
    """预览接口校验失败时返回业务码 400 与明确原因，不记录错误日志。"""
    error_writer = AsyncMock()
    app = FastAPI()
    app.state.web_trusted_proxies = ()
    app.state.web_logging_owner = None
    app.add_middleware(RequestContextMiddleware, access_log_enabled=False)
    GlobalExceptionHandler(
        translator=infra_translator,
        error_recorder=ErrorLogRecorder(error_writer),
        debug=False,
    ).register(app)
    app.include_router(codegen_controller)

    service = CodegenServiceImpl()
    service.codegen_engine = CodegenEngineUtils()
    service.codegen_table_mapper = SimpleNamespace(
        select_by_id=AsyncMock(return_value=_make_table(id=1, module_name="class"))
    )
    service.codegen_column_mapper = SimpleNamespace(
        select_list_by_table_id=AsyncMock(return_value=[_make_id_column()])
    )
    dep = (
        signature(CodegenController.preview_codegen)
        .parameters["codegen_service"]
        .default.dependency
    )
    app.dependency_overrides[dep] = lambda: service

    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test"
    ) as client:
        response = await client.get(
            "/codegen/preview", params={"tableId": "1"}, headers={"Accept-Language": locale}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 400, body
    assert reason in body["message"]
    error_writer.assert_not_awaited()
