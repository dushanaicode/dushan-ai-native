import asyncio
import base64
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import ssl
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call
from urllib.parse import urlencode

import bcrypt
import pytest
import yaml
from pydantic import HttpUrl, TypeAdapter, ValidationError

from fixtures.release_sql import DEFAULT_MODULES, RELEASE_SQL_FILES
from framework.common.utils.validation_utils import ValidationUtils
from framework.starter_ai.public import AiSettings
from framework.starter_cache.config.cache_settings import CacheSettings
from framework.starter_config.provider.bootstrap_config_provider import BootstrapConfigProvider
from framework.starter_config.provider.config_provider import ConfigProvider
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_ip.config.ip_settings import IpSettings
from framework.starter_job.config.job_settings import JobSettings
from framework.starter_mq.config.mq_settings import MQSettings
from framework.starter_websocket.config.websocket_settings import WebSocketSettings
from module_im.config.im_settings import ImSettings
from module_im.framework.websocket.im_service_socket import MEMBER_AUDIENCE
from module_infra.framework.file.core.client.db.db_file_client_config import DBFileClientConfig
from module_member.config.member_auth_settings import MemberAuthSettings
from module_pay.config.pay_settings import PaySettings
from module_system.config.system_settings import SystemSettings
from module_system.controller.admin.auth.vo.auth.auth_login_req_vo import AuthLoginReqVO
from server.config.application_settings import ApplicationSettings

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("native_docker_prepare", ROOT / "docker/prepare.py")
PREPARE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PREPARE)

CONVERTER_SPEC = importlib.util.spec_from_file_location(
    "native_seed_sql_converter", ROOT / "dushan-test/tools/sql-dialects/seed_sql_converter.py"
)
CONVERTER_MODULE = importlib.util.module_from_spec(CONVERTER_SPEC)
CONVERTER_SPEC.loader.exec_module(CONVERTER_MODULE)


@pytest.fixture
def allowed_temp_root(tmp_path, monkeypatch) -> Path:
    """将当前工作目录切到独立临时目录并返回受控 Temp 根目录。"""
    monkeypatch.chdir(tmp_path)
    temp_root = (Path.cwd().resolve() / "Temp").resolve()
    probe = (temp_root / "probe").resolve()
    assert probe.is_relative_to(temp_root) and probe != temp_root
    return temp_root


@pytest.fixture
def prepared(allowed_temp_root):
    output = allowed_temp_root / "runtime"
    PREPARE.Prepare.prepare(output, "https://admin.example.com:18443")
    return output


def test_deskbase_origins_match_member_audience():
    assert PREPARE.Prepare.DESKBASE_ORIGINS == MEMBER_AUDIENCE.origins


def test_generated_config_matches_backend_contracts(prepared):
    provider = BootstrapConfigProvider.load(prepared / "application", app_env="prod", environ={})
    application = provider.get_config(ApplicationSettings)
    assert application.granian.workers == 1
    assert application.modules.enabled == (*DEFAULT_MODULES, "ai")
    assert "module_ai" in application.modules.packages
    assert application.config.models["ai"] == {"enabled": True, "private_origins": []}
    assert not application.server.docs_enabled
    models = application.config.models
    assert models["im"] == {"ws_mode": "direct"}
    im = ImSettings.model_validate(models["im"])
    assert im.gateway_token is None
    assert im.signing_secret is None
    pay = PaySettings.model_validate(models["pay"])
    assert pay.mode == "prod" and not pay.mock_enabled
    assert pay.credentials == () and pay.callback_origin is None
    staging = BootstrapConfigProvider.load(prepared / "application", app_env="staging", environ={})
    staging_models = staging.get_config(ApplicationSettings).config.models
    assert PaySettings.model_validate(staging_models["pay"]).mode == "staging"
    database = DatabaseSettings.model_validate(models["database"])
    assert database.enabled
    assert len(database.sources) == 1
    for key, model in (
        ("cache", CacheSettings),
        ("job", JobSettings),
        ("mq", MQSettings),
        ("websocket", WebSocketSettings),
    ):
        assert model.model_validate(models[key]).enabled
    system = SystemSettings.model_validate(models["system"])
    assert system.refresh_cookie_secure
    assert system.allowed_origins == (
        "https://admin.example.com:18443",
        "http://tauri.localhost",
        "tauri://localhost",
    )
    member_auth = MemberAuthSettings.model_validate(models["member_auth"])
    assert member_auth.refresh_cookie_secure


def test_ai_master_key_is_private_and_unique(allowed_temp_root, capsys):
    keys = set()
    for name in ("first", "second"):
        output = allowed_temp_root / name
        PREPARE.Prepare.prepare(output, "http://localhost:18080")
        captured = capsys.readouterr()
        path = output / "secrets/ai.env"
        if os.name == "posix":
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        environ = dict(line.split("=", 1) for line in lines)
        assert environ["NATIVE_AI_ACTIVE_KID"] == "v1"
        ring = json.loads(environ["NATIVE_AI_MASTER_KEYS"])
        assert list(ring) == ["v1"]
        key = ring["v1"]
        assert len(base64.b64decode(key, validate=True)) == 32
        keys.add(key)
        if key in captured.out or key in captured.err:
            pytest.fail("AI 主密钥出现在终端输出")
        for other in output.rglob("*"):
            if other != path and other.is_file() and key.encode() in other.read_bytes():
                pytest.fail(f"AI 主密钥重复写入 {other.relative_to(output)}")

        provider = BootstrapConfigProvider.load(output / "application", environ=environ)
        settings = ConfigProvider.resolve_model(provider, AiSettings)
        assert settings.enabled and settings.active_kid == "v1"
        assert settings.private_origins == []
    assert len(keys) == 2


def test_compose_passes_ai_environment_to_backend(prepared):
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("需要 Docker Compose 解析配置")
    lines = (prepared / "secrets/ai.env").read_text(encoding="utf-8").splitlines()
    env = {
        **os.environ,
        "NATIVE_RUNTIME_DIR": str(prepared),
        "NATIVE_TLS_DIR": str(prepared),
        "NATIVE_PUBLIC_ORIGIN": "https://admin.example.com:18443",
    }
    command = [docker, "compose"]
    for filename in ("compose.yaml", "compose.https.yaml", "compose.gateway.yaml"):
        command.extend(["-f", filename])
        if filename == "compose.gateway.yaml":
            env["NATIVE_IM_WS_MODE"] = "gateway"
        result = subprocess.run(
            [*command, "config", "--format", "json"],
            cwd=ROOT / "docker/app",
            env=env,
            capture_output=True,
            check=True,
            timeout=30,
        )
        backend = json.loads(result.stdout)["services"]["backend"]["environment"]
        for line in lines:
            name, value = line.split("=", 1)
            if backend[name] != value:
                pytest.fail(f"{filename} 解析后的 {name} 与 ai.env 不一致")


def test_credentials_seed_and_storage_are_consistent(prepared):
    credentials = json.loads((prepared / "credentials.json").read_text(encoding="utf-8"))
    config = yaml.safe_load((prepared / "application/application.yaml").read_text(encoding="utf-8"))
    assert credentials["redis-password"] == config["config"]["models"]["cache"]["password"]
    AuthLoginReqVO(username="admin", password=credentials["admin"])
    assert len(credentials["vendor-password"]) <= 32

    default_secret = credentials["oauth2-default-secret"]
    member_secret = credentials["oauth2-member-secret"]
    assert default_secret != member_secret
    for key, value in (("default", default_secret), ("member", member_secret)):
        assert len(value) >= 32, key
        assert value not in {
            "dushan-default-secret",
            "dushan-member-secret",
            PREPARE.Prepare.UNINITIALIZED_SENTINEL,
        }

    mysql_init_path = prepared / "mysql-init/999_deployment_credentials.sql"
    mysql_init_bytes = mysql_init_path.read_bytes()
    assert b"\r\n" not in mysql_init_bytes
    assert len(list((prepared / "mysql-init").glob("*.sql"))) == 31

    # bootstrap-sql/ 仅保留 MySQL 存储过程脚本，其余六种方言不再生成裸激活脚本。
    bootstrap_files = sorted(path.name for path in (prepared / "bootstrap-sql").glob("*.sql"))
    assert bootstrap_files == ["mysql_999_deployment_credentials.sql"]
    script_path = prepared / "bootstrap-sql" / "mysql_999_deployment_credentials.sql"
    raw = script_path.read_bytes()
    assert b"\r\n" not in raw
    assert raw == mysql_init_bytes

    seed = raw.decode("utf-8")
    assert "START TRANSACTION;" in seed
    assert "DECLARE EXIT HANDLER FOR SQLEXCEPTION" in seed
    assert "ROLLBACK;" in seed
    assert "RESIGNAL;" in seed
    assert "FOR UPDATE;" in seed
    assert seed.count("IF ROW_COUNT() != 1 THEN") == 4
    assert "SIGNAL SQLSTATE '45000'" in seed
    assert "COMMIT;" in seed
    call = re.search(r"CALL (\w+)\('([^']+)', '([^']+)', '([^']+)', @\w+\);", seed)
    assert call is not None
    name, password_hash, default, member = call.groups()
    assert f"CREATE PROCEDURE {name}(" in seed
    assert f"DROP PROCEDURE {name};" in seed
    assert bcrypt.checkpw(credentials["admin"].encode(), password_hash.encode())
    assert not bcrypt.checkpw(b"admin123", password_hash.encode())
    assert (default, member) == (default_secret, member_secret)
    assert "UPDATE system_users SET password=p_admin_hash" in seed
    assert "UPDATE system_oauth2_client SET secret=p_default_secret" in seed
    assert "UPDATE system_oauth2_client SET secret=p_member_secret" in seed
    assert "logo='https://admin.example.com:18443/favicon.ico'" in seed
    assert '{"domain":"https://admin.example.com:18443"}' in seed
    assert PREPARE.Prepare.UNINITIALIZED_SENTINEL in seed
    assert "EXISTS (" in seed
    assert "SET password='!UNINITIALIZED!'" not in seed

    for non_mysql in PREPARE.Prepare.SUPPORTED_DIALECTS:
        if non_mysql == "mysql":
            continue
        with pytest.raises(ValueError, match="mysql"):
            PREPARE.Prepare.render_bootstrap_sql(
                non_mysql,
                admin_password_hash=password_hash,
                default_client_secret=default_secret,
                member_client_secret=member_secret,
                origin="https://admin.example.com:18443",
            )


