import type { InfraRedisMonitorApi } from '#/api/infra/redis-monitor';

import { $t } from '#/locales';

export const REDIS_MONITOR_REFRESH_INTERVAL = 10_000;

export interface InfoItem {
  icon: string;
  label: string;
  value: string;
}

export interface MemoryMetricItem {
  label: string;
  value: string;
}

export interface MemoryChartItem {
  name: string;
  value: number;
}

export interface CommandChartItem {
  name: string;
  value: number;
}

export interface CommandRow {
  calls: number;
  command: string;
  usec: number;
}

export interface RedisMonitorData {
  commandStats: InfraRedisMonitorApi.CommandStat[];
  dbSize: number;
  info: InfraRedisMonitorApi.MonitorRespVO['info'];
}

const FINITE_NUMBER_TEXT_RE = /^-?\d+(?:\.\d+)?$/;

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function assertRedisMonitorPayload(
  data: unknown,
): asserts data is InfraRedisMonitorApi.MonitorRespVO {
  if (!isPlainRecord(data)) {
    throw new Error($t('page.infra.redisMonitor.invalidResponse'));
  }
  if (
    !Array.isArray(data.commandStats) ||
    typeof data.dbSize !== 'number' ||
    !Number.isFinite(data.dbSize) ||
    !isPlainRecord(data.info)
  ) {
    throw new Error($t('page.infra.redisMonitor.missingFields'));
  }

  const info = data.info;
  parseOptionalFiniteNumber(info.keyspace_hits, 'keyspace_hits');
  parseOptionalFiniteNumber(info.keyspace_misses, 'keyspace_misses');
  formatMemory(info.used_memory, 'used_memory');
  formatMemory(info.used_memory_peak, 'used_memory_peak');
  formatMemory(info.used_memory_rss, 'used_memory_rss');
  formatMemory(info.maxmemory, 'maxmemory');
  formatBooleanFlag(info.aof_enabled, 'aof_enabled');

  for (const item of data.commandStats) {
    if (!isPlainRecord(item)) {
      throw new Error($t('page.infra.redisMonitor.invalidCommand'));
    }
    if (typeof item.command !== 'string' || item.command.trim().length === 0) {
      throw new Error($t('page.infra.redisMonitor.missingCommand'));
    }
    parseRequiredInt(item.calls, `commandStats[${item.command}].calls`);
    parseRequiredInt(item.usec, `commandStats[${item.command}].usec`);
  }
}

function parseOptionalFiniteNumber(
  value: unknown,
  fieldName: string,
): null | number {
  if (value === undefined || value === null || value === '') {
    return null;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new TypeError(
        $t('page.infra.redisMonitor.invalidValue', [fieldName, String(value)]),
      );
    }
    return value;
  }
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (trimmed.length === 0) {
      return null;
    }
    if (!FINITE_NUMBER_TEXT_RE.test(trimmed)) {
      throw new Error(
        $t('page.infra.redisMonitor.invalidFormat', [fieldName, value]),
      );
    }
    const parsed = Number(trimmed);
    if (!Number.isFinite(parsed)) {
      throw new TypeError(
        $t('page.infra.redisMonitor.invalidFormat', [fieldName, value]),
      );
    }
    return parsed;
  }
  throw new TypeError(
    $t('page.infra.redisMonitor.invalidType', [fieldName, typeof value]),
  );
}

function parseRequiredInt(value: unknown, fieldName: string): number {
  const parsed = parseOptionalFiniteNumber(value, fieldName);
  if (parsed === null) {
    throw new Error($t('page.infra.redisMonitor.missingMetric', [fieldName]));
  }
  return Math.trunc(parsed);
}

function getInfoValue(
  info: InfraRedisMonitorApi.MonitorRespVO['info'],
  key: string,
) {
  const value = info[key];
  if (value === undefined || value === null || value === '') {
    return $t('page.infra.common.unavailable');
  }
  return String(value);
}

