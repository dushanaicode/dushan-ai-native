import type { InternalAxiosRequestConfig } from '@vben/request';

import {
  createApp,
  defineComponent,
  h,
  KeepAlive,
  nextTick,
  ref,
} from 'vue';

import { CanceledError } from '@vben/request';

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { getCacheMonitorInfo } from '../../dushan-frontend/apps/web-ele/src/api/infra/redis-monitor';
import { getServerInfo } from '../../dushan-frontend/apps/web-ele/src/api/infra/server';
import { requestClient } from '../../dushan-frontend/apps/web-ele/src/api/request';
import { useRedisMonitor } from '../../dushan-frontend/apps/web-ele/src/views/infra/redis-monitor/composables/use-redis-monitor';
import { useServerMonitor } from '../../dushan-frontend/apps/web-ele/src/views/infra/server/composables/use-server-monitor';

const stubs = vi.hoisted(() => ({
  error: vi.fn(),
  warning: vi.fn(),
  session: vi.fn(),
  preferences: { app: { locale: 'zh-CN', enableRefreshToken: false } },
}));

vi.mock('@vben/hooks', () => ({
  useAppConfig: () => ({ apiURL: 'http://testserver/admin-api' }),
}));
vi.mock('@vben/preferences', () => ({
  preferences: stubs.preferences,
}));
vi.mock('element-plus', () => ({
  ElMessage: { error: stubs.error, warning: stubs.warning },
}));
vi.mock('#/services/session/runtime', () => ({
  getSession: stubs.session,
}));

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
  vi.clearAllMocks();
  stubs.preferences.app.enableRefreshToken = false;
  stubs.session.mockReturnValue({
    capture: () => ({ generation: 'monitor', token: 'token' }),
    assertCurrent: (scope: unknown) => scope,
  });
});

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

async function flushAsync() {
  await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
}

function installAdapter(
  adapter: (config: InternalAxiosRequestConfig) => Promise<any>,
) {
  const originalGet = requestClient.get.bind(requestClient);
  return vi
    .spyOn(requestClient, 'get')
    .mockImplementation((url, config) =>
      originalGet(url, { ...config, adapter }),
    );
}

function createAbortablePendingAdapter() {
  const captured: Array<{
    abortedEventFired: boolean;
    signal?: AbortSignal;
    url?: string;
  }> = [];
  const adapter = vi.fn(
    (config: InternalAxiosRequestConfig) =>
      new Promise((_resolve, reject) => {
        const signal = config.signal as AbortSignal | undefined;
        const entry = {
          abortedEventFired: false,
          signal,
          url: config.url,
        };
        captured.push(entry);
        signal?.addEventListener(
          'abort',
          () => {
            entry.abortedEventFired = true;
            reject(new CanceledError('canceled', config));
          },
          { once: true },
        );
      }),
  );
  return { adapter, captured };
}