@pytest.mark.parametrize("dialect", PREPARE.Prepare.SUPPORTED_DIALECTS)
def test_ai_runtime_seed_defaults(dialect):
    source = ROOT / "dushan-backend/sql" / dialect / "ai/01_ai_data.sql"
    sql = source.read_text(encoding="utf-8")
    assert "'ai.enabled', 'true'" in sql
    assert "'ai.mode', 'read_only'" in sql


def test_database_initialization_preserves_module_order_and_source(prepared):
    sources = RELEASE_SQL_FILES
    generated = sorted((prepared / "mysql-init").glob("*.sql"))
    assert [path.name for path in generated] == [
        *(f"{index:03d}_{Path(source).name}" for index, source in enumerate(sources)),
        "999_deployment_credentials.sql",
    ]
    for path, source in zip(generated, sources):
        assert path.read_bytes() == (ROOT / "dushan-backend/sql/mysql" / source).read_bytes()


def test_prepare_retries_windows_rename_until_success(allowed_temp_root, monkeypatch):
    output = allowed_temp_root / "runtime"
    sleep = Mock()
    attempts = 0

    def rename(staging, target):
        nonlocal attempts
        attempts += 1
        if attempts <= 3:
            raise PermissionError
        shutil.copytree(staging, target)
        shutil.rmtree(staging)
        return target

    monkeypatch.setattr(PREPARE.sys, "platform", "win32")
    monkeypatch.setattr(PREPARE.time, "sleep", sleep)
    monkeypatch.setattr(Path, "rename", rename)
    PREPARE.Prepare.prepare(output, "https://admin.example.com:18443")

    assert attempts == 4
    assert sleep.call_args_list == [call(0.2)] * 3
    assert (output / "credentials.json").is_file()


@pytest.mark.parametrize(
    ("platform", "error_type", "attempts"),
    [("win32", PermissionError, 10), ("linux", PermissionError, 1), ("win32", OSError, 1)],
)
def test_prepare_rename_failure_cleans_staging(
    allowed_temp_root, monkeypatch, platform, error_type, attempts
):
    errors = [error_type() for _ in range(attempts)]
    rename = Mock(side_effect=errors)
    sleep = Mock()
    monkeypatch.setattr(PREPARE.sys, "platform", platform)
    monkeypatch.setattr(PREPARE.time, "sleep", sleep)
    monkeypatch.setattr(Path, "rename", rename)

    with pytest.raises(error_type) as exc:
        PREPARE.Prepare.prepare(allowed_temp_root / "runtime", "https://admin.example.com:18443")

    assert exc.value is errors[-1]
    assert rename.call_count == attempts
    assert sleep.call_args_list == [call(0.2)] * (attempts - 1)
    assert list(allowed_temp_root.iterdir()) == []


def test_repeat_preparation_does_not_replace_existing_secrets(prepared):
    before = (prepared / "credentials.json").read_bytes()
    with pytest.raises(FileExistsError):
        PREPARE.Prepare.prepare(prepared, "http://localhost:18080")
    assert (prepared / "credentials.json").read_bytes() == before


@pytest.mark.parametrize(
    ("origin", "expected_message"),
    [
        ("http://192.168.1.10:18080", "非回环部署必须配置可信 HTTPS"),
        ("https://admin.example.com/path", "不带路径或凭据"),
        ("https://user:password@example.com", "不带路径或凭据"),
        ("https://example.com\n", "不得包含空白、控制字符"),
        ("https://example.com:0", "端口必须在 1～65535 之间"),
        ("https://example.com:65536", "端口必须在 1～65535 之间"),
        ("https://example.com:", "端口不能为空"),
        ("http://foo.123", "末级标签不得为纯数字"),
        ("https://foo.123", "末级标签不得为纯数字"),
        ("https://admin.123", "末级标签不得为纯数字"),
        ("https://a.b.0", "末级标签不得为纯数字"),
        ("https://admin.0x123", "末级标签不得为十六进制数字格式"),
        ("https://0x7f000001", "末级标签不得为十六进制数字格式"),
        ("https://xn--123.example.com", "IDNA 编码非法"),
        ("https://a.xn--123", "IDNA 编码非法"),
        ("https://xn--abc-def.example.com", "IDNA 编码非法"),
        ("https://xn--.example.com", "IDNA 编码非法"),
        ("https://xn--abc.example.com", "IDNA 编码非法"),
        ("https://xn--a.example.com", "IDNA 编码非法"),
    ],
)
def test_invalid_origin_does_not_create_files(allowed_temp_root, origin, expected_message):
    # 先确认同一受控输出根下合法来源可以正常生成，避免输出路径错误掩盖来源校验。
    control_output = allowed_temp_root / "valid-control"
    PREPARE.Prepare.prepare(control_output, "https://admin.example.com:18443")
    assert (control_output / "credentials.json").is_file()

    output = allowed_temp_root / "rejected-runtime"
    assert output.resolve().is_relative_to(allowed_temp_root)
    assert output.resolve() != allowed_temp_root

    with pytest.raises(ValueError, match=expected_message) as exc_info:
        PREPARE.Prepare.prepare(output, origin)
    assert "Temp" not in str(exc_info.value)
    assert not output.exists()
    assert [item.name for item in allowed_temp_root.iterdir()] == ["valid-control"]


def test_origin_hostname_validation_matches_backend_http_url_contract():
    http_url_adapter = TypeAdapter(HttpUrl)
    for rejected in (
        "http://foo.123",
        "https://foo.123",
        "https://admin.123",
        "https://a.b.0",
        "https://foo.0x",
        "https://admin.0x123",
        "https://a.123.456",
        "https://xn--123.example.com",
        "https://a.xn--123",
        "https://xn--abc-def.example.com",
        "https://xn--.example.com",
        "https://xn--abc.example.com",
        "https://xn--a.example.com",
    ):
        assert not ValidationUtils.is_url(rejected), rejected
        with pytest.raises(ValidationError):
            http_url_adapter.validate_python(rejected)
        with pytest.raises(ValueError):
            PREPARE.Prepare._validate_origin(rejected)

    for accepted, expected_origin in (
        ("https://foo.123a", "https://foo.123a"),
        ("https://foo.0x1g", "https://foo.0x1g"),
        ("https://admin.example.com:443", "https://admin.example.com"),
        ("https://admin.example.com:18443", "https://admin.example.com:18443"),
        ("http://localhost:80", "http://localhost"),
        ("http://[::1]:18080", "http://[::1]:18080"),
        ("https://[::1]:443", "https://[::1]"),
        ("https://xn--fiqs8s.example.com", "https://xn--fiqs8s.example.com"),
        ("https://admin.xn--fiqs8s", "https://admin.xn--fiqs8s"),
        ("https://XN--BCHER-KVA.Example.Com:443/", "https://xn--bcher-kva.example.com"),
        ("https://中文.example.com:18443/", "https://xn--fiq228c.example.com:18443"),
        ("https://bücher.example.com", "https://xn--bcher-kva.example.com"),
    ):
        normalized = PREPARE.Prepare._validate_origin(accepted)
        assert normalized == expected_origin
        assert ValidationUtils.is_url(normalized)
        DBFileClientConfig(domain=normalized)


