import { createApp, effectScope, nextTick } from 'vue';

import { setupI18n } from '@vben/locales';
import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { afterAll, afterEach, beforeEach, expect, it, vi } from 'vitest';

import { listObjects } from '../../dushan-frontend/apps/web-ele/src/api/infra/file';
import FileBrowser from '../../dushan-frontend/apps/web-ele/src/components/file-browser/file-browser.vue';
import { useFileBrowser } from '../../dushan-frontend/apps/web-ele/src/components/file-browser/use-file-browser';

const mocks = vi.hoisted(() => ({
  capture: vi.fn(),
  confirm: vi.fn(),
  configs: vi.fn(),
  create: vi.fn(),
  list: vi.fn(),
  messageError: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  remove: vi.fn(),
  removeMany: vi.fn(),
  rename: vi.fn(),
  requestGet: vi.fn(),
  search: vi.fn(),
  upload: vi.fn(),
}));

vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: mocks.capture }),
}));
vi.mock('@vben/icons', () => ({ IconifyIcon: { render: () => null } }));
vi.mock('@vben/access', () => ({
  useAccess: () => ({ hasAccessByCodes: () => true }),
}));
vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() }),
}));
vi.mock('element-plus', async (importOriginal) => {
  const actual = await importOriginal<typeof import('element-plus')>();
  return {
    ...actual,
    ElDropdown: (
      _props: unknown,
      { slots }: { slots: Record<string, () => unknown> },
    ) => slots.default?.() ?? null,
    ElMessageBox: { confirm: mocks.confirm },
    ElMessage: {
      error: mocks.messageError,
      success: mocks.messageSuccess,
      warning: mocks.messageWarning,
    },
    ElTooltip: (
      _props: unknown,
      { slots }: { slots: Record<string, () => unknown> },
    ) => slots.default?.() ?? null,
  };
});
vi.mock('#/api/request', () => ({
  requestClient: {
    delete: vi.fn(),
    get: mocks.requestGet,
    post: vi.fn(),
    upload: vi.fn(),
  },
}));
vi.mock('#/api/infra/file', async (importOriginal) => {
  const actual =
    await importOriginal<
      typeof import('../../dushan-frontend/apps/web-ele/src/api/infra/file')
    >();
  return {
    ...actual,
    createDirectory: mocks.create,
    deleteByKey: mocks.remove,
    deleteByKeys: mocks.removeMany,
    listObjects: mocks.list,
    renameFile: mocks.rename,
    searchFiles: mocks.search,
    uploadFile: mocks.upload,
  };
});
vi.mock('#/api/infra/file-config', () => ({
  getSimpleFileConfigList: mocks.configs,
}));

const scopes: ReturnType<typeof effectScope>[] = [];

function createBrowserState() {
  const scope = effectScope();
  scopes.push(scope);
  const state = scope.run(useFileBrowser);
  if (state === undefined) {
    throw new Error('useFileBrowser initialization failed');
  }
  return state;
}

beforeEach(() => {
  vi.resetAllMocks();
  mocks.capture.mockReturnValue({
    generation: 'first',
    token: 'initial',
    userId: '1',
  });
  mocks.configs.mockResolvedValue([
    { id: '1', name: '主存储', storage: 20, master: true },
    { id: '2', name: '备存储', storage: 10, master: false },
  ]);
  mocks.list.mockResolvedValue({
    currentPrefix: '',
    isTruncated: false,
    nextMarker: '',
    objects: [],
  });
});

