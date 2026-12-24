import pytest

from fixtures.config_factory import ConfigFactory
from framework.starter_database.config.database_settings import DatabaseSettings
from framework.starter_database.connection.data_source_registry import DataSourceRegistry


def _registry_settings(tmp_path, *, replication_check_enabled: bool = False) -> DatabaseSettings:
    values = ConfigFactory.values()["config"]["models"]["database"]
    values.update(
        enabled=True,
        health_check_enabled=False,
        replication_check_enabled=replication_check_enabled,
        slow_query_enabled=False,
        sources=[
            dict(
                name="primary",
                url=f"sqlite+aiosqlite:///{(tmp_path / 'primary.sqlite').as_posix()}",
                role="primary",
                weight=100,
                pool=None,
                tls=None,
            ),
            dict(
                name="replica",
                url=f"sqlite+aiosqlite:///{(tmp_path / 'replica.sqlite').as_posix()}",
                role="replica",
                weight=100,
                pool=None,
                tls=None,
            ),
        ],
    )
    return DatabaseSettings.model_validate(values)


async def test_missing_connectivity_state_fails_fast_instead_of_false(tmp_path):
    registry = DataSourceRegistry(_registry_settings(tmp_path))
    await registry.open()
    try:
        entry = registry.entries["primary"]
        del registry._connectivity[entry]
        with pytest.raises(RuntimeError, match="连接状态"):
            registry._update_health(entry)
        with pytest.raises(RuntimeError, match="连接状态"):
            registry.metrics()
    finally:
        registry._connectivity[entry] = True
        await registry.close()


async def test_pending_replication_health_remains_conservative_without_error(tmp_path):
    registry = DataSourceRegistry(_registry_settings(tmp_path, replication_check_enabled=True))
    await registry.open()
    try:
        snapshot = registry.metrics()["pools"]["replica"]
        assert snapshot["connected"] is True
        assert snapshot["replication_healthy"] is None
        assert snapshot["healthy"] is False
    finally:
        await registry.close()
