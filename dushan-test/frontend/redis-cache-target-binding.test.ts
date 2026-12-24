import type { InfraRedisCacheApi } from '#/api/infra/redis-cache';

import { createApp, defineComponent, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';
import { SessionCoordinator } from '#/services/session/coordinator';
import CacheValuePanel from '#/views/infra/redis-cache/components/cache-value-panel.vue';
import KeyDetailPanel from '#/views/infra/redis-cache/components/key-detail-panel.vue';
import { useRedisCache } from '#/views/infra/redis-cache/composables/use-redis-cache';
import {
  CACHE_DELETE_PERMISSION,
  CACHE_QUERY_PERMISSION,
  normalizeRedisValue,
} from '#/views/infra/redis-cache/data';
import RedisCachePage from '#/views/infra/redis-cache/index.vue';

const { api, confirmMock, loadingClose, messageMock, notifyError, promptMock } =
  vi.hoisted(() => ({
    api: {
      cleanupPreset: vi.fn(),
      clearAllCaches: vi.fn(),
      clearCacheByKey: vi.fn(),
      clearCacheByName: vi.fn(),
      deleteKey: vi.fn(),
      getCacheKeys: vi.fn(),
      getCacheNames: vi.fn(),
      getCacheValue: vi.fn(),
      getCleanupPresets: vi.fn(),
      getDbList: vi.fn(),
      getKeyDetail: vi.fn(),
      scanDbKeys: vi.fn(),
    },
    confirmMock: vi.fn(),
    loadingClose: vi.fn(),
    messageMock: {
      error: vi.fn(),
      success: vi.fn(),
      warning: vi.fn(),
    },
    notifyError: vi.fn(),
    promptMock: vi.fn(),
  }));

let session: SessionCoordinator;
vi.mock('#/services/session/runtime', () => ({ getSession: () => session }));
vi.mock('#/api/infra/redis-cache', () => api);
vi.mock('#/api/error-feedback', () => ({
  notifyError,
  takeErrorMessage: (error: Error) => error.message,
}));
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/index.ts',
  () => ({
    confirm: confirmMock,
    JsonViewer: defineComponent({
      name: 'StubJsonViewer',
      setup: () => () => h('div'),
    }),
    Page: defineComponent({
      name: 'StubPage',
      setup(_props, { slots }) {
        return () => h('div', { class: 'page-stub' }, slots.default?.());
      },
    }),
    prompt: promptMock,
  }),
);
vi.mock('@vben/icons', () => ({
  IconifyIcon: defineComponent({
    name: 'StubIconifyIcon',
    props: { icon: { default: '', type: String } },
    setup: () => () => h('span'),
  }),
}));
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>();
  return {
    ...actual,
    ElLoading: {
      service: vi.fn(() => ({ close: loadingClose })),
    },
    ElMessage: messageMock,
  };
});

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

const cleanups: Array<() => void> = [];

function mountComposable() {
  let state!: ReturnType<typeof useRedisCache>;
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp({
    setup() {
      state = useRedisCache();
      return () => h('div');
    },
  });
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return { state };
}

function mountPage(accessCodes: string[]) {
  const pinia = createPinia();
  setActivePinia(pinia);
  const accessStore = useAccessStore();
  accessStore.setAccessCodes(accessCodes);

  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(RedisCachePage);
  app.directive('loading', {});
  app.use(pinia);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return { host };
}

beforeAll(() => setupI18n(createApp(() => null)));

beforeEach(() => {
  vi.clearAllMocks();
  let stored = {
    generation: 'page',
    userId: '1' as null | string,
    token: 'original' as null | string,
  };
  session = new SessionCoordinator({
    expire: vi.fn(),
    lock: (op) => op(),
    read: () => stored,
    refresh: vi.fn(),
    subscribe: () => () => {},
    write: (next) => {
      stored = next;
    },
  });
  api.getDbList.mockResolvedValue([
    { dbIndex: 0, keyCount: 2, label: 'primary (DB 0)', name: 'dbA' },
    { dbIndex: 13, keyCount: 2, label: 'secondary (DB 13)', name: 'dbB' },
  ]);
  api.scanDbKeys.mockImplementation(async (dbName: string) => ({
    cursor: '0',
    keys:
      dbName === 'dbA' ? ['shared:key', 'only:a'] : ['shared:key', 'only:b'],
    limit: 5000,
    truncated: false,
  }));
  api.getCacheNames.mockResolvedValue({
    items: [
      {
        cacheKey: '',
        cacheName: 'sys:dict',
        cacheValue: '字典缓存',
        dbName: 'dbA',
      },
    ],
    total: 1,
  });
  api.getCacheKeys.mockResolvedValue({
    cursor: '0',
    items: ['sys:dict:1'],
    limit: 5000,
    total: 1,
    truncated: false,
  });
  api.getCacheValue.mockResolvedValue({
    cacheKey: 'sys:dict:1',
    cacheName: 'sys:dict',
    cacheValue: '{"ok":true}',
    dbName: 'dbA',
  });
  api.getCleanupPresets.mockResolvedValue([
    {
      available: true,
      code: 'business',
      description: '清理业务缓存',
      highRisk: false,
      patterns: ['sys:*'],
      title: '业务缓存（可重建）',
    },
  ]);
  api.deleteKey.mockResolvedValue(true);
  api.clearAllCaches.mockResolvedValue(true);
  api.clearCacheByKey.mockResolvedValue(1);
  api.clearCacheByName.mockResolvedValue(2);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) {
    cleanup();
  }
});