afterEach(() => {
  scopes.splice(0).forEach((scope) => scope.stop());
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('目录列举支持游标续页、截断状态提示与切换目录取消旧续页', async () => {
  const state = createBrowserState();
  mocks.list
    .mockResolvedValueOnce({
      currentPrefix: '',
      isTruncated: true,
      nextMarker: 'cursor-1',
      objects: [{ key: 'a.txt', name: 'a.txt', size: 1 }],
    })
    .mockResolvedValueOnce({
      currentPrefix: '',
      isTruncated: true,
      nextMarker: 'cursor-2',
      objects: [{ key: 'b.txt', name: 'b.txt', size: 2 }],
    });

  await state.loadConfigList();
  expect(state.isTruncated.value).toBe(true);
  expect(state.nextMarker.value).toBe('cursor-1');
  expect(state.hasMore.value).toBe(true);

  await state.loadMore();
  expect(mocks.list).toHaveBeenLastCalledWith(
    { configId: '1', marker: 'cursor-1', prefix: '' },
    expect.objectContaining({ errorMessageMode: 'form' }),
  );
  expect(state.objects.value.map((item) => item.key)).toEqual([
    'a.txt',
    'b.txt',
  ]);
  expect(state.nextMarker.value).toBe('cursor-2');
  expect(state.hasMore.value).toBe(true);

  // 发起第 3 页续读后立即切换目录，旧续读信号必须被取消且迟到响应不得污染新目录
  const pendingMore = Promise.withResolvers<{
    currentPrefix: string;
    isTruncated: boolean;
    nextMarker: string;
    objects: { key: string; name: string; size: number }[];
  }>();
  mocks.list.mockReturnValueOnce(pendingMore.promise);
  const moreTask = state.loadMore();
  const moreSignal = mocks.list.mock.calls.at(-1)?.[1]?.signal as AbortSignal;
  mocks.list.mockResolvedValueOnce({
    currentPrefix: 'sub/',
    isTruncated: false,
    nextMarker: '',
    objects: [{ key: 'sub/c.txt', name: 'c.txt', size: 3 }],
  });
  await state.navigateTo('sub/');
  expect(moreSignal.aborted).toBe(true);
  pendingMore.resolve({
    currentPrefix: '',
    isTruncated: false,
    nextMarker: '',
    objects: [{ key: 'stale.txt', name: 'stale.txt', size: 9 }],
  });
  await moreTask;
  expect(state.objects.value.map((item) => item.key)).toEqual(['sub/c.txt']);
  expect(state.isTruncated.value).toBe(false);
  expect(state.hasMore.value).toBe(false);
}, 15_000);

it('搜索支持跨过第 100 条加载第 101 条并在换条件时重置分页', async () => {
  const state = createBrowserState();
  await state.loadConfigList();

  const page1Items = Array.from({ length: 100 }, (_, index) => ({
    configId: '1',
    createTime: '2026-12-01T00:00:00Z',
    id: String(index + 1),
    name: `doc-${index + 1}.txt`,
    path: `docs/doc-${index + 1}.txt`,
    size: 10,
    type: 'text/plain',
    url: `https://files.example.test/doc-${index + 1}.txt`,
    visibility: 'public' as const,
  }));
  const page2Items = [
    {
      configId: '1',
      createTime: '2026-12-01T00:00:00Z',
      id: '101',
      name: 'doc-101.txt',
      path: 'docs/doc-101.txt',
      size: 10,
      type: 'text/plain',
      url: 'https://files.example.test/doc-101.txt',
      visibility: 'public' as const,
    },
  ];
  mocks.search
    .mockResolvedValueOnce({ items: page1Items, total: 101 })
    .mockResolvedValueOnce({ items: page2Items, total: 101 })
    .mockResolvedValueOnce({ items: [], total: 0 });

  await state.handleSearch('doc');
  expect(state.objects.value).toHaveLength(100);
  expect(state.searchTotal.value).toBe(101);
  expect(state.searchPage.value).toBe(1);
  expect(state.hasMore.value).toBe(true);

  await state.loadMore();
  expect(mocks.search).toHaveBeenLastCalledWith(
    expect.objectContaining({
      configId: '1',
      keyword: 'doc',
      page: 2,
      pageSize: 100,
    }),
    expect.objectContaining({ errorMessageMode: 'form' }),
  );
  expect(state.objects.value).toHaveLength(101);
  expect(state.objects.value[100]?.key).toBe('docs/doc-101.txt');
  expect(state.hasMore?.value).toBe(false);

  // 切换关键词必须重置为第 1 页
  await state.handleSearch('other');
  expect(mocks.search).toHaveBeenLastCalledWith(
    expect.objectContaining({ keyword: 'other', page: 1 }),
    expect.anything(),
  );
  expect(state.searchPage?.value).toBe(1);
  expect(state.searchTotal?.value).toBe(0);
}, 15_000);

it('初次无主配置不任取第一项，已选配置失效时清空状态并明确提示重选', async () => {
  const state = createBrowserState();

  // 1) 初次进入且没有任何主配置：不得静默选中 configs[0]
  mocks.configs.mockResolvedValueOnce([
    { id: '10', name: '备选一', storage: 10, master: false },
    { id: '11', name: '备选二', storage: 20, master: false },
  ]);
  await state.loadConfigList();
  expect(state.configId.value).toBeNull();
  expect(state.selectedConfigId.value).toBe('');
  expect(mocks.list).not.toHaveBeenCalled();

  // 2) 用户显式选中配置 10 后，再重载配置列表且配置 10 已失效
  await state.handleConfigChange('10');
  expect(state.configId.value).toBe('10');
  mocks.configs.mockResolvedValueOnce([
    { id: '11', name: '备选二', storage: 20, master: true },
  ]);
  await state.loadConfigList();
  expect(state.configId.value).toBeNull();
  expect(state.selectedConfigId.value).toBe('');
  expect(state.objects.value).toEqual([]);
  expect(state.loadFailed.value).toBe(true);
  expect(state.errorMessage.value).toContain('utils.fileBrowser.invalidConfig');
}, 15_000);

it('目录接口响应截断但缺少续页游标时直接报错', async () => {
  const actualApi = await vi.importActual<
    typeof import('../../dushan-frontend/apps/web-ele/src/api/infra/file')
  >('../../dushan-frontend/apps/web-ele/src/api/infra/file');
  mocks.requestGet.mockResolvedValueOnce({
    currentPrefix: '',
    isTruncated: true,
    nextMarker: '',
    objects: [{ key: 'a.txt', name: 'a.txt' }],
  });
  await expect(actualApi.listObjects({ configId: '1' })).rejects.toThrow(
    TypeError,
  );
  expect(listObjects).toBeDefined();
}, 15_000);

it('文件浏览器不使用 legacy 剪贴板，不支持剪贴板时明确提示并展示截断加载更多入口', async () => {
  const clipboardDescriptor = Object.getOwnPropertyDescriptor(
    navigator,
    'clipboard',
  );
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: undefined,
  });
  mocks.list.mockResolvedValueOnce({
    currentPrefix: '',
    isTruncated: true,
    nextMarker: 'next-1',
    objects: [
      {
        isDirectory: false,
        key: 'demo.txt',
        name: 'demo.txt',
        size: 12,
        type: 'text/plain',
        url: 'https://files.example.test/demo.txt',
      },
    ],
  });
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(FileBrowser);
  const pinia = createPinia();
  app.use(pinia);
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes([
    'infra:file:create',
    'infra:file:delete',
    'infra:file:update',
    'infra:file:upload',
    'infra:file:config:query',
  ]);
  await setupI18n(app);
  try {
    app.mount(host);
    await vi.waitFor(
      () => {
        expect(host.textContent).toContain('demo.txt');
      },
      { timeout: 3000 },
    );
    expect(host.textContent).toContain('utils.fileBrowser.loadMore');

    const copyButton = host.querySelector(
      '.file-list__row .file-list__cell--actions button',
    ) as HTMLButtonElement | null;
    expect(copyButton).not.toBeNull();
    if (copyButton === null) {
      throw new Error('copy button not found');
    }
    copyButton.click();
    await nextTick();
    expect(mocks.messageError).toHaveBeenCalledWith(
      'utils.fileBrowser.clipboardUnsupported',
    );
  } finally {
    app.unmount();
    host.remove();
    if (clipboardDescriptor) {
      Object.defineProperty(navigator, 'clipboard', clipboardDescriptor);
    } else {
      delete (navigator as unknown as { clipboard?: unknown }).clipboard;
    }
  }
}, 15_000);

