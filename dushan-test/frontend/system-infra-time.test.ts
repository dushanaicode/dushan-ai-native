import { createApp, h } from 'vue';

import { afterEach, beforeAll, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';

import { useRedisMonitor } from '../../dushan-frontend/apps/web-ele/src/views/infra/redis-monitor/composables/use-redis-monitor';
import { useServerMonitor } from '../../dushan-frontend/apps/web-ele/src/views/infra/server/composables/use-server-monitor';
import { usePythonInfoCard } from '../../dushan-frontend/apps/web-ele/src/views/infra/server/data';
import { setCurrentTimezone } from '../../dushan-frontend/packages/@core/base/shared/src/utils/date';

vi.mock('#/api/infra/server', () => ({
  getServerInfo: async () => ({
    cpu: {},
    mem: {},
    sys: {},
    sysFiles: [],
    py: { startTime: '2026-10-17T06:39:03+00:00' },
  }),
}));
vi.mock('#/api/infra/redis-monitor', () => ({
  getCacheMonitorInfo: async () => ({ info: {}, commandStats: [], dbSize: 0 }),
}));
vi.mock('#/api/error-feedback', () => ({
  takeErrorMessage: (_error: unknown, fallback: string) => fallback,
}));

const cleanup: Array<() => void> = [];
beforeAll(() => setupI18n(createApp(() => null)));

afterEach(() => {
  for (const dispose of cleanup.splice(0)) dispose();
  setCurrentTimezone();
  vi.useRealTimers();
});

it('服务监控启动时间与 UTC naive 审计时间使用相同的用户本地格式', () => {
  setCurrentTimezone('America/Los_Angeles');
  const card = usePythonInfoCard({
    cpu: {},
    mem: {},
    sys: {},
    sysFiles: [],
    py: { startTime: '2026-10-17T06:39:03+00:00' },
  });
  expect(card.items.find((item) => item.label === '启动时间')?.value).toBe(
    '2026-10-16 23:39:03',
  );
  expect(
    usePythonInfoCard(undefined).items.find((item) => item.label === '启动时间')
      ?.value,
  ).toBe('');
});

it.each([
  ['服务监控', useServerMonitor],
  ['Redis 监控', useRedisMonitor],
] as const)('%s 的最后更新显示完整本地日期时间', async (_name, composable) => {
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-10-17T06:39:03Z'));
  setCurrentTimezone('America/Los_Angeles');
  const errors: unknown[] = [];
  const app = createApp({
    setup() {
      const monitor = composable();
      return () => h('span', monitor.lastUpdatedText.value);
    },
  });
  app.config.errorHandler = (error) => errors.push(error);
  const container = document.createElement('div');
  app.mount(container);
  cleanup.push(() => app.unmount());
  await vi.waitFor(() =>
    expect(container.textContent).toBe('2026-10-16 23:39:03'),
  );
  expect(errors).toEqual([]);
});
