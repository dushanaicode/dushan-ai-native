from framework.common.enums import BaseEnum


class DataSourceDbTypeEnum(BaseEnum):
    """数据库类型枚举"""

    # 开源数据库
    POSTGRESQL = ("postgresql", "PostgreSQL")
    MYSQL = ("mysql", "MySQL/MariaDB")
    SQLITE = ("sqlite", "SQLite")

    # 商业数据库
    ORACLE = ("oracle", "Oracle")
    MSSQL = ("mssql", "Microsoft SQL Server")

    # 国产数据库（兼容 PostgreSQL 协议，原生异步支持）
    KINGBASE = ("kingbase", "人大金仓 (KingbaseES)")
    HIGHGO = ("highgo", "瀚高数据库 (HighGo DB)")
    GAUSSDB = ("gaussdb", "华为 GaussDB")

    @classmethod
    def get_all_options(cls):
        """获取所有数据库类型选项"""
        return [(item.value, item.label) for item in cls]

    @classmethod
    def get_rdbms_types(cls):
        """获取RDBMS数据库类型"""
        rdbms_types = [
            cls.ORACLE,
            cls.MSSQL,
            cls.POSTGRESQL,
            cls.MYSQL,
            cls.SQLITE,
            cls.KINGBASE,
            cls.HIGHGO,
            cls.GAUSSDB,
        ]
        return [item.value for item in rdbms_types]

    @classmethod
    def is_file_database(cls, db_type: str) -> bool:
        """判断是否为文件数据库"""
        return db_type == cls.SQLITE.value

    @classmethod
    def needs_port(cls, db_type: str) -> bool:
        """判断是否需要端口"""
        return db_type != cls.SQLITE.value

    @classmethod
    def get_default_port(cls, db_type: str) -> int:
        """获取数据库默认端口"""
        port_mapping = {
            cls.MYSQL.value: 3306,
            cls.POSTGRESQL.value: 5432,
            cls.ORACLE.value: 1521,
            cls.MSSQL.value: 1433,
            cls.SQLITE.value: 0,
            cls.KINGBASE.value: 54321,
            cls.HIGHGO.value: 5866,
            cls.GAUSSDB.value: 5432,
        }
        return port_mapping[db_type]