it('搜索续页遇到越界空页时收敛 hasMore 且保留已加载结果', async () => {
  const state = createBrowserState();
  await state.loadConfigList();

  const page1Items = Array.from({ length: 100 }, (_, index) => ({
    configId: '1',
    createTime: '2026-12-01T00:00:00Z',
    id: String(index + 1),
    name: `report-${index + 1}.txt`,
    path: `docs/report-${index + 1}.txt`,
    size: 10,
    type: 'text/plain',
    url: `https://files.example.test/report-${index + 1}.txt`,
    visibility: 'public' as const,
  }));
  mocks.search
    .mockResolvedValueOnce({ items: page1Items, total: 105 })
    .mockResolvedValueOnce({ items: [], total: 105 });

  await state.handleSearch('report');
  expect(state.objects.value).toHaveLength(100);
  expect(state.hasMore.value).toBe(true);

  await state.loadMore();
  expect(state.objects.value).toHaveLength(100);
  expect(state.hasMore.value).toBe(false);
}, 15_000);

it('目录首页为空但仍截断时保留加载更多入口并可续读后续对象', async () => {
  mocks.list
    .mockResolvedValueOnce({
      currentPrefix: '',
      isTruncated: true,
      nextMarker: 'cursor-empty-1',
      objects: [],
    })
    .mockResolvedValueOnce({
      currentPrefix: '',
      isTruncated: false,
      nextMarker: '',
      objects: [
        {
          isDirectory: false,
          key: 'b.txt',
          name: 'b.txt',
          size: 5,
          type: 'text/plain',
          url: 'https://files.example.test/b.txt',
        },
      ],
    });
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(FileBrowser);
  const pinia = createPinia();
  app.use(pinia);
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes([
    'infra:file:create',
    'infra:file:delete',
    'infra:file:update',
    'infra:file:upload',
    'infra:file:config:query',
  ]);
  await setupI18n(app);
  try {
    app.mount(host);
    await vi.waitFor(
      () => {
        expect(host.textContent).toContain('utils.fileBrowser.loadMore');
      },
      { timeout: 3000 },
    );
    expect(host.textContent).toContain(
      'utils.fileBrowser.moreEmpty',
    );

    const loadMoreBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('utils.fileBrowser.loadMore'),
    );
    expect(loadMoreBtn).toBeDefined();
    loadMoreBtn?.click();

    await vi.waitFor(
      () => {
        expect(host.textContent).toContain('b.txt');
      },
      { timeout: 3000 },
    );
    expect(mocks.list).toHaveBeenLastCalledWith(
      { configId: '1', marker: 'cursor-empty-1', prefix: '' },
      expect.objectContaining({ errorMessageMode: 'form' }),
    );
    expect(host.textContent).not.toContain('utils.fileBrowser.loadMore');
  } finally {
    app.unmount();
    host.remove();
  }
}, 15_000);

