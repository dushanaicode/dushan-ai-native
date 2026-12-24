import pytest
from pydantic import ValidationError

from framework.starter_security.public import SecurityRealm
from framework.starter_web.public import RoutePolicy
from module_ai.controller.admin.model.model_controller import model_router
from module_ai.controller.admin.model.vo.model_create_req_vo import ModelCreateReqVO
from module_ai.controller.admin.model.vo.model_page_req_vo import ModelPageReqVO
from module_ai.controller.admin.model.vo.model_update_req_vo import ModelUpdateReqVO
from module_ai.controller.admin.provider.provider_controller import provider_router
from module_ai.controller.admin.provider.vo.version_status_req_vo import VersionStatusReqVO


def test_admin_routes_require_every_permission():
    actual = {
        (method, route.path): getattr(route.endpoint, RoutePolicy.ATTRIBUTE)
        for router in (provider_router, model_router)
        for route in router.routes
        for method in route.methods
    }
    assert len(actual) == 10
    for (method, path), policy in actual.items():
        _, area, operation = path.split("/")
        permissions = [f"ai:{area}:query"]
        if method == "POST":
            permissions.append(f"ai:{area}:create")
        if method == "PUT":
            permissions.append(f"ai:{area}:update")
        if operation == "rotate-key":
            permissions.append("ai:provider:rotate")
        assert policy == RoutePolicy(
            realm=SecurityRealm.ACCOUNT,
            domain="admin",
            roles=("super_admin",),
            permission_mode="all",
            permissions=tuple(permissions),
        )


@pytest.mark.parametrize(
    "invalid",
    [
        {"providerId": 1},
        {"providerId": "0"},
        {"remoteName": ""},
        {"name": ""},
        {"status": 1},
        {"contextTokens": "4096"},
        {"contextTokens": 4095},
        {"outputTokens": 4096},
        {"outputTokens": False},
    ],
)
def test_model_creation_contract(invalid):
    fields = dict(
        providerId="1", remoteName="A", name="Example", contextTokens=4096, outputTokens=1024
    )
    with pytest.raises(ValidationError):
        ModelCreateReqVO.model_validate(fields | invalid)


def test_version_and_identity_required_for_mutations():
    valid = dict(id="123", version=1, status=0)
    assert VersionStatusReqVO.model_validate(valid).status == 0
    for invalid in (
        {"version": False},
        {"version": "1"},
        {"version": 0},
        {"status": True},
        {"id": "01"},
    ):
        with pytest.raises(ValidationError):
            VersionStatusReqVO.model_validate(valid | invalid)
    with pytest.raises(ValidationError):
        ModelUpdateReqVO(id="1", name="chat", contextTokens=4096, outputTokens=256)
    with pytest.raises(ValidationError):
        ModelUpdateReqVO(
            id="1", version=1, remoteName="new", name="chat", contextTokens=4096, outputTokens=256
        )
    with pytest.raises(ValidationError):
        ModelPageReqVO(page=1, pageSize=5)
