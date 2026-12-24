from collections.abc import Mapping
from typing import Any

from framework.common.exception import ServiceException
from module_infra.controller.admin.cache.vo.monitor.command_stat_vo import CommandStatVO
from module_infra.controller.admin.cache.vo.monitor.monitor_resp_vo import MonitorRespVO
from module_infra.definitions.constants.error_code_constants import ErrorCodeConstants


class CacheConvert:
    @staticmethod
    def _require_stat_int(command_name: str, stats_data: Mapping[str, Any], metric: str) -> int:
        if metric not in stats_data:
            raise ServiceException(
                ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR,
                command_name,
                metric,
                msg="Redis 命令统计项 {} 缺少必要指标 {}",
                message_key="infra.cache.metric_missing",
            )
        raw = stats_data[metric]
        if isinstance(raw, bool):
            raise ServiceException(
                ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR,
                command_name,
                metric,
                msg="Redis 命令统计项 {} 的指标 {} 无效",
                message_key="infra.cache.metric_invalid",
            )
        if isinstance(raw, int):
            value = raw
        elif isinstance(raw, str) and raw.strip():
            try:
                value = int(raw)
            except ValueError as error:
                raise ServiceException(
                    ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR,
                    command_name,
                    metric,
                    msg="Redis 命令统计项 {} 的指标 {} 无效",
                    message_key="infra.cache.metric_invalid",
                    cause=error,
                ) from error
        else:
            raise ServiceException(
                ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR,
                command_name,
                metric,
                msg="Redis 命令统计项 {} 的指标 {} 无效",
                message_key="infra.cache.metric_invalid",
            )
        if value < 0:
            raise ServiceException(
                ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR,
                command_name,
                metric,
                msg="Redis 命令统计项 {} 的指标 {} 无效",
                message_key="infra.cache.metric_invalid",
            )
        return value

    @staticmethod
    def build_monitor_info(
        info: dict[str, Any], db_size: int, command_stats_parsed: dict[str, dict[str, Any]]
    ) -> MonitorRespVO:
        """使用解析后的数据构建 MonitorRespVO 对象"""
        command_stats_list: list[CommandStatVO] = []
        for command, stats_data in command_stats_parsed.items():
            command_name = command.removeprefix("cmdstat_")
            if not isinstance(stats_data, Mapping):
                raise ServiceException(
                    ErrorCodeConstants.CACHE_GET_MONITOR_INFO_ERROR,
                    command_name,
                    msg="Redis 命令统计项 {} 格式无效",
                    message_key="infra.cache.stats_invalid",
                )
            command_stats_list.append(
                CommandStatVO(
                    command=command_name,
                    calls=CacheConvert._require_stat_int(command_name, stats_data, "calls"),
                    usec=CacheConvert._require_stat_int(command_name, stats_data, "usec"),
                )
            )
        return MonitorRespVO(info=info, db_size=db_size, command_stats=command_stats_list)