def test_preparation_rejects_path_outside_cwd_temp(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="Temp"):
        PREPARE.Prepare.prepare(ROOT / "docker-invalid-runtime", "http://localhost:18080")

    cwd_dir = tmp_path / "workspace"
    cwd_dir.mkdir()
    outside_dir = tmp_path / "outside-runtime"
    monkeypatch.chdir(cwd_dir)

    with pytest.raises(ValueError, match="Temp"):
        PREPARE.Prepare.prepare(outside_dir, "https://admin.example.com:18443")
    assert not outside_dir.exists()

    temp_root = cwd_dir / "Temp"
    with pytest.raises(ValueError, match="Temp"):
        PREPARE.Prepare.prepare(temp_root, "https://admin.example.com:18443")
    assert not temp_root.exists()

    # 若当前工作目录的 Temp/ 本身是指向仓外的联接点或符号链接，必须拒绝写入。
    escape_target = tmp_path / "escape-target"
    escape_target.mkdir()
    if os.name == "nt":
        created = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(temp_root), str(escape_target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        assert created.returncode == 0, created.stderr
    else:
        temp_root.symlink_to(escape_target, target_is_directory=True)
    try:
        with pytest.raises(ValueError, match="Temp"):
            PREPARE.Prepare.prepare(
                temp_root / "escaped-runtime", "https://admin.example.com:18443"
            )
        assert not (escape_target / "escaped-runtime").exists()
    finally:
        if os.name == "nt":
            temp_root.rmdir()
        else:
            temp_root.unlink()


@pytest.mark.parametrize(
    ("raw_origin", "expected_origin", "expected_secure"),
    [
        ("HTTPS://Admin.Example.Com/", "https://admin.example.com", True),
        ("HtTpS://Admin.Example.Com:443/", "https://admin.example.com", True),
        ("HtTpS://Admin.Example.Com:18443/", "https://admin.example.com:18443", True),
        ("HTTPS://[::1]:443", "https://[::1]", True),
        ("HTTPS://[::1]:18443/", "https://[::1]:18443", True),
        ("https://admin.example.com:80", "https://admin.example.com:80", True),
        ("HTTP://LocalHost:80/", "http://localhost", False),
        ("HTTP://LocalHost:18080/", "http://localhost:18080", False),
        ("http://[::1]:80", "http://[::1]", False),
    ],
)
def test_canonical_origin_derives_consistent_security_flags_and_seeds(
    allowed_temp_root, raw_origin, expected_origin, expected_secure
):
    output = allowed_temp_root / "canonical-runtime"
    PREPARE.Prepare.prepare(output, raw_origin)

    credentials = json.loads((output / "credentials.json").read_text(encoding="utf-8"))
    assert credentials["origin"] == expected_origin

    provider = BootstrapConfigProvider.load(output / "application", app_env="prod", environ={})
    application = provider.get_config(ApplicationSettings)
    models = application.config.models
    system = SystemSettings.model_validate(models["system"])
    member_auth = MemberAuthSettings.model_validate(models["member_auth"])
    websocket = WebSocketSettings.model_validate(models["websocket"])
    assert system.allowed_origins == (expected_origin, *MEMBER_AUDIENCE.origins)
    assert websocket.allowed_origins == (expected_origin,)
    assert system.refresh_cookie_secure is expected_secure
    assert member_auth.refresh_cookie_secure is expected_secure

    bootstrap = (output / "mysql-init/999_deployment_credentials.sql").read_text(encoding="utf-8")
    assert f'{{"domain":"{expected_origin}"}}' in bootstrap
    assert f"logo='{expected_origin}/favicon.ico'" in bootstrap


def test_application_config_normalizes_mixed_case_origin_when_called_directly(tmp_path):
    output = tmp_path / "direct-app"
    (output / "application").mkdir(parents=True)
    passwords = {
        "mysql-password": "Aa9!" + "a" * 32,
        "redis-password": "Aa9!" + "b" * 32,
    }
    PREPARE.Prepare.application(ROOT, output, passwords, "HtTpS://Admin.Example.Com:443/")

    config = yaml.safe_load((output / "application/application.yaml").read_text(encoding="utf-8"))
    models = config["config"]["models"]
    assert models["system"]["allowed_origins"] == [
        "https://admin.example.com",
        *MEMBER_AUDIENCE.origins,
    ]
    assert models["websocket"]["allowed_origins"] == ["https://admin.example.com"]
    assert models["system"]["refresh_cookie_secure"] is True
    assert models["member_auth"]["refresh_cookie_secure"] is True


def _copy_minimal_repo_for_prepare(target_root: Path) -> None:
    (target_root / "dushan-backend").mkdir(parents=True)
    shutil.copyfile(
        ROOT / "dushan-backend/application.yaml",
        target_root / "dushan-backend/application.yaml",
    )
    shutil.copytree(
        ROOT / "dushan-backend/sql/mysql",
        target_root / "dushan-backend/sql/mysql",
    )
    (target_root / "docker/db/mysql").mkdir(parents=True)
    shutil.copyfile(
        ROOT / "docker/db/mysql/mark-ready.sh",
        target_root / "docker/db/mysql/mark-ready.sh",
    )


@pytest.mark.parametrize("relative", ["crm/01_bpm_data.sql", "crm/02_system_dict_data_bpm.sql"])
def test_prepare_requires_approval_inputs(tmp_path, relative):
    _copy_minimal_repo_for_prepare(tmp_path)
    (tmp_path / "dushan-backend/sql/mysql" / relative).unlink()
    with pytest.raises(FileNotFoundError, match=relative):
        PREPARE.Prepare._resolve_mysql_sql_files(tmp_path)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("'CRM_RECEIVABLE_SETTLE', 1, 0", "'CRM_RECEIVABLE_SETTLE', 1, 1"),
        ("'bpm_result_cc'", "'bpm_task_pending'"),
        ("'bpm_instance_result'", "'missing'"),
        ("""3, 2, '["INTERNAL"]'""", """3, 1, '["INTERNAL"]'"""),
        ("""'["INTERNAL"]'""", """'["SMS"]'"""),
        ("'系统', 1, 1", "'系统', 0, 1"),
        ("'系统', 1, 1", "'系统', 1, 0"),
    ],
)
def test_prepare_rejects_invalid_approval_seed(tmp_path, before, after):
    _copy_minimal_repo_for_prepare(tmp_path)
    path = tmp_path / "dushan-backend/sql/mysql/crm/01_bpm_data.sql"
    path.write_text(path.read_text(encoding="utf-8").replace(before, after, 1), encoding="utf-8")
    with pytest.raises(ValueError, match="审批"):
        PREPARE.Prepare._resolve_mysql_sql_files(tmp_path)


