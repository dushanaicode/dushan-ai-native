import { createApp, effectScope, nextTick } from 'vue';

import { setupI18n } from '@vben/locales';

import { afterAll, afterEach, beforeEach, expect, it, vi } from 'vitest';

import FileListView from '../../dushan-frontend/apps/web-ele/src/components/file-browser/components/file-list-view.vue';
import { useFileBrowser } from '../../dushan-frontend/apps/web-ele/src/components/file-browser/use-file-browser';
import { setCurrentTimezone } from '../../dushan-frontend/packages/@core/base/shared/src/utils/date';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const api = vi.hoisted(() => ({
  configs: vi.fn(),
  list: vi.fn(),
  search: vi.fn(),
}));

vi.mock('@vben/icons', () => ({ IconifyIcon: { render: () => null } }));
vi.mock('#/api/infra/file', async (importOriginal) => {
  const actual =
    await importOriginal<
      typeof import('../../dushan-frontend/apps/web-ele/src/api/infra/file')
    >();
  return {
    ...actual,
    listObjects: api.list,
    searchFiles: api.search,
    uploadFile: vi.fn(),
    createDirectory: vi.fn(),
    deleteByKey: vi.fn(),
    deleteByKeys: vi.fn(),
    renameFile: vi.fn(),
  };
});
vi.mock('#/api/infra/file-config', () => ({
  getSimpleFileConfigList: api.configs,
}));

const scopes: ReturnType<typeof effectScope>[] = [];

beforeEach(() => {
  vi.resetAllMocks();
  api.configs.mockResolvedValue([
    { id: '1', name: '数据库', storage: 1, master: true },
  ]);
  api.list.mockResolvedValue({
    currentPrefix: '',
    objects: [],
    isTruncated: false,
    nextMarker: '',
  });
});

afterEach(() => {
  scopes.splice(0).forEach((scope) => scope.stop());
  setCurrentTimezone();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('文件列表按统一格式展示无偏移 UTC 和带偏移时间，缺失时间显示占位', async () => {
  setCurrentTimezone('Asia/Shanghai');
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(FileListView, {
    objects: [
      {
        key: 'naive.txt',
        name: 'naive.txt',
        lastModified: '2026-12-06T10:53:52',
      },
      {
        key: 'offset.txt',
        name: 'offset.txt',
        lastModified: '2026-12-06T10:53:52+00:00',
      },
      { key: 'empty.txt', name: 'empty.txt', lastModified: null },
      { key: 'docs/', name: 'docs', isDirectory: true },
    ],
    selectedKeys: [],
  });
  await setupI18n(app);
  try {
    app.mount(host);
    await nextTick();
    const cells = [
      ...host.querySelectorAll('.file-list__row .file-list__cell--time'),
    ].map((cell) => cell.textContent?.trim());
    expect(cells).toEqual([
      '2026-12-06 18:53:52',
      '2026-12-06 18:53:52',
      '-',
      '-',
    ]);
  } finally {
    app.unmount();
    host.remove();
  }
});

it('按修改时间排序统一按 UTC 解析无偏移与带偏移时间', async () => {
  const scope = effectScope();
  scopes.push(scope);
  const state = scope.run(useFileBrowser)!;
  await state.loadConfigList();
  state.objects.value = [
    {
      key: 'early.txt',
      name: 'early.txt',
      lastModified: '2026-12-06T08:00:00+00:00',
    },
    {
      key: 'middle-naive.txt',
      name: 'middle-naive.txt',
      lastModified: '2026-12-06T10:00:00',
    },
    {
      key: 'middle-space.txt',
      name: 'middle-space.txt',
      lastModified: '2026-12-06 10:30:00',
    },
    {
      key: 'late-offset.txt',
      name: 'late-offset.txt',
      lastModified: '2026-12-06T20:00:00+08:00',
    },
    { key: 'none.txt', name: 'none.txt', lastModified: null },
    { key: 'docs/', name: 'docs', isDirectory: true },
  ];
  state.sortBy.value = 'modified';
  expect(state.sortedObjects.value.map((item) => item.key)).toEqual([
    'docs/',
    'late-offset.txt',
    'middle-space.txt',
    'middle-naive.txt',
    'early.txt',
    'none.txt',
  ]);
});
