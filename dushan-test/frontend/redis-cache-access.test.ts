import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { createApp, defineComponent, h, nextTick } from 'vue';

import { useAccessStore, useUserStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';
import {
  CACHE_DELETE_PERMISSION,
  CACHE_QUERY_PERMISSION,
} from '#/views/infra/redis-cache/data';
import RedisCachePage from '#/views/infra/redis-cache/index.vue';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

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
      success: vi.fn(),
      warning: vi.fn(),
    },
    notifyError: vi.fn(),
    promptMock: vi.fn(),
  }));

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

const repoRoot = resolve(import.meta.dirname, '../..');
const cleanups: Array<() => void> = [];

function mountPage(accessCodes: string[], roles: string[] = []) {
  const pinia = createPinia();
  setActivePinia(pinia);
  const accessStore = useAccessStore();
  const userStore = useUserStore();
  accessStore.setAccessCodes(accessCodes);
  userStore.setUserRoles(roles);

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
  api.getDbList.mockResolvedValue([
    { dbIndex: 0, keyCount: 2, label: 'default (DB 0)', name: 'default' },
  ]);
  api.scanDbKeys.mockResolvedValue({
    cursor: '0',
    keys: ['sys:demo'],
    limit: 5000,
    truncated: false,
  });
  api.getCacheNames.mockResolvedValue({ items: [], total: 0 });
  api.getCacheKeys.mockResolvedValue({
    cursor: '0',
    items: [],
    limit: 5000,
    total: 0,
    truncated: false,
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
    {
      available: true,
      code: 'authentication',
      description: '清理认证缓存',
      highRisk: true,
      patterns: ['auth:*'],
      title: '用户认证票据',
    },
  ]);
  api.cleanupPreset.mockResolvedValue(3);
  api.clearAllCaches.mockResolvedValue(true);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) {
    cleanup();
  }
});

describe('redis 缓存页权限码与确认框契约', () => {
  it('权限码常量与后端菜单种子一致，页面不使用 hasAccessByRoles 或 ElMessageBox', () => {
    expect(CACHE_QUERY_PERMISSION).toBe('infra:cache:get-names');
    expect(CACHE_DELETE_PERMISSION).toBe('infra:cache:delete');

    const cacheView = readFileSync(
      resolve(
        repoRoot,
        'dushan-frontend/apps/web-ele/src/views/infra/redis-cache/index.vue',
      ),
      'utf8',
    );
    const monitorView = readFileSync(
      resolve(
        repoRoot,
        'dushan-frontend/apps/web-ele/src/views/infra/redis-monitor/index.vue',
      ),
      'utf8',
    );
    const infraMenuSeed = readFileSync(
      resolve(
        repoRoot,
        'dushan-backend/sql/mysql/infra/02_system_menu_data_infra.sql',
      ),
      'utf8',
    );

    expect(cacheView).not.toContain('hasAccessByRoles');
    expect(cacheView).not.toContain('ElMessageBox');
    expect(monitorView).not.toContain('hasAccessByRoles');
    expect(monitorView).not.toContain('ElMessageBox');
    expect(infraMenuSeed).toContain(`'${CACHE_QUERY_PERMISSION}'`);
    expect(infraMenuSeed).toContain(`'${CACHE_DELETE_PERMISSION}'`);
  });

  it('仅持有 super_admin 角色或仅持有查询权限码时不显示删除操作；持有 infra:cache:delete 时显示', async () => {
    const roleOnly = mountPage([], ['super_admin']);
    await vi.waitFor(() => expect(api.getCleanupPresets).toHaveBeenCalled());
    expect(roleOnly.host.textContent).not.toContain('清理可重建缓存');
    expect(roleOnly.host.textContent).not.toContain('清空当前库');

    const queryOnly = mountPage([CACHE_QUERY_PERMISSION], []);
    await nextTick();
    expect(queryOnly.host.textContent).not.toContain('清理可重建缓存');
    expect(queryOnly.host.textContent).not.toContain('清空当前库');

    const withDelete = mountPage(
      [CACHE_QUERY_PERMISSION, CACHE_DELETE_PERMISSION],
      [],
    );
    await vi.waitFor(() => {
      expect(withDelete.host.textContent).toContain('清理可重建缓存');
      expect(withDelete.host.textContent).toContain('清空当前库');
    });
  });

  it('常规预设清理走 @vben/common-ui confirm()，取消不发请求、确认才执行', async () => {
    const { host } = mountPage([CACHE_DELETE_PERMISSION]);
    await vi.waitFor(() => {
      const btn = [...host.querySelectorAll('button')].find((el) =>
        el.textContent?.includes('清理可重建缓存'),
      );
      expect(btn).toBeTruthy();
      expect(btn?.hasAttribute('disabled')).toBe(false);
    });

    const businessButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('清理可重建缓存'),
    );
    expect(businessButton).toBeDefined();

    confirmMock.mockRejectedValueOnce(new Error('dialog cancelled'));
    businessButton?.click();
    await vi.waitFor(() => expect(confirmMock).toHaveBeenCalledTimes(1));
    await nextTick();
    expect(api.cleanupPreset).not.toHaveBeenCalled();
    expect(notifyError).not.toHaveBeenCalled();

    confirmMock.mockResolvedValueOnce(undefined);
    businessButton?.click();
    await vi.waitFor(() =>
      expect(api.cleanupPreset).toHaveBeenCalledWith(
        'business',
        'default',
        undefined,
        { __session: signedInSession },
      ),
    );
    expect(messageMock.success).toHaveBeenCalledWith('选定预设清理完成');
  });

  it('清空当前库走 @vben/common-ui prompt() 并通过 beforeClose 强制校验输入 CLEAR', async () => {
    const { host } = mountPage([CACHE_DELETE_PERMISSION]);
    await vi.waitFor(() => expect(api.getCleanupPresets).toHaveBeenCalled());

    const clearCurrentButton = [...host.querySelectorAll('button')].find((el) =>
      el.textContent?.includes('清空当前库'),
    );
    expect(clearCurrentButton).toBeDefined();

    promptMock.mockImplementationOnce(async (options) => {
      expect(options.title).toBe('清空当前 Redis 库');
      expect(options.content).toContain('default (DB 0)');
      expect(options.content).toContain('FLUSHDB');
      expect(options.beforeClose?.({ isConfirm: true, value: 'wrong' })).toBe(
        false,
      );
      expect(messageMock.warning).toHaveBeenCalledWith('请输入 CLEAR');
      expect(options.beforeClose?.({ isConfirm: false, value: '' })).toBe(true);
      expect(options.beforeClose?.({ isConfirm: true, value: 'CLEAR' })).toBe(
        true,
      );
      return 'CLEAR';
    });

    clearCurrentButton?.click();
    await vi.waitFor(() =>
      expect(api.clearAllCaches).toHaveBeenCalledWith('default', 'CLEAR', {
        __session: signedInSession,
      }),
    );
    expect(promptMock).toHaveBeenCalledTimes(1);
    expect(messageMock.success).toHaveBeenCalledWith('当前 Redis 库已清空');
  });
});