def test_prepare_rejects_duplicate_approval_notice_in_another_module(tmp_path):
    _copy_minimal_repo_for_prepare(tmp_path)
    sql = tmp_path / "dushan-backend/sql/mysql"
    data = (sql / "crm/01_bpm_data.sql").read_text(encoding="utf-8")
    path = sql / "system/01_system_data.sql"
    duplicate = data[data.index("INSERT IGNORE INTO `system_notification_notice") :]
    path.write_text(
        path.read_text(encoding="utf-8")
        + duplicate.replace("bpm_task_pending", "BPM_TASK_PENDING"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="bpm_task_pending"):
        PREPARE.Prepare._resolve_mysql_sql_files(tmp_path)


def test_prepare_rejects_incomplete_or_unexpected_sql_and_leaves_no_partial_output(
    tmp_path, monkeypatch
):
    fake_repo = tmp_path / "fake-repo"
    _copy_minimal_repo_for_prepare(fake_repo)
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    monkeypatch.setattr(PREPARE.Prepare, "_repo_root", staticmethod(lambda: fake_repo))
    temp_root = (workspace / "Temp").resolve()

    trade = fake_repo / "dushan-backend/sql/mysql/trade/00_module_trade.sql"
    original = trade.read_bytes()
    trade.write_bytes(original.replace(b"CREATE TABLE trade_order (", b"CREATE TABLE missing ("))
    with pytest.raises(ValueError, match="trade_order"):
        PREPARE.Prepare._resolve_mysql_sql_files(fake_repo)
    trade.write_bytes(original)

    ai = fake_repo / "dushan-backend/sql/mysql/ai/00_module_ai.sql"
    original = ai.read_bytes()
    ai.write_bytes(original.replace(b"CREATE TABLE ai_action (", b"CREATE TABLE missing ("))
    with pytest.raises(ValueError, match="ai_action"):
        PREPARE.Prepare._resolve_mysql_sql_files(fake_repo)
    ai.write_bytes(original)

    schema = fake_repo / "dushan-backend/sql/mysql/im/00_module_im.sql"
    original = schema.read_bytes()
    schema.write_bytes(original.replace(b"CREATE TABLE im_reception (", b"CREATE TABLE missing ("))
    with pytest.raises(ValueError, match="im_reception"):
        PREPARE.Prepare.prepare(temp_root / "incomplete-im", "https://admin.example.com:18443")
    assert not temp_root.exists() or list(temp_root.iterdir()) == []
    schema.write_bytes(original)

    # 1. 缺失单份模块种子文件：必须在建目录前拒绝，零输出、零暂存残留。
    member_menu = fake_repo / "dushan-backend/sql/mysql/member/03_system_menu_data_member.sql"
    saved_member_menu = member_menu.read_bytes()
    member_menu.unlink()
    missing_single_out = temp_root / "missing-single"
    with pytest.raises(FileNotFoundError, match="member/03_system_menu_data_member.sql"):
        PREPARE.Prepare.prepare(missing_single_out, "https://admin.example.com:18443")
    assert not missing_single_out.exists()
    assert not temp_root.exists() or list(temp_root.iterdir()) == []
    member_menu.write_bytes(saved_member_menu)

    # 2. 缺失整个会员目录：同样拒绝且零输出。
    member_dir = fake_repo / "dushan-backend/sql/mysql/member"
    member_backup = tmp_path / "member-backup"
    shutil.move(str(member_dir), str(member_backup))
    missing_dir_out = temp_root / "missing-member-dir"
    with pytest.raises(FileNotFoundError, match="member/00_module_member.sql"):
        PREPARE.Prepare.prepare(missing_dir_out, "https://admin.example.com:18443")
    assert not missing_dir_out.exists()
    assert not temp_root.exists() or list(temp_root.iterdir()) == []
    shutil.move(str(member_backup), str(member_dir))

    # 3. 空 SQL 文件：拒绝且零输出。
    infra_seed = fake_repo / "dushan-backend/sql/mysql/infra/01_infra_data.sql"
    saved_infra_seed = infra_seed.read_bytes()
    infra_seed.write_bytes(b"")
    empty_file_out = temp_root / "empty-sql"
    with pytest.raises(ValueError, match="infra/01_infra_data.sql"):
        PREPARE.Prepare.prepare(empty_file_out, "https://admin.example.com:18443")
    assert not empty_file_out.exists()
    assert not temp_root.exists() or list(temp_root.iterdir()) == []
    infra_seed.write_bytes(saved_infra_seed)

    # 4. 存在未登记的多余 SQL 文件：拒绝且零输出。
    stray_sql = fake_repo / "dushan-backend/sql/mysql/infra/99_unexpected.sql"
    stray_sql.write_text("SELECT 1;\n", encoding="utf-8")
    extra_sql_out = temp_root / "extra-sql"
    with pytest.raises(ValueError, match="infra/99_unexpected.sql"):
        PREPARE.Prepare.prepare(extra_sql_out, "https://admin.example.com:18443")
    assert not extra_sql_out.exists()
    assert not temp_root.exists() or list(temp_root.iterdir()) == []
    stray_sql.unlink()

    # 5. 生成中途失败：清理暂存目录，不留下半成品目标目录。
    def _boom(*_args, **_kwargs):
        raise RuntimeError("injected mid-stage failure")

    monkeypatch.setattr(PREPARE.Prepare, "database", staticmethod(_boom))
    mid_fail_out = temp_root / "mid-fail"
    with pytest.raises(RuntimeError, match="injected mid-stage failure"):
        PREPARE.Prepare.prepare(mid_fail_out, "https://admin.example.com:18443")
    assert not mid_fail_out.exists()
    assert not temp_root.exists() or list(temp_root.iterdir()) == []


def test_seed_sql_converter_validates_exact_input_and_output_manifests(tmp_path):
    converter = CONVERTER_MODULE.SeedSqlConverter
    sql_root = tmp_path / "sql"
    shutil.copytree(ROOT / "dushan-backend/sql/mysql", sql_root / "mysql")

    # 1. 正常 21 份输入必须生成精确 126 份输出。
    valid_out = tmp_path / "out-valid"
    outputs = converter.generate(sql_root, valid_out)
    assert len(outputs) == 126
    assert len(list(valid_out.rglob("*.sql"))) == 126

    # 2. 缺单份种子输入时直接报 FileNotFoundError 且输出目录零写入。
    member_menu = sql_root / "mysql/member/03_system_menu_data_member.sql"
    saved_member_menu = member_menu.read_bytes()
    member_menu.unlink()
    missing_out = tmp_path / "out-missing"
    with pytest.raises(FileNotFoundError, match="member/03_system_menu_data_member.sql"):
        converter.generate(sql_root, missing_out)
    assert not missing_out.exists()
    member_menu.write_bytes(saved_member_menu)

    # 业务菜单和配置种子缺件或空文件均须拒绝。
    for relative in (
        "crm/01_bpm_data.sql",
        "crm/02_system_dict_data_bpm.sql",
        "crm/03_system_menu_data_crm.sql",
        "im/01_im_data.sql",
        "im/03_system_menu_data_im.sql",
        "product/03_system_menu_data_product.sql",
        "trade/01_trade_data.sql",
        "ai/01_ai_data.sql",
        "ai/02_system_dict_data_ai.sql",
        "ai/03_system_menu_data_ai.sql",
    ):
        menu = sql_root / "mysql" / relative
        original = menu.read_bytes()
        menu.unlink()
        with pytest.raises(FileNotFoundError, match=relative):
            converter.generate(sql_root, missing_out)
        menu.write_bytes(b"")
        with pytest.raises(ValueError, match=relative):
            converter.generate(sql_root, missing_out)
        assert not missing_out.exists()
        menu.write_bytes(original)

    # 3. 缺整个模块目录时直接拒绝且零写入。
    member_dir = sql_root / "mysql/member"
    member_backup = tmp_path / "member-dir-backup"
    shutil.move(str(member_dir), str(member_backup))
    missing_dir_out = tmp_path / "out-missing-dir"
    with pytest.raises(FileNotFoundError, match="member/01_member_data.sql"):
        converter.generate(sql_root, missing_dir_out)
    assert not missing_dir_out.exists()
    shutil.move(str(member_backup), str(member_dir))

    # 4. 出现未登记的多余种子文件时拒绝且零写入。
    extra_seed = sql_root / "mysql/system/04_unexpected_seed.sql"
    extra_seed.write_text("SET NAMES utf8mb4;\n", encoding="utf-8")
    extra_out = tmp_path / "out-extra"
    with pytest.raises(ValueError, match="system/04_unexpected_seed.sql"):
        converter.generate(sql_root, extra_out)
    assert not extra_out.exists()
    extra_seed.unlink()

    # 5. 某一份输入语法非法时不得先写出部分方言产物。
    broken_seed = sql_root / "mysql/member/02_system_dict_data_member.sql"
    saved_broken = broken_seed.read_bytes()
    broken_seed.write_text("DROP TABLE system_users;\n", encoding="utf-8")
    broken_out = tmp_path / "out-broken"
    with pytest.raises(ValueError, match="不支持的种子语句"):
        converter.generate(sql_root, broken_out)
    assert not broken_out.exists()
    broken_seed.write_bytes(saved_broken)


def test_generated_config_enables_export_fetch_all_and_offline_ip(prepared):
    """部署生成的配置显式开启导出全量读取和离线地区 IP 查询，保持公共默认与在线查询关闭。"""
    source = yaml.safe_load((ROOT / "dushan-backend/application.yaml").read_text(encoding="utf-8"))
    assert source["page"]["fetch_all_enabled"] is False
    assert source["config"]["models"]["ip"]["enabled"] is False
    provider = BootstrapConfigProvider.load(prepared / "application", app_env="prod", environ={})
    application = provider.get_config(ApplicationSettings)
    assert application.page.fetch_all_enabled is True
    assert application.page.fetch_all_max_rows == source["page"]["fetch_all_max_rows"]
    ip = IpSettings.model_validate(application.config.models["ip"])
    assert ip.enabled is True
    assert ip.local_enabled is True
    assert ip.online_enabled is False


def test_dev_profile_enables_export_fetch_all_and_offline_ip(tmp_path):
    """开发环境配置覆盖打开导出全量读取和离线地区 IP 查询，上限沿用公共默认且在线查询保持关闭。"""
    backend = ROOT / "dushan-backend"
    for filename in ("application.yaml", "application-dev.yaml"):
        shutil.copyfile(backend / filename, tmp_path / filename)
    source = yaml.safe_load((backend / "application.yaml").read_text(encoding="utf-8"))
    provider = BootstrapConfigProvider.load(tmp_path, app_env="dev", environ={})
    application = provider.get_config(ApplicationSettings)
    assert application.page.fetch_all_enabled is True
    assert application.page.fetch_all_max_rows == source["page"]["fetch_all_max_rows"]
    ip = IpSettings.model_validate(application.config.models["ip"])
    assert ip.enabled is True
    assert ip.local_enabled is True
    assert ip.online_enabled is False


def test_prepare_sensitive_outputs_match_consumers_and_terminal_warning(allowed_temp_root, capsys):
    """核对生成目录中的全部敏感文件集合与消费者一致，且终端如实提示整个输出目录含敏感数据（不读凭据正文）。"""
    output = allowed_temp_root / "inventory-runtime"
    PREPARE.Prepare.prepare(output, "https://admin.example.com:18443")
    stdout = capsys.readouterr().out

    # 1. 终端提示不得宣称凭据仅写入 credentials.json，必须明确整个输出目录含敏感数据并列出取用入口。
    assert "仅写入 credentials.json" not in stdout
    assert "整个输出目录含敏感数据" in stdout
    assert "限制访问" in stdout
    assert "不得上传、提交或附在诊断里" in stdout
    assert "credentials.json" in stdout
    assert "application.yaml" in stdout
    assert "mysql-init" in stdout
    assert "mysql_999_deployment_credentials.sql" in stdout
    assert "bootstrap" in stdout

    # 2. secrets/ 目录只保留 Compose secrets 和后端环境文件。
    actual_secrets = sorted(path.name for path in (output / "secrets").iterdir() if path.is_file())
    assert actual_secrets == sorted((*PREPARE.Prepare.DOCKER_SECRET_FILES, "ai.env"))
    for removed_plaintext in (
        "admin",
        "rabbitmq-password",
        "minio-password",
        "ftp-password",
        "sftp-password",
        "vendor-password",
        "oauth2-default-secret",
        "oauth2-member-secret",
    ):
        assert not (output / "secrets" / removed_plaintext).exists(), removed_plaintext

    # 3. 核对每个敏感输出文件均在对应 compose 或部署入口中存在明确消费者。
    compose_corpus = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / "docker").rglob("compose*.yaml"))
    )
    for secret_name in actual_secrets:
        assert f"/secrets/{secret_name}" in compose_corpus, secret_name
    for runtime_file in (
        "redis.conf",
        "rabbitmq.conf",
        "minio.env",
        "ftp.env",
        "sftp-users.conf",
        "tidb-init.sql",
        "opengauss.env",
        "oceanbase.env",
        "kingbase.env",
        "dameng.env",
    ):
        assert (output / runtime_file).is_file(), runtime_file
        assert f"/{runtime_file}" in compose_corpus, runtime_file
    assert (output / "application/application.yaml").is_file()
    assert "/application" in compose_corpus
    assert (output / "mysql-init/999_deployment_credentials.sql").is_file()
    assert "/mysql-init" in compose_corpus
    assert sorted(p.name for p in (output / "bootstrap-sql").iterdir()) == [
        "mysql_999_deployment_credentials.sql"
    ]
    assert (output / "credentials.json").is_file()


