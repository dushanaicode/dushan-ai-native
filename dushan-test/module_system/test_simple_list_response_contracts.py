import inspect
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient

from fixtures.config_factory import ConfigFactory
from framework.common.page import PageResult
from framework.common.schemas.request import IdReqVO
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.starter.i18n_starter import I18nStarter
from framework.starter_web.public import RequestContext
from module_system.controller.admin.dict.dict_data_controller import (
    DictDataController,
    dict_data_controller,
)
from module_system.controller.admin.dict.dict_type_controller import (
    DictTypeController,
    dict_type_controller,
)
from module_system.controller.admin.dict.vo.data.dict_data_page_req_vo import (
    DictDataPageReqVO,
)
from module_system.dal.dataobject.dict.dict_data_do import DictDataDO

pytestmark = pytest.mark.unit


@pytest.fixture
def translator():
    return I18nStarter.initialize(
        ConfigFactory.build(
            I18nOptions,
            "i18n",
            resource_roots=[
                {"scope": module, "path": f"module_{module}/definitions/i18n", "required": True}
                for module in ("system", "infra", "member")
            ],
        ),
        base_dir=Path(__file__).resolve().parents[2] / "dushan-backend",
    )


@pytest.mark.parametrize(
    ("router", "endpoint", "service_parameter", "method", "record", "response_type", "expected"),
    [
        (
            dict_data_controller,
            DictDataController.get_simple_dict_data_list,
            "dict_data_service",
            "get_dict_data_list",
            SimpleNamespace(
                id=9_007_199_254_740_993,
                dict_type="test_status",
                creator="123",
                value="1",
                label="启用",
                color_type="success",
                tag_style={"fontWeight": "bold"},
                permission="system:user:query",
            ),
            "DictDataSimpleRespVO",
            {
                "dictType": "test_status",
                "value": "1",
                "label": "启用",
                "colorType": "success",
                "tagStyle": {"fontWeight": "bold"},
                "permission": "system:user:query",
            },
        ),
        (
            dict_type_controller,
            DictTypeController.get_simple_dict_type_list,
            "dict_type_service",
            "get_dict_type_list",
            SimpleNamespace(
                id=9_007_199_254_740_993, name="状态", type="test_status", creator="123"
            ),
            "DictTypeSimpleRespVO",
            {"id": "9007199254740993", "name": "状态", "type": "test_status"},
        ),
    ],
)
async def test_simple_list_response_schema_and_serialization(
    router, endpoint, service_parameter, method, record, response_type, expected, translator
):
    app = FastAPI()
    app.include_router(router)
    path = router.prefix + "/simple-list"
    service = SimpleNamespace(**{method: AsyncMock(return_value=[record])})
    dependency = inspect.signature(endpoint).parameters[service_parameter].default.dependency
    app.dependency_overrides[dependency] = lambda: service
    dependency = inspect.signature(endpoint).parameters["translator"].default.dependency
    app.dependency_overrides[dependency] = lambda: translator

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(path)
        if router is dict_type_controller:
            assert (await client.get("/dict/type/list-all-simple")).status_code == 404

    assert response.status_code == 200, response.text
    assert response.json()["data"] == [expected]
    schema = app.openapi()
    result_ref = schema["paths"][path]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    result_schema = schema["components"]["schemas"][result_ref.rsplit("/", 1)[1]]
    data_schema = result_schema["properties"]["data"]["anyOf"][0]
    assert data_schema["items"] == {"$ref": f"#/components/schemas/{response_type}"}


async def test_dictionary_display_language_is_request_scoped_and_preserves_edits(translator):
    records = [
        DictDataDO(
            id=index,
            sort=index,
            status=1,
            create_time=datetime(2026, 10, 4),
            creator=creator,
            dict_type=kind,
            value=value,
            label=label,
        )
        for index, (creator, kind, value, label) in enumerate(
            [
                ("admin", "system_user_sex", "0", "未知"),
                ("admin", "infra_boolean_string", "false", "否"),
                ("system", "member_experience_biz_type", "4", "签到奖励"),
                ("admin", "system_user_sex", "1", "已改名"),
                ("123", "system_user_sex", "2", "女"),
                ("123", "custom", "0", "自定义"),
            ],
            start=1,
        )
    ]
    labels = [record.label for record in records]
    service = SimpleNamespace(
        get_dict_data_list=AsyncMock(return_value=records),
        get_dict_data_page=AsyncMock(return_value=PageResult(items=records, total=20)),
        get_dict_data=AsyncMock(return_value=records[0]),
    )
    for language, expected in [
        (b"en-US,zh-CN;q=0.5", ["Unknown", "No", "Check-in reward", *labels[3:]]),
        (b"zh-CN", labels),
    ]:
        request = Request({"type": "http", "headers": [(b"accept-language", language)]})
        with RequestContext.bind(request, "dict", None):
            simple = await DictDataController.get_simple_dict_data_list(service, translator)
            page = await DictDataController.get_dict_data_page(
                DictDataPageReqVO(), service, translator
            )
            detail = await DictDataController.get_dict_data(IdReqVO(id="1"), service)
            assert [item.label for item in simple.data] == expected
            assert [item.label for item in page.data.items] == expected
            assert page.data.total == 20
            assert detail.data.label == labels[0]
    assert [record.label for record in records] == labels