function formatBooleanFlag(value: unknown, fieldName: string) {
  if (value === undefined || value === null || value === '') {
    return $t('page.infra.common.unavailable');
  }
  if (value === 0 || value === '0' || value === false) {
    return $t('page.infra.redisMonitor.no');
  }
  if (value === 1 || value === '1' || value === true) {
    return $t('page.infra.redisMonitor.yes');
  }
  throw new Error(
    $t('page.infra.redisMonitor.invalidBoolean', [fieldName, String(value)]),
  );
}

function formatMemory(bytes: unknown, fieldName: string) {
  const value = parseOptionalFiniteNumber(bytes, fieldName);
  if (value === null) {
    return $t('page.infra.common.unavailable');
  }
  if (value < 0) {
    throw new Error(
      $t('page.infra.redisMonitor.negativeMemory', [fieldName, value]),
    );
  }
  if (value === 0) {
    return '0 B';
  }
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const index = Math.min(
    Math.floor(Math.log(value) / Math.log(1024)),
    units.length - 1,
  );
  return `${(value / 1024 ** index).toFixed(index === 0 ? 0 : 2)} ${units[index]}`;
}

function formatPercent(value: number) {
  return `${value.toFixed(2)}%`;
}

function formatMode(value: unknown) {
  if (value === undefined || value === null || value === '') {
    return $t('page.infra.common.unavailable');
  }
  if (value === 'standalone') {
    return $t('page.infra.redisMonitor.standalone');
  }
  if (value === 'cluster') {
    return $t('page.infra.redisMonitor.cluster');
  }
  return String(value);
}

function formatOptionalWithSuffix(
  info: InfraRedisMonitorApi.MonitorRespVO['info'],
  key: string,
  suffix: string,
) {
  const value = info[key];
  if (value === undefined || value === null || value === '') {
    return $t('page.infra.common.unavailable');
  }
  return `${String(value)}${suffix}`;
}

export function normalizeRedisMonitor(
  data?: InfraRedisMonitorApi.MonitorRespVO,
): null | RedisMonitorData {
  if (data === undefined) {
    return null;
  }
  assertRedisMonitorPayload(data);
  return {
    commandStats: data.commandStats,
    dbSize: data.dbSize,
    info: data.info,
  };
}

export function useInfoItems(data: RedisMonitorData): InfoItem[] {
  const { dbSize, info } = data;
  const hits = parseOptionalFiniteNumber(info.keyspace_hits, 'keyspace_hits');
  const misses = parseOptionalFiniteNumber(
    info.keyspace_misses,
    'keyspace_misses',
  );
  let hitRateText = $t('page.infra.common.unavailable');
  if (hits !== null && misses !== null) {
    hitRateText =
      hits + misses > 0
        ? formatPercent((hits / (hits + misses)) * 100)
        : '0.00%';
  }

  const inputKbps = formatOptionalWithSuffix(
    info,
    'instantaneous_input_kbps',
    ' KB/s',
  );
  const outputKbps = formatOptionalWithSuffix(
    info,
    'instantaneous_output_kbps',
    ' KB/s',
  );

  return [
    {
      icon: 'lucide:badge-info',
      label: $t('page.infra.redisMonitor.version'),
      value: getInfoValue(info, 'redis_version'),
    },
    {
      icon: 'lucide:network',
      label: $t('page.infra.redisMonitor.mode'),
      value: formatMode(info.redis_mode),
    },
    {
      icon: 'lucide:plug',
      label: $t('page.infra.redisMonitor.port'),
      value: getInfoValue(info, 'tcp_port'),
    },
    {
      icon: 'lucide:users',
      label: $t('page.infra.redisMonitor.clients'),
      value: getInfoValue(info, 'connected_clients'),
    },
    {
      icon: 'lucide:clock-3',
      label: $t('page.infra.redisMonitor.uptime'),
      value: formatOptionalWithSuffix(
        info,
        'uptime_in_days',
        $t('page.infra.redisMonitor.days'),
      ),
    },
    {
      icon: 'lucide:database',
      label: $t('page.infra.redisMonitor.keys'),
      value: String(dbSize),
    },
    {
      icon: 'lucide:activity',
      label: $t('page.infra.redisMonitor.commandsPerSecond'),
      value: getInfoValue(info, 'instantaneous_ops_per_sec'),
    },
    {
      icon: 'lucide:timer',
      label: $t('page.infra.redisMonitor.hitRate'),
      value: hitRateText,
    },
    {
      icon: 'lucide:hard-drive',
      label: $t('page.infra.redisMonitor.usedMemory'),
      value: formatMemory(info.used_memory, 'used_memory'),
    },
    {
      icon: 'lucide:shield-check',
      label: $t('page.infra.redisMonitor.aofEnabled'),
      value: formatBooleanFlag(info.aof_enabled, 'aof_enabled'),
    },
    {
      icon: 'lucide:save',
      label: $t('page.infra.redisMonitor.rdbStatus'),
      value: getInfoValue(info, 'rdb_last_bgsave_status'),
    },
    {
      icon: 'lucide:arrow-left-right',
      label: $t('page.infra.redisMonitor.network'),
      value: `${inputKbps} / ${outputKbps}`,
    },
  ];
}