def test_bootstrap_cli_rejects_invalid_env_without_exposing_input():
    with pytest.raises(ValueError, match="缺少数据库连接环境变量"):
        PREPARE.Prepare._resolve_bootstrap_db_url("postgresql", {})
    with pytest.raises(ValueError, match="不得同时设置"):
        PREPARE.Prepare._resolve_bootstrap_db_url(
            "postgresql",
            {
                "DUSHAN_BOOTSTRAP_DB_URL": "postgresql+asyncpg://u:p@127.0.0.1:5432/db",
                "DUSHAN_BOOTSTRAP_DB_HOST": "127.0.0.1",
            },
        )
    with pytest.raises(ValueError, match="要求连接驱动"):
        PREPARE.Prepare._resolve_bootstrap_db_url(
            "postgresql",
            {"DUSHAN_BOOTSTRAP_DB_URL": "mysql+aiomysql://u:p@127.0.0.1:3306/db"},
        )
    secret_marker = "SensitiveCliUrlSecret#99"
    with pytest.raises(ValueError) as bad_url_exc:
        PREPARE.Prepare._resolve_bootstrap_db_url(
            "mysql",
            {"DUSHAN_BOOTSTRAP_DB_URL": f"://bad:{secret_marker}@host"},
        )
    assert secret_marker not in str(bad_url_exc.value)

    dm_url = PREPARE.Prepare._resolve_bootstrap_db_url(
        "dm",
        {
            "DUSHAN_BOOTSTRAP_DB_HOST": "127.0.0.1",
            "DUSHAN_BOOTSTRAP_DB_PORT": "5236",
            "DUSHAN_BOOTSTRAP_DB_USER": "SYSDBA",
            "DUSHAN_BOOTSTRAP_DB_PASSWORD": "Aa9!Pass@Word#1",
        },
    )
    assert dm_url.drivername == "dm+dushan_async"
    assert dm_url.port == 5236
    assert dm_url.database is None


@pytest.mark.parametrize(
    "suffix",
    [
        "u:p@:3306/db",
        ":p@db:3306/db",
        "u@db:3306/db",
        "u:@db:3306/db",
        "u:p@db/db",
        "u:p@db:0/db",
        "u:p@db:65536/db",
        "u:p@db:3306/",
        "u:p@db:3306/db?autocommit=0",
        "u:p@db:3306/db?autocommit=false",
        "u:p@db:3306/db?autocommit=true",
        "u:p@db:3306/db?host=other",
        "u:p@db:3306/db?port=1234",
        "u:p@db:3306/db?user=other",
        "u:p@db:3306/db?password=other",
        "u:p@db:3306/db?db=other",
        "u:p@db:3306/db?database=other",
        "u:p@db:3306/db?unix_socket=other",
        "u:p@db:3306/db?init_command=commit",
    ],
)
def test_bootstrap_rejects_incomplete_or_overridden_target_before_connect(suffix):
    with pytest.raises(ValueError):
        PREPARE.Prepare._resolve_bootstrap_db_url(
            "mysql", {"DUSHAN_BOOTSTRAP_DB_URL": f"mysql+aiomysql://{suffix}"}
        )


@pytest.mark.parametrize("dialect", PREPARE.Prepare.SUPPORTED_DIALECTS)
def test_bootstrap_connection_forms_require_the_same_target(dialect):
    prepare = PREPARE.Prepare
    fields = {"HOST": "db", "USER": "u", "PASSWORD": "p", "PORT": "1234"}
    root = f"{prepare.DIALECT_DRIVER_NAMES[dialect]}://u:p@db:1234"
    if dialect != "dm":
        fields["NAME"] = "example"
        root += "/example"
    env = {f"DUSHAN_BOOTSTRAP_DB_{key}": value for key, value in fields.items()}
    url = prepare._resolve_bootstrap_db_url(dialect, {"DUSHAN_BOOTSTRAP_DB_URL": root})
    assert prepare._resolve_bootstrap_db_url(dialect, env) == url
    for key in env:
        with pytest.raises(ValueError):
            prepare._resolve_bootstrap_db_url(dialect, {**env, key: ""})
    with pytest.raises(ValueError):
        prepare._resolve_bootstrap_db_url(dialect, {"DUSHAN_BOOTSTRAP_DB_URL": root + "?dsn=other"})


@pytest.mark.parametrize(
    "args",
    [
        ["bootstrap", "--dialect", "mysql", "--password", "private-marker"],
        ["bootstrap", "--dialect", "mysql", "--admin-password", "private-marker"],
        ["bootstrap", "--dialect", "mysql", "--url", "private-marker"],
        ["bootstrap", "--dialect", "private-marker"],
        ["--url=private-marker"],
        ["--origin", "https://site.example:private-marker"],
    ],
)
def test_invalid_cli_arguments_only_print_fixed_usage(args, capsys):
    with pytest.raises(SystemExit) as err:
        PREPARE.Prepare.main(args)
    output = capsys.readouterr()
    assert err.value.code == 2
    assert not output.out
    assert "private-marker" not in output.err
    assert "Traceback" not in output.err
    assert "BOOTSTRAP_INVALID_ARGUMENTS" in output.err


@pytest.fixture
def bootstrap_input(monkeypatch):
    # 仅替换本次调用的文件对象，JSON 解码和字段校验仍走生产入口。
    source = Mock(spec=Path)
    source.is_file.return_value = True
    source.read_text.return_value = json.dumps(
        {
            "admin": "private-marker",
            "oauth2-default-secret": "Aa9!" + "a" * 32,
            "oauth2-member-secret": "Bb9!" + "b" * 32,
            "origin": "https://site.example",
        }
    )
    load = PREPARE.Prepare._load_bootstrap_credentials
    monkeypatch.setattr(PREPARE.Prepare, "_load_bootstrap_credentials", lambda _: load(source))
    return source


@pytest.fixture
def bootstrap_cli(monkeypatch, bootstrap_input):
    for field in ("HOST", "PORT", "USER", "PASSWORD", "NAME"):
        monkeypatch.delenv(f"DUSHAN_BOOTSTRAP_DB_{field}", raising=False)
    for name in ("PGSSLROOTCERT", "PGSSLCERT", "PGSSLKEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DUSHAN_BOOTSTRAP_DB_URL", "mysql+aiomysql://u:p@db:3306/example")
    monkeypatch.setattr(bcrypt, "hashpw", lambda *_: b"$2b$12$" + b"A" * 21 + b"." + b"B" * 31)
    return ["bootstrap", "--dialect", "mysql", "--credentials-file", "synthetic.json"]


@pytest.mark.parametrize(
    ("dialect", "query"),
    [
        ("mysql", "ssl_check_hostname=true&connect_timeout=3&charset=utf8mb4"),
        ("tidb", "ssl_check_hostname=true&connect_timeout=3"),
        ("oceanbase", "ssl_check_hostname=true&connect_timeout=3"),
        ("postgresql", "timeout=3&command_timeout=0.5&ssl=verify-full"),
        ("opengauss", "timeout=3"),
        ("kingbase", "timeout=3"),
        ("dm", "login_timeout=3"),
    ],
)
def test_bootstrap_passes_typed_driver_options(bootstrap_cli, monkeypatch, capsys, dialect, query):
    from asyncpg import compat

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    monkeypatch.setattr(ssl, "create_default_context", Mock(return_value=context))
    url, options = _bootstrap_engine_options(bootstrap_cli, monkeypatch, capsys, dialect, query)
    _, driver_args = url.get_dialect(_is_async=True)().create_connect_args(url)
    driver_args.update(options)
    if dialect in {"mysql", "tidb", "oceanbase"}:
        driver_args["ssl"].wrap_bio(ssl.MemoryBIO(), ssl.MemoryBIO(), server_hostname="db")
        assert driver_args["autocommit"] is False
        assert driver_args["connect_timeout"] == 3
        if dialect == "mysql":
            assert driver_args["charset"] == "utf8mb4"
    elif dialect == "dm":
        assert driver_args["autoCommit"] is False
        assert driver_args["connection_timeout"] == 10
        assert type(driver_args["login_timeout"]) is int and driver_args["login_timeout"] == 3
    else:

        async def consume_timeout():
            async with compat.timeout(driver_args["timeout"]):
                assert driver_args["timeout"] == 3

        asyncio.run(consume_timeout())
        if dialect == "postgresql":
            assert driver_args["command_timeout"] == 0.5
    if "ssl" in query:
        assert driver_args["ssl"] is context
        assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    assert not url.query


