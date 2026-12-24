import type { InfraServerApi } from '#/api/infra/server';

import { formatDateTime } from '@vben/utils';

import { $t } from '#/locales';

export const SERVER_MONITOR_REFRESH_INTERVAL = 10_000;

export interface MetricItem {
  danger?: boolean;
  label: string;
  suffix?: string;
  value?: null | number | string;
}

export interface SecondaryMetric {
  label: string;
  usage: null | number;
}

export interface MetricCardData {
  icon: string;
  items: MetricItem[];
  secondary?: SecondaryMetric;
  title: string;
  usage: null | number;
  usageLabel: string;
}

export interface InfoItem {
  label: string;
  span?: number;
  value?: null | string;
}

export interface InfoCardData {
  icon: string;
  items: InfoItem[];
  title: string;
}

export interface DiskRow {
  danger: boolean;
  dirName?: null | string;
  free?: null | string;
  sysTypeName?: null | string;
  total?: null | string;
  typeName?: null | string;
  usage?: null | string;
  usagePercent: null | number;
  used?: null | string;
}

const PERCENT_TEXT_RE = /^-?\d+(?:\.\d+)?%?$/;

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function assertServerMonitorPayload(
  data: unknown,
): asserts data is InfraServerApi.ServerMonitorRespVO {
  if (!isPlainRecord(data)) {
    throw new Error($t('page.infra.server.invalidResponse'));
  }
  if (
    !isPlainRecord(data.cpu) ||
    !isPlainRecord(data.mem) ||
    !isPlainRecord(data.sys) ||
    !isPlainRecord(data.py) ||
    !Array.isArray(data.sysFiles)
  ) {
    throw new Error($t('page.infra.server.missingFields'));
  }
  normalizePercent(data.cpu.used as null | number | string | undefined);
  normalizePercent(data.cpu.sys as null | number | string | undefined);
  normalizePercent(data.cpu.free as null | number | string | undefined);
  normalizePercent(data.mem.usage as null | number | string | undefined);
  normalizePercent(data.py.usage as null | number | string | undefined);
  for (const item of data.sysFiles) {
    if (!isPlainRecord(item)) {
      throw new Error($t('page.infra.server.invalidDisk'));
    }
    normalizePercent(item.usage as null | number | string | undefined);
  }
}

export function normalizePercent(
  value: null | number | string | undefined,
): null | number {
  if (value === undefined || value === null || value === '') {
    return null;
  }

  let numericValue: number;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) {
      throw new TypeError(
        $t('page.infra.server.invalidPercent', [String(value)]),
      );
    }
    numericValue = value;
  } else if (typeof value === 'string') {
    const trimmed = value.trim();
    if (trimmed.length === 0) {
      return null;
    }
    if (!PERCENT_TEXT_RE.test(trimmed)) {
      throw new Error($t('page.infra.server.invalidFormat', [value]));
    }
    numericValue = Number(
      trimmed.endsWith('%') ? trimmed.slice(0, -1) : trimmed,
    );
    if (!Number.isFinite(numericValue)) {
      throw new TypeError($t('page.infra.server.invalidFormat', [value]));
    }
  } else {
    throw new TypeError($t('page.infra.server.invalidType', [typeof value]));
  }

  return Math.min(Math.max(numericValue, 0), 100);
}

export function getPercentStatus(usage: number) {
  if (usage >= 90) {
    return 'exception';
  }
  if (usage >= 75) {
    return 'warning';
  }
  return 'success';
}

export function formatCellValue(value: null | number | string | undefined) {
  if (value === undefined || value === null || value === '') {
    return $t('page.infra.common.unavailable');
  }
  return value;
}

export function useCpuCard(
  server: InfraServerApi.ServerMonitorRespVO | undefined,
): MetricCardData {
  if (server === undefined) {
    return {
      icon: 'lucide:cpu',
      items: [
        { label: $t('page.infra.server.cores'), value: undefined },
        {
          label: $t('page.infra.server.userUsage'),
          suffix: '%',
          value: undefined,
        },
        {
          label: $t('page.infra.server.systemUsage'),
          suffix: '%',
          value: undefined,
        },
        { label: $t('page.infra.server.idle'), suffix: '%', value: undefined },
      ],
      title: 'CPU',
      usage: null,
      usageLabel: $t('page.infra.server.totalUsage'),
    };
  }

  assertServerMonitorPayload(server);
  const userUsage = normalizePercent(server.cpu.used);
  const systemUsage = normalizePercent(server.cpu.sys);
  const usage =
    userUsage !== null && systemUsage !== null
      ? Math.min(Math.max(userUsage + systemUsage, 0), 100)
      : null;

  return {
    icon: 'lucide:cpu',
    items: [
      { label: $t('page.infra.server.cores'), value: server.cpu.cpuNum },
      {
        label: $t('page.infra.server.userUsage'),
        suffix: '%',
        value: server.cpu.used,
      },
      {
        label: $t('page.infra.server.systemUsage'),
        suffix: '%',
        value: server.cpu.sys,
      },
      {
        label: $t('page.infra.server.idle'),
        suffix: '%',
        value: server.cpu.free,
      },
    ],
    title: 'CPU',
    usage,
    usageLabel: $t('page.infra.server.totalUsage'),
  };
}