describe('Redis 缓存目标绑定与请求作废', () => {
  it('仅切库即同步作废在途详情请求并中止信号，延迟旧库详情不能污染当前库', async () => {
    const delayedDetailA = createDeferred<{
      dbName: string;
      key: string;
      keyType: string;
      ttl: number;
      value: string;
    }>();
    let capturedDetailSignal: AbortSignal | undefined;

    api.getKeyDetail.mockImplementation(
      async (dbName: string, key: string, signal?: AbortSignal) => {
        if (dbName === 'dbA' && key === 'shared:key') {
          capturedDetailSignal = signal;
          return delayedDetailA.promise;
        }
        return {
          dbName,
          key,
          keyType: 'string',
          ttl: 60,
          value: `value-from-${dbName}`,
        };
      },
    );

    const { state } = mountComposable();
    await vi.waitFor(() => {
      expect(state.selectedDb.value).toBe('dbA');
      expect(state.rawKeys.value).toEqual(['shared:key', 'only:a']);
    });

    const staleDetailPromise = state.handleNodeClick({
      dbName: 'dbA',
      fullKey: 'shared:key',
    });
    expect(capturedDetailSignal).toBeDefined();
    expect(capturedDetailSignal?.aborted).toBe(false);

    // 不触发 loadKeys，仅切换 selectedDb 就必须立即中止旧详情请求。
    state.selectedDb.value = 'dbB';
    expect(capturedDetailSignal?.aborted).toBe(true);
    expect(state.keyDetail.value).toBeNull();

    delayedDetailA.resolve({
      dbName: 'dbA',
      key: 'shared:key',
      keyType: 'string',
      ttl: 60,
      value: 'stale-value-from-dbA',
    });
    await staleDetailPromise;
    await nextTick();

    expect(state.selectedDb.value).toBe('dbB');
    expect(state.keyDetail.value).toBeNull();
  });

  it('切库瞬间同步清空旧库键列表并作废在途扫描，失败或晚到旧扫描不残留旧库键', async () => {
    const delayedScanA = createDeferred<InfraRedisCacheApi.CacheKeyScanRespVO>();
    const pendingScanB = createDeferred<InfraRedisCacheApi.CacheKeyScanRespVO>();
    let scanCallsForA = 0;
    let capturedScanASignal: AbortSignal | undefined;

    api.scanDbKeys.mockImplementation(
      async (
        dbName: string,
        _pattern: string,
        options?: InfraRedisCacheApi.ScanDbKeysOptions,
      ) => {
        if (dbName === 'dbA') {
          scanCallsForA += 1;
          if (scanCallsForA === 2) {
            capturedScanASignal = options?.signal;
            return delayedScanA.promise;
          }
          return {
            cursor: '0',
            keys: ['shared:key', 'only:a'],
            limit: 5000,
            truncated: false,
          };
        }
        return pendingScanB.promise;
      },
    );

    const { state } = mountComposable();
    await vi.waitFor(() => {
      expect(state.selectedDb.value).toBe('dbA');
      expect(state.rawKeys.value).toEqual(['shared:key', 'only:a']);
    });

    const staleScanPromise = state.loadKeys();
    expect(capturedScanASignal).toBeDefined();
    expect(capturedScanASignal?.aborted).toBe(false);

    // 切库瞬间必须同步中止在途扫描并清空旧库 rawKeys 与 treeData。
    state.selectedDb.value = 'dbB';
    expect(capturedScanASignal?.aborted).toBe(true);
    expect(state.rawKeys.value).toEqual([]);
    expect(state.treeData.value).toEqual([]);

    const dbBScanPromise = state.handleDbChange();
    delayedScanA.resolve({
      cursor: '0',
      keys: ['stale:from:dbA'],
      limit: 5000,
      truncated: false,
    });
    await staleScanPromise;
    expect(state.rawKeys.value).toEqual([]);
    expect(state.treeData.value).toEqual([]);

    // 新库扫描失败时也不得残留任何旧库键。
    pendingScanB.reject(new Error('dbB scan failed'));
    await dbBScanPromise;
    expect(state.rawKeys.value).toEqual([]);
    expect(state.treeData.value).toEqual([]);
    expect(state.errorMessage.value).toBe('dbB scan failed');
  });

  it('切组瞬间同步清空旧键列表且行对象绑定原分组与连接，滞留行不能跨组跨库错删', async () => {
    const pendingGroupBKeys = createDeferred<InfraRedisCacheApi.CacheKeyPageRespVO>();
    api.getCacheNames.mockResolvedValue({
      items: [
        {
          cacheKey: '',
          cacheName: 'groupA',
          cacheValue: '分组 A',
          dbName: 'dbA',
        },
        {
          cacheKey: '',
          cacheName: 'groupB',
          cacheValue: '分组 B',
          dbName: 'dbB',
        },
      ],
      total: 2,
    });
    api.getCacheKeys.mockImplementation(async ({ keyPrefix }) => {
      if (keyPrefix === 'groupA') {
        return {
          cursor: '0',
          items: ['shared:key'],
          limit: 5000,
          total: 1,
          truncated: false,
        };
      }
      return pendingGroupBKeys.promise;
    });

    const { state } = mountComposable();
    await vi.waitFor(() => {
      expect(state.selectedCacheName.value).toBe('groupA');
      expect(state.cacheKeyRows.value).toHaveLength(1);
    });
    const staleRow = state.cacheKeyRows.value[0];
    expect(staleRow).toEqual({
      cacheName: 'groupA',
      dbName: 'dbA',
      key: 'shared:key',
    });

    // 切换到 groupB（dbB）时，在途加载未返回前 cacheKeyRows 必须立即清空。
    const switchPromise = state.handleCacheNameClick({
      cacheKey: '',
      cacheName: 'groupB',
      cacheValue: '分组 B',
      dbName: 'dbB',
    });
    expect(state.selectedCacheName.value).toBe('groupB');
    expect(state.cacheKeyRows.value).toEqual([]);

    // 即使拿旧行对象再次点选，也必须被拒绝且不请求 groupB 的缓存值。
    await state.handleCacheKeyClick(staleRow!);
    expect(api.getCacheValue).not.toHaveBeenCalled();
    expect(state.errorMessage.value).toContain('已变化');

    // groupB 加载失败后列表仍为空，不残留 groupA 键。
    pendingGroupBKeys.reject(new Error('groupB keys failed'));
    await switchPromise;
    expect(state.cacheKeyRows.value).toEqual([]);
    expect(state.errorMessage.value).toBe('groupB keys failed');
  });

  it('页面切组加载在途时立即清空旧分组键表，防止行级删除将旧组键错删到新连接', async () => {
    const pendingGroupBKeys = createDeferred<InfraRedisCacheApi.CacheKeyPageRespVO>();
    api.getCacheNames.mockResolvedValue({
      items: [
        {
          cacheKey: '',
          cacheName: 'groupA',
          cacheValue: '分组 A',
          dbName: 'dbA',
        },
        {
          cacheKey: '',
          cacheName: 'groupB',
          cacheValue: '分组 B',
          dbName: 'dbB',
        },
      ],
      total: 2,
    });
    api.getCacheKeys.mockImplementation(async ({ keyPrefix }) => {
      if (keyPrefix === 'groupA') {
        return {
          cursor: '0',
          items: ['shared:key'],
          limit: 5000,
          total: 1,
          truncated: false,
        };
      }
      return pendingGroupBKeys.promise;
    });

    const { host } = mountPage([
      CACHE_QUERY_PERMISSION,
      CACHE_DELETE_PERMISSION,
    ]);
    await vi.waitFor(() =>
      expect(api.getCacheKeys).toHaveBeenCalledWith(
        expect.objectContaining({ keyPrefix: 'groupA' }),
        expect.anything(),
      ),
    );

    const groupTab = [...host.querySelectorAll('[role="tab"]')].find((el) =>
      el.textContent?.includes('缓存分组'),
    ) as HTMLElement | undefined;
    groupTab?.click();
    await nextTick();
    expect(host.textContent).toContain('shared:key');

    const groupBRow = [...host.querySelectorAll('tr')].find((el) =>
      el.textContent?.includes('groupB'),
    ) as HTMLElement | undefined;
    expect(groupBRow).toBeDefined();
    groupBRow?.click();
    await nextTick();

    // 切到 groupB 后在途期间，旧组 shared:key 与对应行删除按钮必须立刻消失。
    expect(host.textContent).not.toContain('shared:key');
    expect(
      [...host.querySelectorAll('button')].some(
        (el) => el.textContent?.trim() === '删除',
      ),
    ).toBe(false);

    pendingGroupBKeys.resolve({
      cursor: '0',
      items: ['groupB:only'],
      limit: 5000,
      total: 1,
      truncated: false,
    });
    await vi.waitFor(() => expect(host.textContent).toContain('groupB:only'));

    confirmMock.mockImplementationOnce(async (options) => {
      expect(options.content).toContain('secondary (DB 13)');
      expect(options.content).toContain('groupB:only');
      return undefined;
    });
    const deleteRowButton = [...host.querySelectorAll('button')].find(
      (el) => el.textContent?.trim() === '删除',
    );
    deleteRowButton?.click();
    await vi.waitFor(() =>
      expect(api.clearCacheByKey).toHaveBeenCalledWith('dbB', 'groupB:only', {
        __session: session.capture(),
      }),
    );
  });

  it('切键或切组后延迟到达的旧缓存值被作废并中止信号，错连接缓存值被拒绝', async () => {
    const delayedValueOne = createDeferred<InfraRedisCacheApi.CacheInfoRespVO>();
    let capturedValueSignal: AbortSignal | undefined;

    api.getCacheKeys.mockResolvedValue({
      cursor: '0',
      items: ['sys:dict:1', 'sys:dict:2'],
      limit: 5000,
      total: 2,
      truncated: false,
    });
    api.getCacheValue.mockImplementation(
      async (_prefix: string, cacheKey: string, signal?: AbortSignal) => {
        if (cacheKey === 'sys:dict:1') {
          capturedValueSignal = signal;
          return delayedValueOne.promise;
        }
        return {
          cacheKey,
          cacheName: 'sys:dict',
          cacheValue: '{"fresh":2}',
          dbName: 'dbA',
        };
      },
    );

    const { state } = mountComposable();
    await vi.waitFor(() => {
      expect(state.cacheKeyRows.value).toHaveLength(2);
    });

    const staleValuePromise = state.handleCacheKeyClick(
      state.cacheKeyRows.value[0]!,
    );
    expect(capturedValueSignal).toBeDefined();
    expect(capturedValueSignal?.aborted).toBe(false);

    await state.handleCacheKeyClick(state.cacheKeyRows.value[1]!);
    expect(capturedValueSignal?.aborted).toBe(true);
    expect(state.cacheValue.value?.cacheKey).toBe('sys:dict:2');

    delayedValueOne.resolve({
      cacheKey: 'sys:dict:1',
      cacheName: 'sys:dict',
      cacheValue: '{"stale":1}',
      dbName: 'dbA',
    });
    await staleValuePromise;
    expect(state.cacheValue.value?.cacheKey).toBe('sys:dict:2');
    expect(state.cacheValue.value?.cacheValue).toBe('{"fresh":2}');

    // 后端返回的 dbName 与所选分组所属连接 dbA 不一致时，拒绝展示并报错。
    api.getCacheValue.mockResolvedValueOnce({
      cacheKey: 'sys:dict:2',
      cacheName: 'sys:dict',
      cacheValue: '{"wrongDb":true}',
      dbName: 'dbB',
    });
    await state.refreshCacheValue();
    expect(state.cacheValue.value).toBeNull();
    expect(state.errorMessage.value).toContain('不一致');

    // 切组时在途 getCacheValue 也必须被中止并丢弃。
    const delayedValueTwo = createDeferred<InfraRedisCacheApi.CacheInfoRespVO>();
    let groupSwitchSignal: AbortSignal | undefined;
    api.getCacheValue.mockImplementationOnce(
      async (_prefix: string, _key: string, signal?: AbortSignal) => {
        groupSwitchSignal = signal;
        return delayedValueTwo.promise;
      },
    );
    const staleGroupValuePromise = state.refreshCacheValue();
    expect(groupSwitchSignal?.aborted).toBe(false);
    state.selectedCacheName.value = 'sys:other';
    expect(groupSwitchSignal?.aborted).toBe(true);
    expect(state.cacheValue.value).toBeNull();
    delayedValueTwo.resolve({
      cacheKey: 'sys:dict:2',
      cacheName: 'sys:dict',
      cacheValue: '{"staleAfterGroupSwitch":true}',
      dbName: 'dbA',
    });
    await staleGroupValuePromise;
    expect(state.cacheValue.value).toBeNull();
  });

  it('后端返回与请求目标不一致的详情时拒绝展示并报错', async () => {
    api.getKeyDetail.mockResolvedValueOnce({
      dbName: 'dbB',
      key: 'shared:key',
      keyType: 'string',
      ttl: 60,
      value: 'wrong-db-value',
    });

    const { state } = mountComposable();
    await vi.waitFor(() => expect(state.selectedDb.value).toBe('dbA'));

    await state.handleNodeClick({ dbName: 'dbA', fullKey: 'shared:key' });
    expect(state.keyDetail.value).toBeNull();
    expect(state.errorMessage.value).toContain('不一致');
  });

  it('KeyDetailPanel 遇到详情所属库与当前选中库不一致时报错并隐藏删除操作', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(KeyDetailPanel, {
      canDelete: true,
      dbLabel: 'secondary (DB 13)',
      detail: {
        dbName: 'dbA',
        key: 'shared:key',
        keyType: 'string',
        ttl: 60,
        value: 'from-dbA-secret',
      },
      loading: false,
      selectedDb: 'dbB',
      ttlDisplay: '1m 0s',
      typeTagType: 'primary',
      valueView: normalizeRedisValue('from-dbA-secret'),
    });
    app.directive('loading', {});
    app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
    });

    await nextTick();
    expect(host.textContent).toContain('已变化');
    expect(host.textContent).not.toContain('secondary (DB 13)');
    expect(host.textContent).not.toContain('from-dbA-secret');
    expect(
      [...host.querySelectorAll('button')].some((button) =>
        button.textContent?.includes('删除'),
      ),
    ).toBe(false);
  });

  it('选择缺名称或缺失目标连接的缓存分组时立即报错且不清空当前选择', async () => {
    const { state } = mountComposable();
    await vi.waitFor(() => expect(state.selectedCacheName.value).toBe('sys:dict'));
    const beforeCalls = api.getCacheKeys.mock.calls.length;

    await state.handleCacheNameClick({ cacheName: '', dbName: 'dbA' });
    expect(state.selectedCacheName.value).toBe('sys:dict');
    expect(state.errorMessage.value).toContain('缓存分组');
    expect(api.getCacheKeys).toHaveBeenCalledTimes(beforeCalls);

    await state.handleCacheNameClick(
      {} as unknown as InfraRedisCacheApi.CacheInfoRespVO,
    );
    expect(state.selectedCacheName.value).toBe('sys:dict');
    expect(api.getCacheKeys).toHaveBeenCalledTimes(beforeCalls);

    await state.handleCacheNameClick({ cacheName: 'sys:no-db', dbName: '' });
    expect(state.selectedCacheName.value).toBe('sys:dict');
    expect(state.errorMessage.value).toContain('目标连接缺失');
    expect(api.getCacheKeys).toHaveBeenCalledTimes(beforeCalls);
  });

  it('清空当前库确认与执行绑定同一目标连接且传入 CLEAR', async () => {
    const { host } = mountPage([
      CACHE_QUERY_PERMISSION,
      CACHE_DELETE_PERMISSION,
    ]);
    await vi.waitFor(() => expect(api.getCleanupPresets).toHaveBeenCalled());

    const clearCurrentButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('清空当前库'),
    );
    expect(clearCurrentButton).toBeDefined();

    promptMock.mockImplementationOnce(async (options) => {
      expect(options.content).toContain('primary (DB 0)');
      expect(options.content).toContain('FLUSHDB');
      return 'CLEAR';
    });

    clearCurrentButton?.click();
    await vi.waitFor(() =>
      expect(api.clearAllCaches).toHaveBeenCalledWith('dbA', 'CLEAR', {
        __session: session.capture(),
      }),
    );
  });

  it('不可序列化的缓存值显示无法展示，合法零值和假值原样保留', () => {
    const circular: Record<string, unknown> = {};
    circular.self = circular;

    const circularView = normalizeRedisValue(circular);
    expect(circularView.isJson).toBe(false);
    expect(circularView.serializationFailed).toBe(true);
    expect(circularView.textValue).toContain('无法展示');
    expect(circularView.textValue).not.toBe('[object Object]');

    const bigIntView = normalizeRedisValue(BigInt(42));
    expect(bigIntView.serializationFailed).toBe(true);
    expect(bigIntView.textValue).toContain('无法展示');

    expect(normalizeRedisValue(0)).toEqual({
      isJson: false,
      jsonValue: undefined,
      textValue: '0',
    });
    expect(normalizeRedisValue(false)).toEqual({
      isJson: false,
      jsonValue: undefined,
      textValue: 'false',
    });
    expect(normalizeRedisValue('')).toEqual({
      isJson: false,
      jsonValue: undefined,
      textValue: '',
    });
  });

  it('单键删除确认与执行绑定同一库与原始键', async () => {
    api.getKeyDetail.mockResolvedValue({
      dbName: 'dbA',
      key: 'shared:key',
      keyType: 'string',
      ttl: 120,
      value: 'value-from-dbA',
    });

    const { host } = mountPage([
      CACHE_QUERY_PERMISSION,
      CACHE_DELETE_PERMISSION,
    ]);
    await vi.waitFor(() => {
      expect(host.textContent).toContain('shared');
    });

    const folderNode = [...host.querySelectorAll('.el-tree-node__content')].find(
      (el) => el.textContent?.includes('shared'),
    ) as HTMLElement | undefined;
    folderNode?.click();
    await nextTick();

    const leafNode = [...host.querySelectorAll('.el-tree-node__content')].find(
      (el) => el.textContent?.trim() === 'key',
    ) as HTMLElement | undefined;
    leafNode?.click();

    await vi.waitFor(() => {
      expect(host.textContent).toContain('value-from-dbA');
    });

    confirmMock.mockImplementationOnce(async (options) => {
      expect(options.content).toContain('primary (DB 0)');
      expect(options.content).toContain('shared:key');
      return undefined;
    });

    const deleteButton = [...host.querySelectorAll('button')].find(
      (el) => el.textContent?.trim() === '删除',
    );
    expect(deleteButton).toBeDefined();
    deleteButton?.click();

    await vi.waitFor(() =>
      expect(api.deleteKey).toHaveBeenCalledWith('dbA', 'shared:key', {
        __session: session.capture(),
      }),
    );
  });

  it.each(['切库', '取消', '换人', '同人重登', '保持登录'])(
    '确认期间%s，只有原会话可删除原键',
    async (mode) => {
      const { requestClient } = await import('#/api/request');
      const { deleteKey } = await vi.importActual<
        typeof import('#/api/infra/redis-cache')
      >('#/api/infra/redis-cache');
      const sent: string[] = [];
      const defaults = requestClient.instance.defaults;
      const previous = defaults.adapter;
      cleanups.push(() => {
        defaults.adapter = previous;
        api.deleteKey.mockResolvedValue(true);
      });
      defaults.adapter = async (config) => {
        sent.push(
          `${config.method} ${config.url} ${config.headers.Authorization}`,
        );
        return {
          config,
          data: { code: 0, data: true, error: null, message: '' },
          headers: { 'content-type': 'application/json' },
          status: 200,
          statusText: 'OK',
        };
      };
      api.deleteKey.mockImplementation(deleteKey);
      const delayedConfirm = createDeferred<void>();
      api.getKeyDetail.mockResolvedValue({
        dbName: 'dbA',
        key: 'shared:key',
        keyType: 'string',
        ttl: 120,
        value: 'value-from-dbA',
      });

      const { host } = mountPage([
        CACHE_QUERY_PERMISSION,
        CACHE_DELETE_PERMISSION,
      ]);
      await vi.waitFor(() => {
        expect(host.textContent).toContain('shared');
      });

      const folderNode = [
        ...host.querySelectorAll('.el-tree-node__content'),
      ].find((el) => el.textContent?.includes('shared')) as
        | HTMLElement
        | undefined;
      folderNode?.click();
      await nextTick();

      const leafNode = [
        ...host.querySelectorAll('.el-tree-node__content'),
      ].find((el) => el.textContent?.trim() === 'key') as
        | HTMLElement
        | undefined;
      leafNode?.click();

      await vi.waitFor(() => {
        expect(host.textContent).toContain('value-from-dbA');
      });

      confirmMock.mockReturnValueOnce(delayedConfirm.promise);
      const deleteButton = [...host.querySelectorAll('button')].find(
        (el) => el.textContent?.trim() === '删除',
      );
      expect(deleteButton).toBeDefined();
      deleteButton?.click();
      await vi.waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1));

      if (mode === '保持登录') {
        delayedConfirm.resolve();
        await vi.waitFor(() =>
          expect(messageMock.success).toHaveBeenCalledOnce(),
        );
        expect(sent).toEqual([
          'delete /infra/cache/monitor/delete-key Bearer original',
        ]);
        return;
      }
      if (mode !== '切库') {
        if (mode === '取消') {
          delayedConfirm.reject(new Error('dialog cancelled'));
        } else {
          await session.replace({
            accessToken: mode === '换人' ? 'peer' : 'original',
            userId: mode === '换人' ? '2' : '1',
          });
          delayedConfirm.resolve();
        }
        await vi.dynamicImportSettled();
        await nextTick();
        expect(sent).toEqual([]);
        expect(api.deleteKey).not.toHaveBeenCalled();
        expect(messageMock.success).not.toHaveBeenCalled();
        return;
      }

      // 在确认框等待期间通过下拉菜单切换到 dbB。
      const selectInput = host.querySelector(
        '.el-select',
      ) as HTMLElement | null;
      selectInput?.click();
      await nextTick();
      const secondaryOption = [
        ...document.querySelectorAll('.el-select-dropdown__item'),
      ].find((el) => el.textContent?.includes('secondary (DB 13)')) as
        | HTMLElement
        | undefined;
      secondaryOption?.click();
      await vi.waitFor(() =>
        expect(api.scanDbKeys).toHaveBeenCalledWith(
          'dbB',
          '*',
          expect.objectContaining({ cursor: '0', signal: expect.anything() }),
        ),
      );

      delayedConfirm.resolve();
      await vi.waitFor(() =>
        expect(messageMock.warning).toHaveBeenCalledWith(
          '目标已变化，删除操作已中止，请重新确认',
        ),
      );
      expect(api.deleteKey).not.toHaveBeenCalled();
    },
  );

  it('确认期间外部切换目标时，清空当前库中止而不发请求', async () => {
    const delayedConfirm = createDeferred<string>();
    const { host } = mountPage([
      CACHE_QUERY_PERMISSION,
      CACHE_DELETE_PERMISSION,
    ]);
    await vi.waitFor(() => expect(api.getCleanupPresets).toHaveBeenCalled());

    const clearCurrentButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('清空当前库'),
    );
    expect(clearCurrentButton).toBeDefined();

    promptMock.mockReturnValueOnce(delayedConfirm.promise);
    clearCurrentButton?.click();
    await vi.waitFor(() => expect(promptMock).toHaveBeenCalledTimes(1));

    // 在确认框等待期间通过下拉菜单切换到 dbB（模拟外部切换目标）。
    const selectInput = host.querySelector('.el-select') as HTMLElement | null;
    selectInput?.click();
    await nextTick();
    const secondaryOption = [
      ...document.querySelectorAll('.el-select-dropdown__item'),
    ].find((el) => el.textContent?.includes('secondary (DB 13)')) as
      | HTMLElement
      | undefined;
    secondaryOption?.click();
    await vi.waitFor(() =>
      expect(api.scanDbKeys).toHaveBeenCalledWith(
        'dbB',
        '*',
        expect.objectContaining({ cursor: '0', signal: expect.anything() }),
      ),
    );

    delayedConfirm.resolve('CLEAR');
    await vi.waitFor(() =>
      expect(messageMock.warning).toHaveBeenCalledWith(
        '目标连接已切换，清空操作已中止，请重新确认',
      ),
    );
    expect(api.clearAllCaches).not.toHaveBeenCalled();
  });

  it('缓存分组按钮遇到缺失分组名或缺失目标连接均直接报错，按键删除携带目标连接 dbName', async () => {
    api.getCacheNames.mockResolvedValue({
      items: [
        {
          cacheKey: '',
          cacheName: 'sys:dict',
          cacheValue: '字典缓存',
          dbName: 'dbA',
        },
        {
          cacheKey: '',
          cacheName: '',
          cacheValue: '缺名分组',
          dbName: 'dbA',
        },
        {
          cacheKey: '',
          cacheName: 'sys:no-db',
          cacheValue: '缺连接分组',
          dbName: '',
        },
      ],
      total: 3,
    });

    const { host } = mountPage([
      CACHE_QUERY_PERMISSION,
      CACHE_DELETE_PERMISSION,
    ]);
    await vi.waitFor(() =>
      expect(api.getCacheKeys).toHaveBeenCalledWith(
        expect.objectContaining({ keyPrefix: 'sys:dict' }),
        expect.anything(),
      ),
    );

    // 切换到缓存分组页签。
    const groupTab = [...host.querySelectorAll('[role="tab"]')].find((el) =>
      el.textContent?.includes('缓存分组'),
    ) as HTMLElement | undefined;
    groupTab?.click();
    await nextTick();

    const clearGroupButtons = [...host.querySelectorAll('button')].filter(
      (el) => el.textContent?.trim() === '清理',
    );
    expect(clearGroupButtons.length).toBeGreaterThanOrEqual(3);
    // 第二行缺少 cacheName，点击清理应立即报错且不弹窗、不发请求。
    clearGroupButtons[1]?.click();
    await nextTick();
    expect(messageMock.error).toHaveBeenCalledWith(
      '缓存分组名称缺失，无法清理',
    );
    expect(confirmMock).not.toHaveBeenCalled();
    expect(api.clearCacheByName).not.toHaveBeenCalled();

    // 第三行缺少 dbName，点击清理应立即报错且不弹窗、不发请求。
    clearGroupButtons[2]?.click();
    await nextTick();
    expect(messageMock.error).toHaveBeenCalledWith(
      '缓存分组目标连接缺失，无法清理',
    );
    expect(confirmMock).not.toHaveBeenCalled();
    expect(api.clearCacheByName).not.toHaveBeenCalled();

    // 第一行具备有效 cacheName 与 dbName，确认文案必须明示目标连接。
    confirmMock.mockImplementationOnce(async (options) => {
      expect(options.content).toContain('连接【primary (DB 0)】中缓存分组【sys:dict】');
      return undefined;
    });
    clearGroupButtons[0]?.click();
    await vi.waitFor(() =>
      expect(api.clearCacheByName).toHaveBeenCalledWith('sys:dict', {
        __session: session.capture(),
      }),
    );

    // 删除分组下的单个缓存键，必须携带所属连接 dbA。
    confirmMock.mockImplementationOnce(async (options) => {
      expect(options.content).toContain('primary (DB 0)');
      expect(options.content).toContain('sys:dict:1');
      return undefined;
    });
    const deleteKeyButton = [...host.querySelectorAll('button')].find(
      (el) => el.textContent?.trim() === '删除',
    );
    expect(deleteKeyButton).toBeDefined();
    deleteKeyButton?.click();
    await vi.waitFor(() =>
      expect(api.clearCacheByKey).toHaveBeenCalledWith('dbA', 'sys:dict:1', {
        __session: session.capture(),
      }),
    );
  });

  it('未选中 Redis DB 时，清理预设与清空当前库按钮均保持禁用', async () => {
    api.getDbList.mockResolvedValue([]);
    api.getCleanupPresets.mockResolvedValue([]);
    const { host } = mountPage([
      CACHE_QUERY_PERMISSION,
      CACHE_DELETE_PERMISSION,
    ]);
    await vi.waitFor(() => expect(api.getDbList).toHaveBeenCalled());
    await nextTick();

    const businessButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('清理可重建缓存'),
    );
    const highRiskButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('高风险清理预设'),
    );
    const clearCurrentButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('清空当前库'),
    );

    expect(businessButton?.hasAttribute('disabled')).toBe(true);
    expect(highRiskButton?.hasAttribute('disabled')).toBe(true);
    expect(clearCurrentButton?.hasAttribute('disabled')).toBe(true);
  });

  it('CacheValuePanel 收到与当前选中分组或 Key 不一致的缓存值时报错并隐藏删除', async () => {
    const host = document.createElement('div');
    document.body.append(host);
    const app = createApp(CacheValuePanel, {
      cacheValue: {
        cacheKey: 'sys:dict:old',
        cacheName: 'sys:dict',
        cacheValue: 'stale-group-value',
        dbName: 'dbA',
      },
      canDelete: true,
      loading: false,
      selectedCacheKey: 'sys:dict:new',
      selectedCacheName: 'sys:dict',
      selectedCacheRemark: '字典缓存',
      valueView: normalizeRedisValue('stale-group-value'),
    });
    app.directive('loading', {});
    app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
    });

    await nextTick();
    expect(host.textContent).toContain('不一致');
    expect(host.textContent).not.toContain('stale-group-value');
    expect(
      [...host.querySelectorAll('button')].some((button) =>
        button.textContent?.includes('删除'),
      ),
    ).toBe(false);
  });
});