def _bootstrap_engine_options(bootstrap_cli, monkeypatch, capsys, dialect, query):
    # 在引擎创建边界截断，保留 CLI、选项校验和方言的实际传参路径。
    factory = Mock(side_effect=RuntimeError("offline"))
    monkeypatch.setattr("sqlalchemy.ext.asyncio.create_async_engine", factory)
    driver = PREPARE.Prepare.DIALECT_DRIVER_NAMES[dialect]
    url = f"{driver}://u:p@db:1234/example"
    if query:
        url += f"?{query}"
    monkeypatch.setenv("DUSHAN_BOOTSTRAP_DB_URL", url)
    bootstrap_cli[2] = dialect
    assert PREPARE.Prepare.main(bootstrap_cli) == 1
    assert "BOOTSTRAP_CONNECTION_FAILED" in capsys.readouterr().err
    factory.assert_called_once()
    assert factory.call_args.kwargs["hide_parameters"] is True
    return factory.call_args.args[0], factory.call_args.kwargs["connect_args"]


@pytest.mark.parametrize("dialect", PREPARE.Prepare.SUPPORTED_DIALECTS)
def test_bootstrap_without_options_preserves_transaction_defaults(
    bootstrap_cli, monkeypatch, capsys, dialect
):
    url, options = _bootstrap_engine_options(bootstrap_cli, monkeypatch, capsys, dialect, "")
    assert not url.query
    if dialect in {"mysql", "tidb", "oceanbase"}:
        assert options == {"autocommit": False}
    elif dialect == "dm":
        assert options == {"connection_timeout": 10, "autoCommit": False}
    else:
        assert options == {}


@pytest.mark.parametrize(
    ("dialect", "with_files"),
    [("postgresql", True), ("postgresql", False), ("opengauss", True)],
)
def test_bootstrap_asyncpg_tls_environment(
    bootstrap_cli, monkeypatch, capsys, tmp_path, dialect, with_files
):
    files = [tmp_path / name for name in ("ca", "cert", "key")]
    for name, path in zip(("PGSSLROOTCERT", "PGSSLCERT", "PGSSLKEY"), files, strict=True):
        if with_files:
            monkeypatch.setenv(name, str(path))
        else:
            monkeypatch.delenv(name, raising=False)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    create = Mock(return_value=context)
    load = Mock()
    monkeypatch.setattr(ssl, "create_default_context", create)
    monkeypatch.setattr(context, "load_cert_chain", load)
    _, options = _bootstrap_engine_options(
        bootstrap_cli, monkeypatch, capsys, dialect, "ssl=verify-full"
    )
    create.assert_called_once_with(cafile=files[0] if with_files else None)
    if with_files:
        load.assert_called_once_with(*files[1:])
    else:
        load.assert_not_called()
    assert options["ssl"] is context


def test_bootstrap_mysql_uses_paired_tls_files(bootstrap_cli, monkeypatch, capsys, tmp_path):
    files = [tmp_path / name for name in ("ca", "cert", "key")]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    create = Mock(return_value=context)
    load = Mock()
    monkeypatch.setattr(ssl, "create_default_context", create)
    monkeypatch.setattr(context, "load_cert_chain", load)
    query = urlencode(dict(zip(("ssl_ca", "ssl_cert", "ssl_key"), files, strict=True)))
    url, options = _bootstrap_engine_options(bootstrap_cli, monkeypatch, capsys, "mysql", query)
    assert not url.query
    create.assert_called_once_with(cafile=files[0])
    load.assert_called_once_with(*files[1:])
    assert options["ssl"] is context
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize(
    ("dialect", "query"),
    [
        ("mysql", "charset=utf8mb4&charset=utf8"),
        ("mysql", "ssl_ca=&ssl_check_hostname=true"),
        ("mysql", "ssl_check_hostname=false"),
        ("mysql", "ssl_check_hostname=0"),
        ("mysql", "ssl_check_hostname=private-marker"),
        ("mysql", "ssl_ca=relative"),
        ("mysql", "ssl_cert=relative"),
        ("mysql", "ssl_capath=unsupported"),
        ("mysql", "ssl_cipher=unsupported"),
        ("mysql", "connect_timeout=0"),
        ("mysql", "ssl_check_hostname=true&ssl_check_hostname=false"),
        ("mysql", "ssl_ca="),
        ("tidb", "connect_timeout=nan"),
        ("oceanbase", "connect_timeout=bad"),
        ("postgresql", "timeout=1&timeout=3"),
        ("postgresql", "timeout=&timeout=3"),
        ("postgresql", "timeout=inf"),
        ("postgresql", "command_timeout=-1"),
        ("postgresql", "ssl=disable"),
        ("opengauss", "ssl=prefer"),
        ("kingbase", "ssl=require"),
        ("postgresql", "ssl=verify-ca"),
        ("dm", "login_timeout=0"),
        ("dm", "ssl_path=unsupported"),
    ],
)
def test_bootstrap_rejects_invalid_options_before_reading_credentials(
    bootstrap_cli, bootstrap_input, monkeypatch, capsys, dialect, query
):
    driver = PREPARE.Prepare.DIALECT_DRIVER_NAMES[dialect]
    monkeypatch.setenv(
        "DUSHAN_BOOTSTRAP_DB_URL", f"{driver}://u:private-marker@db:1234/example?{query}"
    )
    bootstrap_cli[2] = dialect
    factory = Mock(side_effect=AssertionError("invalid options reached engine"))
    monkeypatch.setattr(PREPARE.Prepare, "_create_bootstrap_engine", factory)
    monkeypatch.setattr(ssl, "create_default_context", Mock(side_effect=AssertionError))
    assert PREPARE.Prepare.main(bootstrap_cli) == 1
    captured = capsys.readouterr()
    assert "BOOTSTRAP_INVALID_DB_URL" in captured.err
    assert "outcome=not_executed retryable=false" in captured.err
    assert not captured.out
    assert "private-marker" not in captured.err and "Traceback" not in captured.err
    bootstrap_input.read_text.assert_not_called()
    factory.assert_not_called()


def test_bootstrap_rejects_unreadable_tls_files_without_echo(
    bootstrap_cli, bootstrap_input, monkeypatch, capsys, tmp_path
):
    query = urlencode({"ssl_ca": tmp_path / "private-marker"})
    monkeypatch.setenv("DUSHAN_BOOTSTRAP_DB_URL", f"mysql+aiomysql://u:p@db:1234/example?{query}")
    create = Mock(side_effect=OSError("private-marker"))
    monkeypatch.setattr(ssl, "create_default_context", create)
    factory = Mock(side_effect=AssertionError("invalid options reached engine"))
    monkeypatch.setattr(PREPARE.Prepare, "_create_bootstrap_engine", factory)
    assert PREPARE.Prepare.main(bootstrap_cli) == 1
    captured = capsys.readouterr()
    assert "BOOTSTRAP_INVALID_DB_URL" in captured.err
    assert not captured.out
    assert "private-marker" not in captured.err and "Traceback" not in captured.err
    create.assert_called_once()
    bootstrap_input.read_text.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        ("url", "BOOTSTRAP_INVALID_DB_URL"),
        ("port", "BOOTSTRAP_INVALID_DB_URL"),
        ("override", "BOOTSTRAP_INVALID_DB_URL"),
        ("read", "BOOTSTRAP_INVALID_CREDENTIALS"),
        ("decode", "BOOTSTRAP_INVALID_CREDENTIALS"),
        ("secret", "BOOTSTRAP_INVALID_CREDENTIALS"),
        ("engine", "BOOTSTRAP_CONNECTION_FAILED"),
        ("connect", "BOOTSTRAP_CONNECTION_FAILED"),
        ("dispose", "BOOTSTRAP_CONNECTION_FAILED"),
    ],
)
def test_bootstrap_cli_rejects_bad_input_without_echo(
    bootstrap_cli, bootstrap_input, failure, code, capsys, monkeypatch
):
    marker = "private-marker"
    connection_error = RuntimeError(f"mysql+aiomysql://u:{marker}@db:3306/example")
    engine = SimpleNamespace(connect=AsyncMock(side_effect=connection_error), dispose=AsyncMock())
    factory = Mock(return_value=engine)
    monkeypatch.setattr(PREPARE.Prepare, "_create_bootstrap_engine", factory)
    if failure == "url":
        monkeypatch.setenv("DUSHAN_BOOTSTRAP_DB_URL", f"mysql+aiomysql://u:p@db:{marker}/db")
    elif failure == "override":
        monkeypatch.setenv(
            "DUSHAN_BOOTSTRAP_DB_URL", f"mysql+aiomysql://u:p@db:3306/db?host={marker}"
        )
    elif failure == "port":
        monkeypatch.delenv("DUSHAN_BOOTSTRAP_DB_URL")
        for field, value in zip(
            ("HOST", "PORT", "USER", "PASSWORD", "NAME"),
            ("db", marker, "u", "p", "example"),
            strict=True,
        ):
            monkeypatch.setenv(f"DUSHAN_BOOTSTRAP_DB_{field}", value)
    elif failure == "read":
        bootstrap_input.read_text.side_effect = OSError(marker)
    elif failure == "decode":
        bootstrap_input.read_text.return_value = marker
    elif failure == "dispose":
        engine.dispose.side_effect = RuntimeError(marker)
    elif failure == "secret":
        bad = json.loads(bootstrap_input.read_text.return_value)
        bad["oauth2-default-secret"] = marker
        bootstrap_input.read_text.return_value = json.dumps(bad)
    elif failure == "engine":
        factory.side_effect = connection_error
    assert PREPARE.Prepare.main(bootstrap_cli) == 1
    output = capsys.readouterr()
    assert not output.out
    assert code in output.err and "outcome=not_executed" in output.err
    assert marker not in output.err and "Traceback" not in output.err
    if failure in ("connect", "dispose"):
        engine.dispose.assert_awaited_once()
        assert ("cleanup_failed=true" in output.err) == (failure == "dispose")
    elif failure != "engine":
        factory.assert_not_called()


