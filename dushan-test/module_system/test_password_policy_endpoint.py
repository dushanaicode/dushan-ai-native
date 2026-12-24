import inspect

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from fixtures.config_factory import ConfigFactory
from framework.starter_security.public import PasswordEncoder
from framework.starter_web.public import AccessLogPolicy, RoutePolicy
from framework.starter_web.routing.router_registration import RouterRegistration
from module_system.config.password_policy_settings import PasswordPolicySettings
from module_system.controller.admin.auth.auth_controller import AuthController, auth_controller
from server.starter_server import StarterServer

pytestmark = pytest.mark.unit
PATH = "/admin-api/system/auth/password-policy"


@pytest.fixture
def policy_client(config_dir):
    settings = {
        "password_policy": PasswordPolicySettings.model_validate(
            ConfigFactory.values()["config"]["models"]["password_policy"]
        )
    }

    async def require_identity():
        pytest.fail("公开密码策略接口不应要求身份认证")

    router = APIRouter(
        routes=[
            route
            for route in auth_controller.routes
            if route.endpoint is AuthController.password_policy
        ]
    )
    app = StarterServer.create_app(
        base_dir=config_dir({"modules": {"enabled": ["framework"]}}),
        environ={},
        access_provider=require_identity,
        routers=[RouterRegistration(router, prefix="/admin-api/system")],
    )
    dependency = (
        inspect.signature(AuthController.password_policy).parameters["settings"].default.dependency
    )
    app.dependency_overrides[dependency] = lambda: settings["password_policy"]
    with TestClient(app) as client:
        yield client, settings


def test_password_policy_is_public_without_access_log_or_rate_limit(policy_client):
    client, _ = policy_client
    endpoint = AuthController.password_policy
    assert getattr(endpoint, RoutePolicy.ATTRIBUTE) == RoutePolicy.public()
    assert getattr(endpoint, AccessLogPolicy.ATTRIBUTE) == AccessLogPolicy(enabled=False)
    assert inspect.unwrap(endpoint) is endpoint
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json()["code"] == 0
    assert response.json()["data"] == {"minLength": 8, "maxBytes": 72}


def test_password_policy_follows_current_settings(policy_client):
    client, settings = policy_client
    for minimum in (12, 72):
        settings["password_policy"] = PasswordPolicySettings.model_validate(
            settings["password_policy"].model_dump() | {"min_length": minimum}
        )
        response = client.get(PATH)
        assert response.status_code == 200
        assert response.json()["code"] == 0
        assert response.json()["data"] == {
            "minLength": settings["password_policy"].min_length,
            "maxBytes": PasswordEncoder.MAX_BYTES,
        }


def test_password_policy_openapi_is_public_and_uses_required_camel_case_fields(policy_client):
    client, _ = policy_client
    document = client.get("/openapi.json").json()
    operation = document["paths"][PATH]["get"]
    assert "security" not in operation
    schema = document["components"]["schemas"]["AuthPasswordPolicyRespVO"]
    assert set(schema["required"]) == set(schema["properties"]) == {"minLength", "maxBytes"}
    assert all(field["type"] == "integer" for field in schema["properties"].values())
    assert schema["examples"] == [{"minLength": 8, "maxBytes": 72}]
