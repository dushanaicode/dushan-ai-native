from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from framework.common.exception import ConfigurationException
from framework.starter_database.public import (
    ConnectionFactory,
    DatabaseSettings,
    DataSourceSettings,
)
from framework.starter_di.public import (
    Inject,
    util,
)


@util
class DataSourceUtils:
    DB_TYPE_DRIVERS: dict[str, str] = {
        "mysql": "mysql+aiomysql",
        "tidb": "mysql+aiomysql",
        "postgresql": "postgresql+asyncpg",
        "dm": "dm+dushan_async",
        "opengauss": "opengauss+asyncpg",
        "kingbase": "kingbase+asyncpg",
        "oceanbase": "oceanbase+aiomysql",
    }
    ALLOWED_DRIVERS: frozenset[str] = frozenset(DB_TYPE_DRIVERS.values())

    settings: DatabaseSettings = Inject()

    @classmethod
    def validate_db_type(cls, db_type: str) -> str:
        """校验动态数据源类型在受支持的异步数据库清单内。"""
        if not isinstance(db_type, str) or not db_type.strip():
            raise ConfigurationException(
                msg="数据库类型不能为空",
                message_key="validation.infra.data_source.db_type_required",
            )
        normalized = db_type.strip().lower()
        if normalized not in cls.DB_TYPE_DRIVERS:
            raise ConfigurationException(
                msg="不支持的数据库类型", message_key="validation.infra.data_source.db_type_invalid"
            )
        return normalized

    @classmethod
    def validate_url(cls, url: str) -> str:
        """校验动态数据源 URL 仅允许白名单内的异步数据库驱动，报错不泄露原始连接串。"""
        try:
            parsed = make_url(url)
        except (ArgumentError, TypeError):
            raise ConfigurationException(
                msg="数据源连接 URL 格式无效",
                message_key="validation.infra.data_source.url_invalid",
            ) from None
        if not parsed.drivername:
            raise ConfigurationException(
                msg="数据源连接 URL 缺少数据库驱动协议",
                message_key="validation.infra.data_source.driver_missing",
            )
        drivername = parsed.drivername.lower()
        raw_backend = parsed.get_backend_name()
        if not raw_backend:
            raise ConfigurationException(
                msg="数据源连接 URL 缺少数据库方言标识",
                message_key="validation.infra.data_source.dialect_missing",
            )
        backend = raw_backend.lower()
        if "+" not in drivername or backend == "sqlite" or drivername not in cls.ALLOWED_DRIVERS:
            raise ConfigurationException(
                msg="不支持的数据库驱动，仅允许白名单内的异步数据库驱动",
                message_key="validation.infra.data_source.driver_unsupported",
            )
        return url

    @classmethod
    def validate_url_for_db_type(cls, url: str, db_type: str) -> str:
        """校验动态数据源 URL 驱动与声明的数据库类型一致。"""
        cls.validate_url(url)
        normalized_type = cls.validate_db_type(db_type)
        drivername = make_url(url).drivername.lower()
        if drivername != cls.DB_TYPE_DRIVERS[normalized_type]:
            raise ConfigurationException(
                msg="数据源连接 URL 驱动与所选数据库类型不匹配",
                message_key="validation.infra.data_source.driver_mismatch",
            )
        return url

    async def test_connection(self, config) -> None:
        """探测临时数据源；保留技术异常，由服务层决定业务结果。"""
        self.validate_url(config.url)
        source = DataSourceSettings(
            name="connection_test",
            url=config.url,
            role="named",
            weight=100,
            pool=None,
            tls=None,
        )
        async with ConnectionFactory.temporary_engine(source, self.settings) as engine:
            await ConnectionFactory.probe(engine)
