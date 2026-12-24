import json
import re
import secrets
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import ValidationError

from fixtures.config_factory import ConfigFactory
from framework.common.exception import ConfigurationException
from framework.starter_module.config.module_settings import ModuleSettings
from framework.starter_module.core.module_loader import ModuleLoader
from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import RoutePolicy
from module_product.controller.admin.vo.category_create_req_vo import CategoryCreateReqVO
from module_product.controller.admin.vo.property_create_req_vo import PropertyCreateReqVO
from module_product.controller.admin.vo.spu_create_req_vo import SpuCreateReqVO
from module_product.controller.admin.vo.spu_status_req_vo import SpuStatusReqVO
from module_product.controller.app.vo.public_spu_page_req_vo import PublicSpuPageReqVO
from module_product.definitions.constants.error_code_constants import ErrorCodeConstants
from module_system.service.workload.system_workload_service import SystemWorkloadService
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit


def policies():
    expected = {}
    for area in ("category", "brand", "property", "spu"):
        actions = ["list" if area == "category" else "page", "create", "update", "delete"]
        if area == "spu":
            actions.extend(["get", "update-status"])
        for action in actions:
            method = {
                "list": "GET",
                "page": "GET",
                "get": "GET",
                "create": "POST",
                "update": "PUT",
                "delete": "DELETE",
                "update-status": "PUT",
            }[action]
            grants = [f"product:{area}:query"]
            if method != "GET":
                grants.append(f"product:{area}:{action}")
            if area == "spu" and action in {"create", "update"}:
                grants.extend(
                    ["product:category:query", "product:brand:query", "product:property:query"]
                )
            expected[method, f"/admin-api/product/{area}/{action}"] = RoutePolicy(
                realm=SecurityRealm.ACCOUNT,
                domain="admin",
                permissions=tuple(grants),
                permission_mode="all",
            )
    assert len(expected) == 18
    for path in ("category/tree", "spu/page", "spu/get"):
        expected["GET", f"/app-api/product/{path}"] = RoutePolicy.public()
    return expected


def test_product_requires_dependencies():
    settings = ConfigFactory.build(ModuleSettings, "modules")
    assert "module_product" in settings.packages and "product" not in settings.enabled
    assert all(m.definition.name != "product" for m in ModuleLoader.load(settings))
    for invalid in [("framework", "product"), ("framework", "system", "product")]:
        with pytest.raises(ConfigurationException):
            ModuleLoader.load(settings.model_copy(update={"enabled": invalid}))


@pytest.mark.parametrize("enabled", [False, True])
async def test_real_module_routes_and_capabilities(config_dir, tmp_path, enabled):
    values = ConfigFactory.values()
    values["modules"]["enabled"] = ["framework", "system", "infra"]
    if enabled:
        values["modules"]["enabled"].append("product")
    models = values["config"]["models"]
    models["database"].update(
        enabled=True,
        health_check_enabled=False,
        id_strategy="snowflake",
        snowflake_machine_id=918,
        sources=[
            dict(
                name="primary",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
                url=f"sqlite+aiosqlite:///{(tmp_path / 'product.db').as_posix()}",
            )
        ],
    )
    models["security"].update(enabled=True)
    models["data_permission"].update(enabled=True)
    models["system"].update(
        workload_credential=secrets.token_hex(32),
        message_signing_key=secrets.token_hex(32),
        sms_callback_token=secrets.token_hex(32),
        allowed_origins=["http://testserver"],
    )
    values["log"].update(enable_file_overall=False, console_level="WARNING")
    selected = tuple(
        step
        for step in APP_BOOTSTRAP_STEPS
        if step.name
        in {
            "配置绑定",
            "Loguru 日志",
            "模块定义与国际化",
            "地区与 IP 资源",
            "数据库资源",
            "数据权限",
            "本站安全资源",
            "Web 路由",
        }
    )
    app = StarterServer.create_app(
        base_dir=config_dir(values), app_env="dev", environ={}, steps=selected
    )
    async with app.router.lifespan_context(app):
        actual = {
            (method, r.path): getattr(r.endpoint, RoutePolicy.ATTRIBUTE)
            for r in app.routes
            if isinstance(r, APIRoute)
            and r.path.startswith(("/admin-api/product/", "/app-api/product/"))
            for method in r.methods
        }
        assert actual == (policies() if enabled else {})
        ctx = app.state.application_context
        with ctx.execution():
            workloads = ctx.container.get(SystemWorkloadService)
            capability = workloads.get_capability("product.catalog.read")
            if enabled:
                assert capability == {
                    "source": "module_product",
                    "additional_sources": (),
                    "resources": {
                        "product_" + name: frozenset({"select"})
                        for name in (
                            "category",
                            "brand",
                            "property",
                            "property_value",
                            "spu",
                            "sku",
                            "sku_value",
                            "spu_image",
                        )
                    },
                }
            else:
                assert capability is None


