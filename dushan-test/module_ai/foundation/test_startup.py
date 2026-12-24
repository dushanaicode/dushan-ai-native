import json
import secrets

import pytest
from httpx import ASGITransport, AsyncClient

from fixtures.public_web_app import create_public_app
from server.bootstrap.bootstrap_error import BootstrapError
from server.bootstrap.bootstrap_step_spec import APP_BOOTSTRAP_STEPS
from server.bootstrap.steps.ai_step import AiStep


@pytest.mark.parametrize("include_step", [True, False])
async def test_disabled_requires_no_key_or_business_adapter(config_dir, include_step):
    steps = tuple(
        step for step in APP_BOOTSTRAP_STEPS if include_step or step.handler is not AiStep.run
    )
    app = create_public_app(base_dir=config_dir(), environ={}, steps=steps)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            response = await client.get("/health")
            data = response.json()["data"]
            assert data["status"] == "ready"
            assert "ai" not in data["components"]


@pytest.mark.parametrize("invalid", [False, True])
async def test_enabled_requires_valid_environment_keys(config_dir, invalid):
    invalid_value = secrets.token_hex(9)
    environ = {}
    if invalid:
        environ.update(
            NATIVE_AI_ACTIVE_KID="test", NATIVE_AI_MASTER_KEYS=json.dumps({"test": invalid_value})
        )
    base = config_dir(
        {
            "config": {"models": {"ai": {"enabled": True}}},
            "modules": {"enabled": ["framework", "system", "infra", "ai"]},
        }
    )
    app = create_public_app(base_dir=base, environ=environ)
    with pytest.raises(BootstrapError) as caught:
        async with app.router.lifespan_context(app):
            pytest.fail("错误的主密钥配置不得启动")
    cause = str(caught.value.__cause__)
    assert "config.models.ai" in cause and invalid_value not in cause
