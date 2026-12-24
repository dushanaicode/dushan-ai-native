import {
  createApp,
  defineComponent,
  h,
  KeepAlive,
  nextTick,
  ref,
} from 'vue';

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { useRedisMonitor } from '../../dushan-frontend/apps/web-ele/src/views/infra/redis-monitor/composables/use-redis-monitor';
import { useServerMonitor } from '../../dushan-frontend/apps/web-ele/src/views/infra/server/composables/use-server-monitor';

const api = vi.hoisted(() => ({
  getCacheMonitorInfo: vi.fn(),
  getServerInfo: vi.fn(),
}));

vi.mock('#/api/infra/server', () => ({
  getServerInfo: api.getServerInfo,
}));
vi.mock('#/api/infra/redis-monitor', () => ({
  getCacheMonitorInfo: api.getCacheMonitorInfo,
}));
vi.mock('#/api/error-feedback', () => ({
  takeErrorMessage: (_error: unknown, fallback: string) => fallback,
}));

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date('2026-12-06T10:00:00Z'));
  api.getServerInfo.mockReset().mockResolvedValue({
    cpu: {},
    mem: {},
    sys: {},
    sysFiles: [],
    py: { startTime: '2026-12-06T09:00:00+00:00' },
  });
  api.getCacheMonitorInfo.mockReset().mockResolvedValue({
    info: { redis_version: '7.2.0' },
    commandStats: [],
    dbSize: 1,
  });
});

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
  vi.useRealTimers();
});

function mountKeepAliveMonitor<T>(factory: () => T) {
  const activeTab = ref<'monitor' | 'other'>('monitor');
  let exposed!: T;
  const MonitorView = defineComponent({
    name: 'MonitorView',
    setup() {
      exposed = factory();
      return () => h('div', { 'data-monitor': '' }, 'monitor');
    },
  });
  const OtherView = defineComponent({
    name: 'OtherView',
    setup() {
      return () => h('div', { 'data-other': '' }, 'other');
    },
  });
  const app = createApp({
    setup() {
      return () =>
        h(KeepAlive, null, {
          default: () =>
            activeTab.value === 'monitor' ? h(MonitorView) : h(OtherView),
        });
    },
  });
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return {
    activeTab,
    getMonitor: () => exposed,
    host,
  };
}

it.each([
  {
    name: '服务监控',
    useMonitor: useServerMonitor,
    mockApi: api.getServerInfo,
  },
  {
    name: 'Redis 监控',
    useMonitor: useRedisMonitor,
    mockApi: api.getCacheMonitorInfo,
  },
])(
  '$name在 KeepAlive 下切走后停止轮询，切回后恢复轮询',
  async ({ useMonitor, mockApi }) => {
    const { activeTab } = mountKeepAliveMonitor(useMonitor);
    await nextTick();
    await Promise.resolve();
    expect(mockApi).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(10_000);
    expect(mockApi).toHaveBeenCalledTimes(2);

    activeTab.value = 'other';
    await nextTick();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(mockApi).toHaveBeenCalledTimes(2);

    activeTab.value = 'monitor';
    await nextTick();
    await vi.advanceTimersByTimeAsync(10_000);
    expect(mockApi).toHaveBeenCalledTimes(3);
  },
);

it.each([
  {
    name: '服务监控',
    useMonitor: useServerMonitor,
    mockApi: api.getServerInfo,
  },
  {
    name: 'Redis 监控',
    useMonitor: useRedisMonitor,
    mockApi: api.getCacheMonitorInfo,
  },
])(
  '$name切走时中止并忽略在途请求，重置刷新状态且不写入迟到错误',
  async ({ useMonitor, mockApi }) => {
    const pending = Promise.withResolvers<never>();
    mockApi.mockReturnValueOnce(pending.promise);

    const { activeTab, getMonitor } = mountKeepAliveMonitor(useMonitor);
    await nextTick();
    const monitor = getMonitor();
    expect(monitor.loading.value).toBe(true);

    activeTab.value = 'other';
    await nextTick();
    expect(monitor.loading.value).toBe(false);
    expect(monitor.refreshing.value).toBe(false);

    pending.reject(new Error('stale-failure'));
    await Promise.resolve();
    await nextTick();
    expect(monitor.errorMessage.value).toBe('');
    expect(monitor.isDataLoaded.value).toBe(false);
  },
);