@pytest.mark.parametrize(
    ("mode", "server_mode"),
    [(True, 1), (None, 0), (0, 0), ("false", 0), (False, 1), (False, None)],
)
def test_bootstrap_cli_requires_verified_transaction_before_lock_or_update(
    bootstrap_cli, mode, server_mode, capsys, monkeypatch
):
    dbapi = SimpleNamespace(get_autocommit=lambda: mode)
    conn = SimpleNamespace(
        get_raw_connection=AsyncMock(return_value=SimpleNamespace(dbapi_connection=dbapi)),
        begin=AsyncMock(),
        exec_driver_sql=AsyncMock(return_value=SimpleNamespace(scalar_one=lambda: server_mode)),
        rollback=AsyncMock(),
        close=AsyncMock(),
    )
    engine = SimpleNamespace(connect=AsyncMock(return_value=conn), dispose=AsyncMock())
    monkeypatch.setattr(PREPARE.Prepare, "_create_bootstrap_engine", lambda *_: engine)
    assert PREPARE.Prepare.main(bootstrap_cli) == 1
    captured = capsys.readouterr()
    assert "BOOTSTRAP_TX_MODE_" in captured.err
    assert "outcome=not_executed retryable=false" in captured.err
    assert all(
        call.args[0] == "SELECT @@autocommit" for call in conn.exec_driver_sql.await_args_list
    )
    conn.close.assert_awaited_once()
    engine.dispose.assert_awaited_once()


@pytest.mark.parametrize(
    ("mode", "error_code"),
    [
        (0, None),
        (1, PREPARE.BootstrapErrorCode.TX_MODE_UNSUPPORTED),
        (2, PREPARE.BootstrapErrorCode.TX_MODE_UNKNOWN),
        (0.0, PREPARE.BootstrapErrorCode.TX_MODE_UNKNOWN),
        (True, PREPARE.BootstrapErrorCode.TX_MODE_UNSUPPORTED),
    ],
)
async def test_dm_bootstrap_checks_autocommit_before_begin(mode, error_code):
    dbapi = SimpleNamespace(autocommit=mode)
    conn = SimpleNamespace(
        get_raw_connection=AsyncMock(return_value=SimpleNamespace(dbapi_connection=dbapi)),
        begin=AsyncMock(),
    )
    bridge = PREPARE._AsyncBootstrapConnectionBridge(conn, asyncio.get_running_loop())
    if error_code is None:
        assert await asyncio.to_thread(bridge.begin, "dm") is False
        conn.begin.assert_awaited_once()
    else:
        with pytest.raises(PREPARE.BootstrapPreCommitError) as exc:
            await asyncio.to_thread(bridge.begin, "dm")
        assert exc.value.code == error_code
        assert exc.value.outcome == PREPARE.BootstrapOutcome.NOT_EXECUTED
        conn.begin.assert_not_awaited()


def test_mysql_script_uses_batch_local_routines_and_cleans_before_failure():
    prepare = PREPARE.Prepare
    password_hash = "$2b$12$" + "A" * 21 + "." + "B" * 31
    names = []
    for _ in range(2):
        default = prepare.generate_client_secret()
        member = prepare.generate_client_secret()
        script = prepare.render_bootstrap_sql(
            "mysql",
            admin_password_hash=password_hash,
            default_client_secret=default,
            member_client_secret=member,
            origin="https://site.example",
        )
        before, call = script.split("CALL ")
        name = re.search(r"CREATE PROCEDURE (\w+)\(", before).group(1)
        assert name not in names and len(name) <= 64
        names.append(name)
        assert "DROP PROCEDURE" not in before and "IF NOT EXISTS" not in before
        assert "SQL SECURITY INVOKER" in before
        assert all(value not in before for value in (password_hash, default, member))
        assert call.startswith(f"{name}('{password_hash}', '{default}', '{member}', @")
        assert script.count("DROP PROCEDURE") == 1
        assert (
            before.index("IF v_committing THEN")
            < before.index("RESIGNAL;")
            < before.index("ROLLBACK;")
        )
        assert before.index("ROLLBACK;") < before.index("SET p_committed = 0;")
        assert (
            before.index("SET v_committing = TRUE;")
            < before.index("COMMIT;")
            < before.index("SET p_committed = 1;")
        )
        assert "CHECK (committed = 1)" in before
        assert call.index(f"DROP PROCEDURE {name};") < call.index("INSERT INTO ")


@pytest.fixture
def bootstrap_database(allowed_temp_root):
    allowed_temp_root.mkdir()
    db_file = allowed_temp_root / "cli_bootstrap.sqlite3"
    seed_conn = sqlite3.connect(db_file)
    try:
        seed_conn.executescript(
            """
            CREATE TABLE system_users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL,
                password TEXT NOT NULL,
                status INTEGER NOT NULL,
                must_change_password INTEGER NOT NULL DEFAULT 0,
                avatar TEXT,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE system_oauth2_client (
                id INTEGER PRIMARY KEY,
                client_id TEXT NOT NULL UNIQUE,
                secret TEXT NOT NULL,
                logo TEXT NOT NULL,
                status INTEGER NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE infra_file_config (
                id INTEGER PRIMARY KEY,
                storage INTEGER NOT NULL,
                config TEXT NOT NULL,
                deleted INTEGER NOT NULL DEFAULT 0
            );
            INSERT INTO system_users VALUES (10100000010001, 'admin', '!UNINITIALIZED!', 0, 1, NULL, 0);
            INSERT INTO system_users VALUES (10100000010002, 'dushan', '!UNINITIALIZED!', 0, 1, NULL, 0);
            INSERT INTO system_users VALUES (10100000010003, 'jingli', '!UNINITIALIZED!', 0, 1, NULL, 0);
            INSERT INTO system_users VALUES (10100000010004, 'demo', '!UNINITIALIZED!', 0, 1, NULL, 0);
            INSERT INTO system_oauth2_client VALUES (10100000080001, 'default', '!UNINITIALIZED!', 'https://localhost/favicon.ico', 0, 0);
            INSERT INTO system_oauth2_client VALUES (10400000010001, 'member', '!UNINITIALIZED!', 'https://localhost/favicon.ico', 0, 0);
            INSERT INTO infra_file_config VALUES (10300000040001, 1, '{"domain":"http://localhost:48080"}', 0);
            """
        )
        seed_conn.commit()
        before = list(seed_conn.iterdump())
    finally:
        seed_conn.close()
    return db_file, before


@pytest.mark.parametrize(
    ("client", "suffix"),
    [("default", ""), ("default", "%s"), ("member", "%s"), ("default", "%%"), ("member", "%%")],
)
def test_bootstrap_mysql_preserves_client_secret_bytes(
    bootstrap_database, bootstrap_input, bootstrap_cli, monkeypatch, capsys, client, suffix
):
    """让真实方言和驱动完成格式化，把发往 MySQL 的字节交给离线种子库。"""
    import aiomysql
    from sqlalchemy.ext.asyncio import create_async_engine

    credentials = json.loads(bootstrap_input.read_text.return_value)
    credentials[f"oauth2-{client}-secret"] += suffix
    bootstrap_input.read_text.return_value = json.dumps(credentials)
    db_file, _ = bootstrap_database
    db = sqlite3.connect(db_file)
    packets = []

    async def offline_connection():
        driver = aiomysql.Connection(user="synthetic", charset="utf8mb4")
        driver.server_status = 0
        driver.character_set_name = lambda: None
        driver.cursor = lambda cursor_type: cursor_type(driver)
        driver.commit = AsyncMock(side_effect=db.commit)
        driver.rollback = AsyncMock(side_effect=db.rollback)

        async def send(_command, packet):
            sql = packet.decode("utf-8")
            if sql.startswith("UPDATE "):
                packets.append(packet)
            if sql == "SELECT @@autocommit":
                sql = "SELECT 0"
            cursor = db.execute(sql.removesuffix(" FOR UPDATE"))
            driver._result = SimpleNamespace(
                description=cursor.description,
                affected_rows=cursor.rowcount,
                rows=cursor.fetchall(),
                insert_id=None,
                warning_count=0,
                has_next=False,
            )

        driver._execute_command = send
        driver._read_query_result = AsyncMock()
        return driver

    def engine_for_test(_dialect, url):
        engine = create_async_engine(url, async_creator=offline_connection, hide_parameters=True)
        engine.dialect.initialize = Mock()
        return engine

    monkeypatch.setattr(PREPARE.Prepare, "_create_bootstrap_engine", engine_for_test)
    try:
        rc = PREPARE.Prepare.main(bootstrap_cli)
    finally:
        db.close()
    captured = capsys.readouterr()
    assert all(
        credentials[key] not in captured.out + captured.err
        for key in ("oauth2-default-secret", "oauth2-member-secret")
    )
    assert "Traceback" not in captured.err
    assert rc == 0 and "BOOTSTRAP_COMMITTED" in captured.out
    assert len(packets) == 4
    expected = {
        key: credentials[f"oauth2-{key}-secret"].encode("utf-8") for key in ("default", "member")
    }
    assert all(
        b"SET secret='" + expected[key] + b"'" in packet
        for key, packet in zip(("default", "member"), packets[1:3], strict=True)
    )
    verify = sqlite3.connect(db_file)
    try:
        persisted = dict(
            verify.execute(
                "SELECT client_id, CAST(secret AS BLOB) FROM system_oauth2_client WHERE status=1"
            )
        )
        matches = persisted == expected
        assert matches
    finally:
        verify.close()


