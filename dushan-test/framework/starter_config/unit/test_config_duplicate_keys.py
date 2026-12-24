import pytest
from pydantic import BaseModel

from framework.starter_config.config.config_model import ConfigModel
from framework.starter_config.decorators.config_decorator import config_model
from framework.starter_config.definitions.enums.config_source_enum import ConfigSourceEnum
from framework.starter_config.provider.bootstrap_config_error import BootstrapConfigError
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider
from framework.starter_config.source.config_values import ConfigValues

pytestmark = pytest.mark.unit


class _HeaderSettings(BaseModel):
    headers: dict[str, str]


@config_model(
    "dup_probe",
    env_prefix="DUP_PROBE_",
    sources=(ConfigSourceEnum.ENVIRONMENT, ConfigSourceEnum.YAML),
)
class _DupProbeSettings(ConfigModel):
    headers: dict[str, str]
    items: list[dict[str, str]]


@pytest.mark.parametrize(
    ("raw", "annotation"),
    [
        ('{"token": "secret-a", "token": "secret-b"}', dict[str, str]),
        ('[{"name": "first", "name": "second"}]', list[dict[str, str]]),
        ('{"outer": {"k": "secret-1", "k": "secret-2"}}', dict[str, dict[str, str]]),
    ],
)
def test_parse_collection_rejects_duplicate_json_keys_without_echoing_values(raw, annotation):
    with pytest.raises(BootstrapConfigError) as caught:
        ConfigValues.parse_collection(raw, annotation, "probe.field（来源：环境变量 TEST_DUP）")
    message = str(caught.value)
    assert "重复键" in message
    assert "probe.field" in message
    assert "环境变量 TEST_DUP" in message
    assert "secret-" not in message


def test_parse_collection_still_reports_invalid_json_distinctly():
    with pytest.raises(BootstrapConfigError, match="必须使用 JSON"):
        ConfigValues.parse_collection("{broken", dict[str, str], "probe.field")


def test_bootstrap_provider_rejects_duplicate_keys_in_environment_collection(tmp_path):
    (tmp_path / "application.yaml").write_text(
        "server:\n  env: dev\n",
        encoding="utf-8",
    )
    provider = BootstrapConfigProvider.load(
        tmp_path,
        environ={"HEADERS": '{"x-key": "secret-alpha", "x-key": "secret-beta"}'},
    )
    with pytest.raises(BootstrapConfigError) as caught:
        provider.get_config(_HeaderSettings, prefix="")
    message = str(caught.value)
    assert "重复键" in message
    assert "环境变量 HEADERS" in message
    assert "secret-alpha" not in message
    assert "secret-beta" not in message


def test_config_provider_rejects_duplicate_keys_from_env_and_yaml_string_with_origin(config_dir):
    yaml_root = config_dir(
        {
            "config": {
                "models": {
                    "dup_probe": {
                        "headers": '{"a": "secret-y1", "a": "secret-y2"}',
                        "items": '[{"k": "ok"}]',
                    }
                }
            }
        }
    )
    bootstrap = BootstrapConfigProvider.load(yaml_root, environ={})
    with pytest.raises(BootstrapConfigError) as yaml_error:
        ConfigProvider.resolve_model(bootstrap, _DupProbeSettings)
    yaml_msg = str(yaml_error.value)
    assert "重复键" in yaml_msg
    assert "config.models.dup_probe.headers" in yaml_msg
    assert "来源：" in yaml_msg
    assert "secret-y1" not in yaml_msg
    assert "secret-y2" not in yaml_msg

    env_root = config_dir(
        {
            "config": {
                "models": {
                    "dup_probe": {
                        "headers": {},
                        "items": [],
                    }
                }
            }
        }
    )
    bootstrap_env = BootstrapConfigProvider.load(
        env_root,
        environ={"DUP_PROBE_ITEMS": '[{"id": "secret-e1", "id": "secret-e2"}]'},
    )
    with pytest.raises(BootstrapConfigError) as env_error:
        ConfigProvider.resolve_model(bootstrap_env, _DupProbeSettings)
    env_msg = str(env_error.value)
    assert "重复键" in env_msg
    assert "环境变量 DUP_PROBE_ITEMS" in env_msg
    assert "secret-e1" not in env_msg
    assert "secret-e2" not in env_msg
