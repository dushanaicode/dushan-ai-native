import math
from decimal import Decimal

from sqlalchemy import text

from framework.starter_database.connection.engine_entry import EngineEntry


class ReplicationStatus:
    """按具体方言读取复制状态；不支持或权限不足会明确报告。"""

    @staticmethod
    def _parse_lag(value) -> tuple[float | None, bool]:
        if value is None or isinstance(value, bool):
            return None, False
        if not isinstance(value, (int, float, Decimal)):
            raise ValueError(f"复制延迟类型无效：{type(value).__name__}")
        lag = float(value)
        if not math.isfinite(lag):
            return None, False
        return lag, lag >= 0.0

    @staticmethod
    async def read(entry: EngineEntry) -> dict:
        async with entry.engine.connect() as connection:
            match entry.engine.dialect.name:
                case "mysql":
                    rows = (await connection.execute(text("SHOW REPLICA STATUS"))).mappings().all()
                    if len(rows) != 1:
                        raise ValueError("MySQL 副本检查要求一个已配置的复制通道")
                    row = rows[0]
                    lag, lag_valid = ReplicationStatus._parse_lag(row["Seconds_Behind_Source"])
                    return {
                        "lag_seconds": lag,
                        "running": row["Replica_IO_Running"] == "Yes"
                        and row["Replica_SQL_Running"] == "Yes"
                        and lag_valid,
                    }
                case "postgresql":
                    row = (
                        (
                            await connection.execute(
                                text(
                                    "SELECT pg_is_in_recovery() AS recovering, "
                                    "pg_is_wal_replay_paused() AS replay_paused, "
                                    "EXISTS (SELECT 1 FROM pg_stat_wal_receiver WHERE status = 'streaming') AS receiver_streaming, "
                                    "pg_last_wal_receive_lsn() AS receive_lsn, "
                                    "pg_last_wal_replay_lsn() AS replay_lsn, "
                                    "EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - pg_last_xact_replay_timestamp())) AS replay_lag"
                                )
                            )
                        )
                        .mappings()
                        .one()
                    )
                    recovering = row["recovering"] is True
                    replay_paused = row["replay_paused"] is True
                    receiver_streaming = row["receiver_streaming"] is True
                    receive_lsn = row["receive_lsn"]
                    replay_lsn = row["replay_lsn"]
                    lag, lag_valid = ReplicationStatus._parse_lag(row["replay_lag"])
                    if (
                        not recovering
                        or replay_paused
                        or not receiver_streaming
                        or receive_lsn is None
                        or replay_lsn is None
                        or not lag_valid
                    ):
                        return {
                            "lag_seconds": lag,
                            "running": False,
                            "receiver_streaming": receiver_streaming,
                        }
                    return {
                        "lag_seconds": 0.0 if receive_lsn == replay_lsn else lag,
                        "running": True,
                        "receiver_streaming": receiver_streaming,
                    }
                case _:
                    raise ValueError(f"复制状态尚未适配方言：{entry.engine.dialect.name}")