it('批量删除选中超过 100 项时在确认弹窗前直接提示且不发请求', async () => {
  const objects = Array.from({ length: 101 }, (_, index) => ({
    isDirectory: false,
    key: `batch/item-${index + 1}.txt`,
    name: `item-${index + 1}.txt`,
    size: 4,
    type: 'text/plain',
    url: `https://files.example.test/batch/item-${index + 1}.txt`,
  }));
  mocks.list.mockResolvedValueOnce({
    currentPrefix: 'batch/',
    isTruncated: false,
    nextMarker: '',
    objects,
  });
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(FileBrowser);
  const pinia = createPinia();
  app.use(pinia);
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes([
    'infra:file:delete',
    'infra:file:config:query',
  ]);
  await setupI18n(app);
  try {
    app.mount(host);
    await vi.waitFor(
      () => {
        expect(host.textContent).toContain('item-101.txt');
      },
      { timeout: 3000 },
    );
    const selectAll = host.querySelector(
      '.file-list__header input[type="checkbox"]',
    ) as HTMLInputElement | null;
    expect(selectAll).not.toBeNull();
    selectAll?.click();
    await nextTick();

    const batchDeleteBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('(101)'),
    );
    expect(batchDeleteBtn).toBeDefined();
    batchDeleteBtn?.click();
    await nextTick();

    expect(mocks.messageWarning).toHaveBeenCalledWith(
      'utils.fileBrowser.deleteLimit',
    );
    expect(mocks.removeMany).not.toHaveBeenCalled();
  } finally {
    app.unmount();
    host.remove();
  }
}, 15_000);

it.each([
  '单删换人',
  '批删重登',
  '批删卸载',
  '批删改选',
  '单删换库',
  '批删取消',
  '批删成功',
])(
  '真实文件浏览器确认与选中目标绑定：%s',
  async (mode) => {
    const item = {
      isDirectory: false,
      key: 'old.txt',
      name: 'old.txt',
      size: 4,
    };
    mocks.list.mockResolvedValue({
      currentPrefix: '',
      isTruncated: false,
      nextMarker: '',
      objects: [item, { ...item, key: 'new.txt', name: 'new.txt' }],
    });
    const consent = Promise.withResolvers<void>();
    mocks.confirm.mockReturnValueOnce(consent.promise);
    const app = createApp(FileBrowser);
    const pinia = createPinia();
    app.use(pinia);
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes([
      'infra:file:delete',
      'infra:file:config:query',
    ]);
    await setupI18n(app);
    const host = document.createElement('div');
    app.mount(host);
    let mounted = true;
    try {
      await vi.waitFor(() => expect(host.textContent).toContain('old.txt'));
      const vm = app._instance!.setupState as {
        handleBatchDelete: () => Promise<void>;
        handleConfigChange: (configId: string) => Promise<void>;
        handleDelete: (entry: typeof item) => Promise<void>;
        toggleSelect: (key: string) => void;
      };
      vm.toggleSelect(item.key);
      const pending = mode.startsWith('单删')
        ? vm.handleDelete(item)
        : vm.handleBatchDelete();
      expect(mocks.confirm).toHaveBeenCalledOnce();
      if (mode === '单删换人' || mode === '批删重登') {
        mocks.capture.mockReturnValue({
          generation: 'second',
          token: 'next',
          userId: mode === '单删换人' ? '2' : '1',
        });
      }
      if (mode === '批删卸载') {
        app.unmount();
        mounted = false;
      }
      if (mode === '批删改选') {
        vm.toggleSelect(item.key);
        vm.toggleSelect('new.txt');
      }
      if (mode === '单删换库') await vm.handleConfigChange('2');
      if (mode === '批删取消') consent.reject('cancel');
      else consent.resolve();
      await pending;
      expect(mocks.remove).not.toHaveBeenCalled();
      if (mode === '批删成功') {
        expect(mocks.removeMany).toHaveBeenCalledExactlyOnceWith(
          '1',
          ['old.txt'],
          { __session: mocks.capture() },
        );
        expect(mocks.messageSuccess).toHaveBeenCalledOnce();
      } else {
        expect(mocks.removeMany).not.toHaveBeenCalled();
        expect(mocks.messageSuccess).not.toHaveBeenCalled();
      }
    } finally {
      if (mounted) app.unmount();
    }
  },
  10_000,
);