export function useMemoryCard(
  server: InfraServerApi.ServerMonitorRespVO | undefined,
): MetricCardData {
  if (server === undefined) {
    return {
      icon: 'lucide:memory-stick',
      items: [
        { label: $t('page.infra.server.totalMemory'), value: undefined },
        { label: $t('page.infra.server.usedMemory'), value: undefined },
        { label: $t('page.infra.server.freeMemory'), value: undefined },
        {
          danger: false,
          label: $t('page.infra.server.memoryUsage'),
          suffix: '%',
          value: undefined,
        },
        { label: $t('page.infra.server.pythonMemory'), value: undefined },
        {
          danger: false,
          label: $t('page.infra.server.pythonUsage'),
          suffix: '%',
          value: undefined,
        },
      ],
      secondary: {
        label: 'Python',
        usage: null,
      },
      title: $t('page.infra.common.memory'),
      usage: null,
      usageLabel: $t('page.infra.server.systemMemory'),
    };
  }

  assertServerMonitorPayload(server);
  const memoryUsage = normalizePercent(server.mem.usage);
  const pythonUsage = normalizePercent(server.py.usage);

  return {
    icon: 'lucide:memory-stick',
    items: [
      { label: $t('page.infra.server.totalMemory'), value: server.mem.total },
      { label: $t('page.infra.server.usedMemory'), value: server.mem.used },
      { label: $t('page.infra.server.freeMemory'), value: server.mem.free },
      {
        danger: memoryUsage !== null && memoryUsage >= 75,
        label: $t('page.infra.server.memoryUsage'),
        suffix: '%',
        value: server.mem.usage,
      },
      { label: $t('page.infra.server.pythonMemory'), value: server.py.used },
      {
        danger: pythonUsage !== null && pythonUsage >= 75,
        label: $t('page.infra.server.pythonUsage'),
        suffix: '%',
        value: server.py.usage,
      },
    ],
    secondary: {
      label: 'Python',
      usage: pythonUsage,
    },
    title: $t('page.infra.common.memory'),
    usage: memoryUsage,
    usageLabel: $t('page.infra.server.systemMemory'),
  };
}

export function useServerInfoCard(
  server: InfraServerApi.ServerMonitorRespVO | undefined,
): InfoCardData {
  if (server === undefined) {
    return {
      icon: 'lucide:server',
      items: [
        { label: $t('page.infra.server.hostName'), value: undefined },
        { label: $t('page.infra.common.os'), value: undefined },
        { label: $t('page.infra.server.hostIp'), value: undefined },
        { label: $t('page.infra.server.architecture'), value: undefined },
        {
          label: $t('page.infra.server.projectPath'),
          span: 2,
          value: undefined,
        },
      ],
      title: $t('page.infra.server.serverInfo'),
    };
  }

  assertServerMonitorPayload(server);
  return {
    icon: 'lucide:server',
    items: [
      {
        label: $t('page.infra.server.hostName'),
        value: server.sys.computerName,
      },
      { label: $t('page.infra.common.os'), value: server.sys.osName },
      { label: $t('page.infra.server.hostIp'), value: server.sys.computerIp },
      { label: $t('page.infra.server.architecture'), value: server.sys.osArch },
      {
        label: $t('page.infra.server.projectPath'),
        span: 2,
        value: server.sys.userDir,
      },
    ],
    title: $t('page.infra.server.serverInfo'),
  };
}

export function usePythonInfoCard(
  server: InfraServerApi.ServerMonitorRespVO | undefined,
): InfoCardData {
  if (server === undefined) {
    return {
      icon: 'lucide:terminal',
      items: [
        { label: $t('page.infra.server.pythonName'), value: undefined },
        { label: $t('page.infra.server.pythonVersion'), value: undefined },
        { label: $t('page.infra.server.startTime'), value: '' },
        { label: $t('page.infra.server.uptime'), value: undefined },
        {
          label: $t('page.infra.server.installPath'),
          span: 2,
          value: undefined,
        },
      ],
      title: $t('page.infra.server.pythonInfo'),
    };
  }

  assertServerMonitorPayload(server);
  return {
    icon: 'lucide:terminal',
    items: [
      { label: $t('page.infra.server.pythonName'), value: server.py.name },
      {
        label: $t('page.infra.server.pythonVersion'),
        value: server.py.version,
      },
      {
        label: $t('page.infra.server.startTime'),
        value: formatDateTime(server.py.startTime),
      },
      { label: $t('page.infra.server.uptime'), value: server.py.runTime },
      {
        label: $t('page.infra.server.installPath'),
        span: 2,
        value: server.py.home,
      },
    ],
    title: $t('page.infra.server.pythonInfo'),
  };
}

export function useDiskRows(
  server: InfraServerApi.ServerMonitorRespVO | undefined,
): DiskRow[] {
  if (server === undefined) {
    return [];
  }

  assertServerMonitorPayload(server);
  return server.sysFiles.map((item) => {
    const usagePercent = normalizePercent(item.usage);
    return {
      danger: usagePercent !== null && usagePercent >= 75,
      dirName: item.dirName,
      free: item.free,
      sysTypeName: item.sysTypeName,
      total: item.total,
      typeName: item.typeName,
      usage: item.usage,
      usagePercent,
      used: item.used,
    };
  });
}
