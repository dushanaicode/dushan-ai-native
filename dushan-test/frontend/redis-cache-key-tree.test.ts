import type { RedisCacheTreeNode } from '#/views/infra/redis-cache/data';

import { createApp, h } from 'vue';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { useRedisCache } from '#/views/infra/redis-cache/composables/use-redis-cache';
import { buildRedisKeyTree } from '#/views/infra/redis-cache/data';

const api = vi.hoisted(() => ({
  clearAllCaches: vi.fn(),
  clearCacheByKey: vi.fn(),
  clearCacheByName: vi.fn(),
  deleteKey: vi.fn(),
  getCacheKeys: vi.fn(),
  getCacheNames: vi.fn(),
  getCacheValue: vi.fn(),
  getDbList: vi.fn(),
  getKeyDetail: vi.fn(),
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

function collectLeaves(nodes: RedisCacheTreeNode[]): RedisCacheTreeNode[] {
  const result: RedisCacheTreeNode[] = [];
  for (const node of nodes) {
    if (node.isLeaf) {
      result.push(node);
    }
    if (node.children) {
      result.push(...collectLeaves(node.children));
    }
  }
  return result;
}

function collectIds(nodes: RedisCacheTreeNode[]): string[] {
  const ids: string[] = [];
  for (const node of nodes) {
    ids.push(node.id);
    if (node.children) {
      ids.push(...collectIds(node.children));
    }
  }
  return ids;
}

describe('Redis 原始键树保留空段与精确原键', () => {
  it('区分连续分隔符、首尾分隔符、纯分隔符及同名目录与叶子键', () => {
    const rawKeys = ['a:b', 'a::b', ':a', 'a:', ':::', 'a'];
    const tree = buildRedisKeyTree(rawKeys, 'default');
    const leaves = collectLeaves(tree);
    const ids = collectIds(tree);

    expect(new Set(ids).size).toBe(ids.length);
    expect(leaves.map((item) => item.fullKey).toSorted()).toEqual(
      [...rawKeys].toSorted(),
    );
    expect(leaves).toHaveLength(rawKeys.length);

    const aDoubleB = leaves.find((item) => item.fullKey === 'a::b');
    const aSingleB = leaves.find((item) => item.fullKey === 'a:b');
    expect(aDoubleB).toBeDefined();
    expect(aSingleB).toBeDefined();
    expect(aDoubleB!.id).not.toBe(aSingleB!.id);

    const pureColons = leaves.find((item) => item.fullKey === ':::');
    expect(pureColons).toBeDefined();
    expect(pureColons!.dbName).toBe('default');
  });

  it('扫描被截断时暴露截断态并支持凭游标加载更多键', async () => {
    api.getDbList.mockResolvedValue([
      { dbIndex: 0, label: 'default (DB 0)', name: 'default' },
    ]);
    api.scanDbKeys
      .mockResolvedValueOnce({
        cursor: '128',
        keys: ['a:1', 'a::1'],
        limit: 2,
        truncated: true,
      })
      .mockResolvedValueOnce({
        cursor: '0',
        keys: ['a::1', 'a:2'],
        limit: 2,
        truncated: false,
      });
    api.getCacheNames.mockResolvedValue({
      items: [{ cacheName: 'sys:dict', dbName: 'default' }],
      total: 1,
    });
    api.getCacheKeys
      .mockResolvedValueOnce({
        cursor: '64',
        items: ['sys:dict:1'],
        limit: 1,
        total: 1,
        truncated: true,
      })
      .mockResolvedValueOnce({
        cursor: '0',
        items: ['sys:dict:2'],
        limit: 1,
        total: 1,
        truncated: false,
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

    await vi.waitFor(
      () => {
        expect(cache.rawKeys.value).toEqual(['a:1', 'a::1']);
        expect(cache.keysTruncated.value).toBe(true);
        expect(cache.keysCursor.value).toBe('128');
        expect(cache.cacheKeyRows.value).toHaveLength(1);
        expect(cache.cacheKeysTruncated.value).toBe(true);
      },
      { timeout: 5000 },
    );

    await cache.loadMoreKeys();
    expect(api.scanDbKeys).toHaveBeenLastCalledWith('default', '*', {
      cursor: '128',
      signal: expect.any(AbortSignal),
    });
    expect(cache.rawKeys.value).toEqual(['a:1', 'a::1', 'a:2']);
    expect(cache.keysTruncated.value).toBe(false);
    expect(cache.keysCursor.value).toBe('0');

    await cache.loadMoreCacheKeys();
    expect(cache.cacheKeyRows.value.map((row) => row.key)).toEqual([
      'sys:dict:1',
      'sys:dict:2',
    ]);
    expect(cache.cacheKeysTruncated.value).toBe(false);
  });
});