export function useMemoryMetrics(data: RedisMonitorData): MemoryMetricItem[] {
  const { info } = data;
  const maxMemoryHuman = info.maxmemory_human;
  const maxMemoryValue =
    typeof maxMemoryHuman === 'string' && maxMemoryHuman.trim().length > 0
      ? maxMemoryHuman
      : formatMemory(info.maxmemory, 'maxmemory');

  return [
    {
      label: $t('page.infra.redisMonitor.currentMemory'),
      value: formatMemory(info.used_memory, 'used_memory'),
    },
    {
      label: $t('page.infra.redisMonitor.peakMemory'),
      value: formatMemory(info.used_memory_peak, 'used_memory_peak'),
    },
    {
      label: $t('page.infra.redisMonitor.rssMemory'),
      value: formatMemory(info.used_memory_rss, 'used_memory_rss'),
    },
    {
      label: $t('page.infra.redisMonitor.fragmentation'),
      value: getInfoValue(info, 'mem_fragmentation_ratio'),
    },
    {
      label: $t('page.infra.redisMonitor.maxMemory'),
      value: maxMemoryValue,
    },
    {
      label: $t('page.infra.redisMonitor.evictionPolicy'),
      value: getInfoValue(info, 'maxmemory_policy'),
    },
  ];
}

export function useMemoryChartData(data: RedisMonitorData): MemoryChartItem[] {
  const { info } = data;
  const entries: Array<{ field: string; name: string; raw: unknown }> = [
    {
      field: 'used_memory',
      name: $t('page.infra.redisMonitor.currentMemory'),
      raw: info.used_memory,
    },
    {
      field: 'used_memory_peak',
      name: $t('page.infra.redisMonitor.peakMemory'),
      raw: info.used_memory_peak,
    },
    {
      field: 'used_memory_rss',
      name: $t('page.infra.redisMonitor.rssMemory'),
      raw: info.used_memory_rss,
    },
  ];
  const chartItems: MemoryChartItem[] = [];
  for (const entry of entries) {
    const bytes = parseOptionalFiniteNumber(entry.raw, entry.field);
    if (bytes !== null) {
      chartItems.push({ name: entry.name, value: bytes / 1024 / 1024 });
    }
  }
  return chartItems;
}

export function useCommandRows(data: RedisMonitorData): CommandRow[] {
  return [...data.commandStats]
    .map((item) => ({
      calls: parseRequiredInt(
        item.calls,
        `commandStats[${item.command}].calls`,
      ),
      command: item.command,
      usec: parseRequiredInt(item.usec, `commandStats[${item.command}].usec`),
    }))
    .toSorted((left, right) => right.calls - left.calls);
}

export function useCommandChartData(
  data: RedisMonitorData,
): CommandChartItem[] {
  return useCommandRows(data)
    .slice(0, 12)
    .map((item) => ({
      name: item.command,
      value: item.calls,
    }));
}
