import { createApp, h } from 'vue';

import { afterEach, expect, it, vi } from 'vitest';

import { useRedisCache } from '#/views/infra/redis-cache/composables/use-redis-cache';

const api = vi.hoisted(() => ({
  getCacheKeys: vi.fn(),
  getCacheNames: vi.fn(),
  getDbList: vi.fn(),
  scanDbKeys: vi.fn(),
}));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('#/api/infra/redis-cache', () => api);
vi.mock('#/api/error-feedback', () => ({
  takeErrorMessage: (error: Error) => error.message,
}));

const cleanups: Array<() => void> = [];
afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.resetAllMocks();
});

it('分页拉取缓存分组或缓存键遇到空页时立即停止，不会死循环', async () => {
  api.getDbList.mockResolvedValue([
    { dbIndex: 0, label: 'default', name: 'default' },
  ]);
  api.scanDbKeys.mockResolvedValue({
    cursor: '0',
    keys: [],
    limit: 5000,
    truncated: false,
  });

  api.getCacheNames.mockImplementation(async ({ page }) => {
    if (page === 1) {
      return {
        items: [{ cacheName: 'sys:dict', dbName: 'default' }],
        total: 120,
      };
    }
    if (page === 2) {
      return { items: [], total: 120 };
    }
    throw new Error('分页拉取遇到空页后未停止');
  });

  api.getCacheKeys.mockImplementation(async ({ page }) => {
    if (page === 1) {
      return {
        cursor: '0',
        items: ['sys:dict:a', 'sys:dict:b'],
        limit: 5000,
        total: 120,
        truncated: false,
      };
    }
    if (page === 2) {
      return {
        cursor: '0',
        items: [],
        limit: 5000,
        total: 120,
        truncated: false,
      };
    }
    throw new Error('分页拉取缓存键遇到空页后未停止');
  });

  let cache!: ReturnType<typeof useRedisCache>;
  const app = createApp({
    setup() {
      cache = useRedisCache();
      return () => h('div');
    },
  });
  app.mount(document.createElement('div'));
  cleanups.push(() => app.unmount());

  await vi.waitFor(() => {
    expect(cache.loadingCacheGroups.value).toBe(false);
    expect(cache.loadingCacheKeys.value).toBe(false);
    expect(api.getCacheKeys).toHaveBeenCalledTimes(2);
  });

  expect(cache.errorMessage.value).toBe('');
  expect(api.getCacheNames).toHaveBeenCalledTimes(2);
  expect(api.getCacheKeys).toHaveBeenCalledTimes(2);
  expect(cache.cacheGroups.value).toEqual([
    { cacheName: 'sys:dict', dbName: 'default' },
  ]);
  expect(cache.cacheKeyRows.value).toHaveLength(2);
});