it('旧文件页的新建、改名和上传不能写入新身份', async () => {
  const state = createBrowserState();
  await state.loadConfigList();
  expect(state.configId.value).toBe('1');
  mocks.capture.mockReturnValue({
    generation: 'second',
    token: 'next',
    userId: '2',
  });
  const writes = await Promise.all([
    state.handleCreateDirectory('docs'),
    state.handleRenameItem('old.txt', 'new.txt'),
    state.handleUploadFile(new File(['content'], 'file.txt')),
  ]);
  expect(writes).toEqual([false, false, false]);
  expect(mocks.create).not.toHaveBeenCalled();
  expect(mocks.rename).not.toHaveBeenCalled();
  expect(mocks.upload).not.toHaveBeenCalled();
});

it.each(['同代', '重登', '换库'])(
  '弹窗和文件选择器固定打开时的会话与目录：%s',
  async (mode) => {
    const item = {
      isDirectory: false,
      key: 'old.txt',
      name: 'old.txt',
      size: 4,
    };
    mocks.list.mockResolvedValue({
      currentPrefix: '',
      isTruncated: false,
      nextMarker: '',
      objects: [item],
    });
    const owner = mocks.capture();
    const app = createApp(FileBrowser);
    const pinia = createPinia();
    app.use(pinia);
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes([
      'infra:file:config:query',
      'infra:file:create',
      'infra:file:update',
      'infra:file:upload',
    ]);
    await setupI18n(app);
    const host = document.createElement('div');
    app.mount(host);
    try {
      await vi.waitFor(() => expect(host.textContent).toContain('old.txt'));
      const vm = app._instance!.setupState as {
        confirmCreateFolder: () => Promise<void>;
        confirmRename: () => Promise<void>;
        handleBeforeUpload: (file: File) => Promise<boolean>;
        handleConfigChange: (id: string) => Promise<void>;
        newFolderName: string;
        openCreateFolder: () => void;
        openRenameDialog: (entry: typeof item) => void;
        renameNewName: string;
      };
      vm.openCreateFolder();
      vm.newFolderName = 'docs';
      vm.openRenameDialog(item);
      vm.renameNewName = 'new.txt';
      const file = new File(['sample'], 'sample.txt');
      const picker = host.querySelector('input[type="file"]')!;
      picker.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      if (mode === '换库') await vm.handleConfigChange('2');
      if (mode === '重登')
        mocks.capture.mockReturnValue({
          generation: 'next',
          token: 'next',
          userId: owner.userId,
        });
      await vm.confirmCreateFolder();
      await vm.confirmRename();
      await vm.handleBeforeUpload(file);
      if (mode === '同代') {
        const config = { __session: owner };
        expect(mocks.create).toHaveBeenCalledExactlyOnceWith(
          { configId: '1', directoryPath: 'docs/' },
          config,
        );
        expect(mocks.rename).toHaveBeenCalledExactlyOnceWith(
          { configId: '1', newName: 'new.txt', oldKey: item.key },
          config,
        );
        expect(mocks.upload).toHaveBeenCalledExactlyOnceWith(
          file,
          'private',
          undefined,
          '1',
          config,
        );
        expect(mocks.messageSuccess).toHaveBeenCalledTimes(3);
      } else {
        expect(mocks.create).not.toHaveBeenCalled();
        expect(mocks.rename).not.toHaveBeenCalled();
        expect(mocks.upload).not.toHaveBeenCalled();
        expect(mocks.messageSuccess).not.toHaveBeenCalled();
      }
    } finally {
      app.unmount();
    }
  },
  10_000,
);