def test_seed_ids_and_bilingual_contract():
    backend = Path(__file__).resolve().parents[3] / "dushan-backend"
    root = backend / "sql/mysql"
    seed = (root / "product/03_system_menu_data_product.sql").read_text("utf8")
    ids = [int(n) for n in re.findall(r"^\((\d+),", seed, re.M)]
    base = 10000000600001
    assert ids == [
        base,
        *(base + 100 * i + j for i in range(1, 5) for j in range(6 if i == 4 else 5)),
    ]
    for other in root.glob("*/*menu*.sql"):
        if other.parent.name != "product":
            assert not set(ids).intersection(
                map(int, re.findall(r"^\((\d+),", other.read_text("utf8"), re.M))
            )
    permissions = re.findall(r"'(product:[^']+)'", seed)
    assert len(permissions) == len(set(permissions)) == 17
    assert set(permissions) == {p for policy in policies().values() for p in policy.permissions}
    errors = {
        name.lower(): getattr(ErrorCodeConstants, name)
        for name in dir(ErrorCodeConstants)
        if name.isupper()
    }
    assert sorted(e.code for e in errors.values()) == list(range(1007001000, 1007001016))
    assert all(e.message_key == "product.error." + key for key, e in errors.items())
    for lang in ["zh-CN", "en-US"]:
        data = json.loads(
            (backend / f"module_product/definitions/i18n/{lang}.json").read_text("utf8")
        )
        assert set(data["product"]["error"]) == set(errors)
        assert set(data["validation"]["product"]) == {"duplicate_image"}
        assert set(data["menu"]["group"]) == {"/product"}
        assert set(data["menu"]["page"]) == {
            "ProductCategory",
            "ProductBrand",
            "ProductProperty",
            "ProductSpu",
        }
        assert set(data["menu"]["action"]) == set(permissions)


SKU: dict[str, object] = dict(
    id=None,
    specs=[],
    priceFen=1,
    marketPriceFen=None,
    costPriceFen=None,
    stock=0,
    barcode="000",
    imageUrl=None,
)
BODY: dict[str, object] = dict(
    name="  A B  ",
    fulfillmentType="MANUAL",
    categoryId="9007199254740993",
    brandId=None,
    description=None,
    sort=0,
    imageUrls=[],
    skus=[SKU],
)


@pytest.mark.parametrize(
    "patch",
    [
        {"fulfillmentType": None},
        {"fulfillmentType": "manual"},
        {"fulfillmentType": "PICKUP"},
        {"categoryId": 1},
        {"categoryId": "01"},
        {"categoryId": " 1"},
        {"categoryId": "0"},
        {"brandId": "9223372036854775808"},
        {"sort": True},
        {"sort": -1},
        {"sort": 2147483648},
        {"status": 1},
        {"version": 1},
        {"name": "   "},
        {"description": ""},
        {"imageUrls": [""]},
        {"imageUrls": ["a", "a"]},
        {"imageUrls": ["a"] * 10},
        {"imageUrls": ["x" * 256]},
        {"imageUrls": None},
        {"name": "a" * 129},
        {"description": "a" * 5001},
        {"skus": [SKU] * 101},
    ],
)
def test_bad_product_input(patch):
    with pytest.raises(ValidationError):
        SpuCreateReqVO.model_validate(BODY | patch)


@pytest.mark.parametrize(
    "patch",
    [
        {"priceFen": True},
        {"priceFen": 0},
        {"reservedStock": 0},
        {"availableStock": 0},
        {"priceFen": "1"},
        {"priceFen": 0.5},
        {"priceFen": -1},
        {"priceFen": 10_000_000_000},
        {"marketPriceFen": -1},
        {"costPriceFen": False},
        {"stock": True},
        {"stock": "0"},
        {"stock": -1},
        {"stock": 2147483648},
        {"id": 1},
        {"specs": [{"propertyId": "1", "valueId": "2"}] * 4},
        {"specs": [{"propertyId": "1", "valueId": 2}]},
        {"barcode": ""},
        {"barcode": "a"},
        {"barcode": " 001"},
        {"barcode": "X" * 65},
        {"specKey": "0"},
        {"imageUrl": ""},
    ],
)
def test_bad_sku_input(patch):
    with pytest.raises(ValidationError):
        SpuCreateReqVO.model_validate(BODY | dict(skus=[SKU | patch]))


def test_missing_and_explicit_null_are_distinct():
    model = SpuCreateReqVO.model_validate(BODY)
    assert model.name == "A B" and model.category_id == 9007199254740993
    assert model.skus[0].barcode == "000" and model.image_urls == []
    for key in BODY:
        with pytest.raises(ValidationError):
            SpuCreateReqVO.model_validate({k: v for k, v in BODY.items() if k != key})
    for key in SKU:
        with pytest.raises(ValidationError):
            SpuCreateReqVO.model_validate(
                BODY | dict(skus=[{k: v for k, v in SKU.items() if k != key}])
            )
    with pytest.raises(ValidationError):
        PublicSpuPageReqVO.model_validate({"status": "1"})
    for n in (0, 101):
        with pytest.raises(ValidationError):
            PropertyCreateReqVO.model_validate(dict(name="X", values=[dict(name="x", id=None)] * n))
    with pytest.raises(ValidationError):
        PropertyCreateReqVO.model_validate(dict(name="X"))
    for patch in (
        {"version": 0},
        {"version": 2**31},
        {"version": True},
        {"status": False},
        {"status": "1"},
        {"id": 1},
    ):
        with pytest.raises(ValidationError):
            SpuStatusReqVO.model_validate(dict(id="1", version=1, status=1) | patch)
    for parent_id in (0, "00", "-1", True):
        with pytest.raises(ValidationError):
            CategoryCreateReqVO.model_validate(
                dict(name="x", imageUrl=None, parentId=parent_id, sort=0, status=1)
            )


def test_numeric_spec_sort_and_sparse_combinations():
    from module_product.service.product_spu_service_impl import ProductSpuServiceImpl

    rows = [
        SKU
        | {
            "barcode": None,
            "specs": [{"propertyId": "100", "valueId": "1"}, {"propertyId": "9", "valueId": "3"}],
        },
        SKU
        | {
            "barcode": None,
            "specs": [{"propertyId": "9", "valueId": "2"}, {"propertyId": "100", "valueId": "4"}],
        },
    ]
    request = SpuCreateReqVO.model_validate(BODY | {"skus": rows})
    assert set(ProductSpuServiceImpl._combinations(request.skus)) == {"9:3,100:1", "9:2,100:4"}