function mountKeepAliveMonitor<T>(factory: () => T) {
  const activeTab = ref<'monitor' | 'other'>('monitor');
  let exposed!: T;
  const MonitorView = defineComponent({
    name: 'MonitorView',
    setup() {
      exposed = factory();
      return () => h('div', 'monitor');
    },
  });
  const OtherView = defineComponent({
    name: 'OtherView',
    setup() {
      return () => h('div', 'other');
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
  };
}

function mountStandaloneMonitor<T>(factory: () => T) {
  let exposed!: T;
  const app = createApp({
    setup() {
      exposed = factory();
      return () => h('div', 'monitor');
    },
  });
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  let unmounted = false;
  const unmount = () => {
    if (unmounted) return;
    unmounted = true;
    app.unmount();
    host.remove();
  };
  cleanups.push(unmount);
  return {
    getMonitor: () => exposed,
    unmount,
  };
}

const monitorCases = [
  {
    name: '服务监控',
    expectedUrl: '/infra/server/list',
    apiFn: getServerInfo,
    useMonitor: useServerMonitor,
    sampleData: {
      cpu: {},
      mem: {},
      sys: {},
      sysFiles: [],
      py: { startTime: '2026-12-06T09:00:00+00:00' },
    },
  },
  {
    name: 'Redis 监控',
    expectedUrl: '/infra/cache/get-monitor-info',
    apiFn: getCacheMonitorInfo,
    useMonitor: useRedisMonitor,
    sampleData: {
      info: { redis_version: '7.2.0' },
      commandStats: [],
      dbSize: 1,
    },
  },
] as const;

it.each(monitorCases)(
  '$name接口透传可选 signal 给 requestClient.get，未传时不附带 signal 键',
  async ({ apiFn, expectedUrl, sampleData }) => {
    const getSpy = vi.spyOn(requestClient, 'get').mockResolvedValue(sampleData);
    const controller = new AbortController();

    await apiFn(controller.signal);
    expect(getSpy).toHaveBeenNthCalledWith(1, expectedUrl, {
      signal: controller.signal,
    });

    await apiFn();
    const [, configWithoutSignal] = getSpy.mock.calls[1] ?? [];
    expect(configWithoutSignal ?? {}).not.toHaveProperty('signal');
  },
);

it.each(monitorCases)(
  '$name页面失活后传给接口的 signal 已中止，不弹错误提示且复位状态',
  async ({ expectedUrl, useMonitor }) => {
    const { adapter, captured } = createAbortablePendingAdapter();
    installAdapter(adapter);

    const { activeTab, getMonitor } = mountKeepAliveMonitor(useMonitor);
    await vi.waitFor(() => expect(captured).toHaveLength(1));
    const monitor = getMonitor();

    expect(captured[0]!.url).toBe(expectedUrl);
    expect(captured[0]!.signal).toBeInstanceOf(AbortSignal);
    expect(captured[0]!.signal!.aborted).toBe(false);
    expect(monitor.loading.value).toBe(true);

    activeTab.value = 'other';
    await flushAsync();

    expect(captured[0]!.signal!.aborted).toBe(true);
    expect(captured[0]!.abortedEventFired).toBe(true);
    expect(monitor.loading.value).toBe(false);
    expect(monitor.refreshing.value).toBe(false);
    expect(monitor.errorMessage.value).toBe('');
    expect(stubs.error).not.toHaveBeenCalled();
    expect(stubs.warning).not.toHaveBeenCalled();
  },
);

it.each(monitorCases)(
  '$name页面卸载后传给接口的 signal 已中止（含静默刷新），不弹错误提示且复位状态',
  async ({ expectedUrl, sampleData, useMonitor }) => {
    const { adapter: pendingAdapter, captured } =
      createAbortablePendingAdapter();
    let callCount = 0;
    installAdapter((config) => {
      callCount += 1;
      if (callCount === 1) {
        return Promise.resolve({
          config,
          data: { code: 0, message: '', data: sampleData, error: null },
          headers: {},
          status: 200,
          statusText: 'OK',
        });
      }
      return pendingAdapter(config);
    });

    const { getMonitor, unmount } = mountStandaloneMonitor(useMonitor);
    await vi.waitFor(() => expect(getMonitor().isDataLoaded.value).toBe(true));
    const monitor = getMonitor();
    expect(monitor.loading.value).toBe(false);

    // 触发一次后台静默轮询刷新，在其在途时卸载页面
    await vi.advanceTimersByTimeAsync(10_000);
    await vi.waitFor(() => expect(captured).toHaveLength(1));
    expect(captured[0]!.url).toBe(expectedUrl);
    expect(captured[0]!.signal).toBeInstanceOf(AbortSignal);
    expect(captured[0]!.signal!.aborted).toBe(false);
    expect(monitor.refreshing.value).toBe(true);

    unmount();
    await flushAsync();

    expect(captured[0]!.signal!.aborted).toBe(true);
    expect(captured[0]!.abortedEventFired).toBe(true);
    expect(monitor.loading.value).toBe(false);
    expect(monitor.refreshing.value).toBe(false);
    expect(monitor.errorMessage.value).toBe('');
    expect(stubs.error).not.toHaveBeenCalled();
    expect(stubs.warning).not.toHaveBeenCalled();
  },
);