def test_bootstrap_reports_not_committed_only_on_ended_local_transaction(
    bootstrap_database,
):
    class RolledBackConnection(sqlite3.Connection):
        def commit(self):
            self.rollback()
            raise TimeoutError("private-marker")

    db_file, before = bootstrap_database
    conn = sqlite3.connect(db_file, factory=RolledBackConnection)
    try:
        with pytest.raises(PREPARE.BootstrapCommitOutcomeError) as exc:
            PREPARE.Prepare.apply_bootstrap(
                conn,
                dialect="mysql",
                admin_password_hash="$2b$12$" + "A" * 21 + "." + "B" * 31,
                default_client_secret=PREPARE.Prepare.generate_client_secret(),
                member_client_secret=PREPARE.Prepare.generate_client_secret(),
                origin="https://site.example",
            )
        assert exc.value.code == PREPARE.BootstrapErrorCode.COMMIT_NOT_APPLIED
        assert exc.value.outcome == PREPARE.BootstrapOutcome.NOT_COMMITTED
        assert not exc.value.retryable
        assert not conn.in_transaction and list(conn.iterdump()) == before
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        (None, "BOOTSTRAP_COMMITTED"),
        (1, "BOOTSTRAP_PRE_COMMIT_FAILED"),
        (2, "BOOTSTRAP_PRE_COMMIT_FAILED"),
        (3, "BOOTSTRAP_PRE_COMMIT_FAILED"),
        (4, "BOOTSTRAP_PRE_COMMIT_FAILED"),
        ("disconnect", "BOOTSTRAP_ROLLBACK_FAILED"),
        ("delayed", "BOOTSTRAP_COMMIT_OUTCOME_UNKNOWN"),
        ("rolled_back", "BOOTSTRAP_COMMIT_OUTCOME_UNKNOWN"),
        ("timeout", "BOOTSTRAP_COMMIT_OUTCOME_UNKNOWN"),
        ("committed", "BOOTSTRAP_COMMIT_CONFIRMED_AFTER_ERROR"),
        ("cleanup", "BOOTSTRAP_POST_COMMIT_CLEANUP_FAILED"),
    ],
)
def test_bootstrap_cli_checks_server_transaction_and_commit_outcome(
    bootstrap_database, bootstrap_cli, fault, expected, monkeypatch, capsys
):
    from sqlalchemy.ext.asyncio import create_async_engine

    db_file, before = bootstrap_database
    executed_sql: list[str] = []
    readback_sql: list[str] = []

    class _ForUpdateStrippingConn:
        dialect = SimpleNamespace(name="mysql")

        def __init__(self, inner, readback):
            self._inner = inner
            self._readback = readback
            self._updates = 0

        @property
        def invalidated(self):
            return self._inner.invalidated

        def in_transaction(self):
            return self._inner.in_transaction()

        async def get_raw_connection(self):
            return SimpleNamespace(dbapi_connection=SimpleNamespace(get_autocommit=lambda: False))

        async def begin(self):
            await self._inner.begin()
            await self._inner.exec_driver_sql("BEGIN")

        async def exec_driver_sql(self, statement: str, *, execution_options):
            executed_sql.append(statement)
            if statement == "SELECT @@autocommit":
                return await self._inner.exec_driver_sql(
                    "SELECT 0", execution_options=execution_options
                )
            if self._readback:
                readback_sql.append(statement)
                if fault == "timeout":
                    raise TimeoutError("private-marker")
            adapted = (
                statement[: -len(" FOR UPDATE")] if statement.endswith(" FOR UPDATE") else statement
            )
            result = await self._inner.exec_driver_sql(adapted, execution_options=execution_options)
            if statement.startswith("UPDATE "):
                self._updates += 1
                if fault == "disconnect":
                    await self._inner.invalidate()
                    raise ConnectionError("private-marker")
                if self._updates == fault:
                    raise RuntimeError("private-marker")
            return result

        async def commit(self):
            if fault == "rolled_back":
                await self._inner.rollback()
                raise TimeoutError("private-marker")
            if fault in ("delayed", "timeout"):
                raise TimeoutError("private-marker")
            await self._inner.commit()
            if fault == "committed":
                raise TimeoutError("private-marker")

        async def rollback(self):
            await self._inner.rollback()

        async def close(self):
            if fault == "delayed" and not self._readback:
                # 独立回读连接已读完旧快照，此时原事务才落库。
                await self._inner.commit()
            await self._inner.close()
            if fault == "cleanup":
                raise RuntimeError("private-marker")

    class _SqliteBackedTestEngine:
        def __init__(self, inner):
            self._inner = inner
            self.opens = 0

        async def connect(self):
            self.opens += 1
            return _ForUpdateStrippingConn(await self._inner.connect(), self.opens > 1)

        async def dispose(self):
            await self._inner.dispose()

    monkeypatch.setattr(
        PREPARE.Prepare,
        "_create_bootstrap_engine",
        staticmethod(
            lambda _dialect, _url: _SqliteBackedTestEngine(
                create_async_engine(f"sqlite+aiosqlite:///{db_file.as_posix()}")
            )
        ),
    )
    rc = PREPARE.Prepare.main(bootstrap_cli)
    captured = capsys.readouterr()
    assert rc == (0 if fault is None else 1)
    assert expected in captured.out + captured.err
    assert "private-marker" not in captured.out + captured.err
    assert "Traceback" not in captured.err
    assert any("FOR UPDATE" in sql for sql in executed_sql)
    if fault in ("delayed", "rolled_back", "committed"):
        assert len(readback_sql) == 3
    if fault == "timeout":
        assert len(readback_sql) == 1
    if fault in ("delayed", "rolled_back", "timeout", "disconnect"):
        assert "outcome=unknown retryable=false" in captured.err
    elif isinstance(fault, int):
        assert "outcome=rolled_back retryable=true" in captured.err
    elif fault is not None:
        assert "outcome=committed retryable=false" in captured.err
    verify = sqlite3.connect(db_file)
    try:
        if isinstance(fault, int) or fault in ("timeout", "rolled_back", "disconnect"):
            assert list(verify.iterdump()) == before
        else:
            assert verify.execute("SELECT SUM(status) FROM system_oauth2_client").fetchone() == (2,)
            assert verify.execute("SELECT SUM(status) FROM system_users").fetchone() == (1,)
    finally:
        verify.close()
    if fault == "cleanup":
        assert "cleanup_failed=true" in captured.err
    if fault is None:
        assert PREPARE.Prepare.main(bootstrap_cli) == 1
        assert "BOOTSTRAP_STATE_CONFLICT" in capsys.readouterr().err


def test_gateway_prepare_keeps_authority_and_subscriber_separate(allowed_temp_root, monkeypatch):
    out = allowed_temp_root / "gateway"
    for invalid in ("", "auto", "gateway,direct"):
        monkeypatch.setenv("NATIVE_IM_WS_MODE", invalid)
        with pytest.raises(ValueError, match="NATIVE_IM_WS_MODE"):
            PREPARE.Prepare.prepare(out, "https://admin.example.com")
        assert not out.exists()
    monkeypatch.setenv("NATIVE_IM_WS_MODE", "gateway")
    with pytest.raises(ValueError, match="HTTPS"):
        PREPARE.Prepare.prepare(out, "http://localhost:18080")
    PREPARE.Prepare.prepare(out, "https://admin.example.com")
    secrets = out / "secrets"
    values = [(secrets / name).read_text() for name in ("im-token", "im-signing", "im-redis")]
    assert len(set(values)) == 3 and all(len(value) >= 32 for value in values)
    assert (secrets / "redis-password").read_text() not in values
    redis = (out / "redis.conf").read_text()
    assert "&dushan-ai-native:im:down:v1 +hello +subscribe +ping" in redis
    assert values[2] in redis and values[0] not in redis and values[1] not in redis
    config = yaml.safe_load((out / "application/application.yaml").read_text(encoding="utf-8"))
    assert config["config"]["models"]["im"] == {}
