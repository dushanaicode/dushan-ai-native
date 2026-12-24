import { createApp, defineComponent, h, nextTick, ref } from 'vue';

import { useUserStore } from '@vben/stores';

import { ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { setupI18n } from '#/locales';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const mocks = vi.hoisted(() => ({
  deleteMq: vi.fn(),
  getMqPage: vi.fn(),
  getOnlineList: vi.fn(),
  isMobileWeb: vi.fn(() => true),
  isQrLoginEnabled: vi.fn(),
  updateWatermark: vi.fn(async () => {}),
  destroyWatermark: vi.fn(),
  capturedUserDropdownMenus: [] as Array<{ handler: () => void; text: string }>,
  capturedMqGridEvents: null as null | {
    checkboxChange?: (event: { records: any[] }) => void;
  },
  capturedMqClearCheckboxReserve: vi.fn(),
  capturedMqClearCheckboxRow: vi.fn(),
  capturedMqToolbarActions: [] as any[],
  capturedMqQuerySpy: vi.fn(),
  capturedOnlineQueryFn: null as
    | null
    | ((params: any, formValues: any) => Promise<any>),
}));

vi.mock('#/api/infra/mq', () => ({
  deleteMq: mocks.deleteMq,
  exportMq: vi.fn(),
  getExportMqFields: vi.fn(async () => []),
  getMqPage: mocks.getMqPage,
}));

vi.mock('#/api/infra/online', () => ({
  forceLogout: vi.fn(async () => true),
  getOnlineList: mocks.getOnlineList,
}));

vi.mock('#/api/core/qr-login', () => ({
  isQrLoginEnabled: mocks.isQrLoginEnabled,
}));

vi.mock('#/services/qr-login', () => ({
  isMobileWeb: mocks.isMobileWeb,
}));

vi.mock('#/services/realtime', () => ({
  useRealtime: () => undefined,
}));

vi.mock('#/services/doc-links', () => ({
  buildDocUrl: (base: string) => base,
  projectLinks: {
    feedback: 'https://example.com/feedback',
    github: 'https://example.com/github',
    issues: 'https://example.com/issues',
    mirror: 'https://example.com/mirror',
  },
  useDocLinkConfig: () => ({ deepDiveSite: '', docSite: '' }),
}));

vi.mock('#/store', () => ({
  useAuthStore: () => ({ logout: vi.fn() }),
}));

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>();
  return {
    ...actual,
    useRouter: () => ({
      currentRoute: ref({ name: 'InfraMq' }),
      getRoutes: () => [],
      push: vi.fn(),
    }),
  };
});

vi.mock('@vben/hooks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@vben/hooks')>();
  return {
    ...actual,
    useWatermark: () => ({
      destroyWatermark: mocks.destroyWatermark,
      updateWatermark: mocks.updateWatermark,
    }),
  };
});

vi.mock('../../dushan-frontend/packages/effects/layouts/src/index', () => ({
  BasicLayout: defineComponent({
    name: 'BasicLayoutStub',
    setup(_props, { slots }) {
      return () => h('div', [slots['user-dropdown']?.()]);
    },
  }),
  LockScreen: { render: () => null },
  UserDropdown: defineComponent({
    name: 'UserDropdownStub',
    props: {
      menus: { default: () => [], type: Array },
    },
    setup(props) {
      return () => {
        mocks.capturedUserDropdownMenus = props.menus as Array<{
          handler: () => void;
          text: string;
        }>;
        return h(
          'div',
          mocks.capturedUserDropdownMenus.map((menu) =>
            h('button', { onClick: menu.handler }, menu.text),
          ),
        );
      };
    },
  }),
}));

vi.mock('#/views/_core/authentication/login.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/components/notification-center.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/components/readonly-demo-badge.vue', () => ({
  default: { render: () => null },
}));

vi.mock('#/adapter/vxe-table', () => ({
  ACTION_ICON: {
    ADD: 'add',
    DELETE: 'delete',
    DOWNLOAD: 'download',
    EDIT: 'edit',
    LOG: 'log',
    VIEW: 'view',
  },
  TableAction: defineComponent({
    name: 'TableActionStub',
    props: {
      actions: { default: () => [], type: Array },
    },
    setup(props) {
      return () => {
        mocks.capturedMqToolbarActions = props.actions as any[];
        return h('div');
      };
    },
  }),
  useVbenVxeGrid: (options: any) => {
    if (options.gridEvents?.checkboxChange) {
      mocks.capturedMqGridEvents = options.gridEvents;
    }
    if (options.gridOptions?.proxyConfig?.ajax?.query) {
      mocks.capturedOnlineQueryFn = options.gridOptions.proxyConfig.ajax.query;
    }
    const Grid = defineComponent({
      name: 'GridStub',
      setup(_props, { slots }) {
        return () => h('div', [slots['toolbar-tools']?.()]);
      },
    });
    return [
      Grid,
      {
        formApi: { getValues: vi.fn(async () => ({})) },
        grid: {
          clearCheckboxReserve: mocks.capturedMqClearCheckboxReserve,
          clearCheckboxRow: mocks.capturedMqClearCheckboxRow,
        },
        query: mocks.capturedMqQuerySpy,
      },
    ];
  },
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  mocks.capturedUserDropdownMenus = [];
  mocks.capturedMqToolbarActions = [];
  mocks.capturedMqGridEvents = null;
  mocks.capturedOnlineQueryFn = null;
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('MQ 批删部分失败、顶栏扫码失败重试与在线用户过滤', () => {
  it('MQ 批删部分失败时逐项反馈成功与失败并刷新列表', async () => {
    const warningSpy = vi
      .spyOn(ElMessage, 'warning')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => warningSpy.mockRestore());

    mocks.deleteMq
      .mockResolvedValueOnce(true)
      .mockRejectedValueOnce(new Error('消费者仍在运行'))
      .mockResolvedValueOnce(true);

    const { default: MqPage } = await import('#/views/infra/mq/index.vue');
    const app = createApp(MqPage);
    app.use(createPinia());
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    mocks.capturedMqGridEvents?.checkboxChange?.({
      records: [
        { consumer: 'c1', id: '1', topic: 'topic.alpha' },
        { consumer: 'c2', id: '2', topic: 'topic.beta' },
        { consumer: 'c3', id: '3', topic: 'topic.gamma' },
      ],
    });
    await nextTick();

    const batchDeleteAction = mocks.capturedMqToolbarActions.find(
      (action) => action.popConfirm?.confirm,
    );
    expect(batchDeleteAction).toBeDefined();
    await batchDeleteAction.popConfirm.confirm();

    expect(mocks.deleteMq).toHaveBeenCalledTimes(3);
    expect(mocks.capturedMqQuerySpy).toHaveBeenCalledOnce();
    expect(mocks.capturedMqClearCheckboxRow).toHaveBeenCalled();
    expect(mocks.capturedMqClearCheckboxReserve).toHaveBeenCalled();
    expect(warningSpy).toHaveBeenCalledWith(
      expect.stringMatching(/成功 2 项.*失败 1 项.*topic\.beta/),
    );
    await nextTick();
    const updatedBatchDeleteAction = mocks.capturedMqToolbarActions.find(
      (action) => action.popConfirm?.confirm,
    );
    expect(updatedBatchDeleteAction?.disabled).toBe(true);
  });

  it('MQ 批删全部失败时同样清空勾选、刷新列表并如实报错', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    mocks.deleteMq
      .mockRejectedValueOnce(new Error('服务超时'))
      .mockRejectedValueOnce(new Error('消费者占用中'));

    const { default: MqPage } = await import('#/views/infra/mq/index.vue');
    const app = createApp(MqPage);
    app.use(createPinia());
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    mocks.capturedMqGridEvents?.checkboxChange?.({
      records: [
        { consumer: 'c1', id: '11', topic: 'topic.one' },
        { consumer: 'c2', id: '12', topic: 'topic.two' },
      ],
    });
    await nextTick();

    const batchDeleteAction = mocks.capturedMqToolbarActions.find(
      (action) => action.popConfirm?.confirm,
    );
    expect(batchDeleteAction?.disabled).toBe(false);
    await batchDeleteAction!.popConfirm.confirm();
    await nextTick();

    expect(mocks.deleteMq).toHaveBeenCalledTimes(2);
    expect(mocks.capturedMqQuerySpy).toHaveBeenCalledOnce();
    expect(mocks.capturedMqClearCheckboxRow).toHaveBeenCalled();
    expect(mocks.capturedMqClearCheckboxReserve).toHaveBeenCalled();
    expect(errorSpy).toHaveBeenCalledWith(
      expect.stringMatching(/批量删除失败.*2 项.*topic\.one.*topic\.two/),
    );
    const afterAction = mocks.capturedMqToolbarActions.find(
      (action) => action.popConfirm?.confirm,
    );
    expect(afterAction?.disabled).toBe(true);
  });

  it('顶栏扫码能力请求失败时展示可重试入口而非伪装为关闭', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    mocks.isMobileWeb.mockReturnValue(true);
    mocks.isQrLoginEnabled
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce(true);

    const { default: BasicLayoutPage } = await import('#/layouts/basic.vue');
    const pinia = createPinia();
    const userStore = useUserStore(pinia);
    userStore.setUserInfo(null);

    const app = createApp(BasicLayoutPage);
    app.use(pinia);
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    await vi.waitFor(
      () =>
        expect(
          mocks.capturedUserDropdownMenus.some((item) =>
            item.text.includes('重试'),
          ),
        ).toBe(true),
      { timeout: 5000 },
    );

    const retryEntry = mocks.capturedUserDropdownMenus.find((item) =>
      item.text.includes('重试'),
    )!;
    retryEntry.handler();

    await vi.waitFor(
      () =>
        expect(
          mocks.capturedUserDropdownMenus.some(
            (item) => item.text === '扫一扫',
          ),
        ).toBe(true),
      { timeout: 5000 },
    );
    expect(mocks.isQrLoginEnabled).toHaveBeenCalledTimes(2);
  });

  it('在线用户列表查询前裁剪 ipaddr 与 userName 空白字符', async () => {
    mocks.getOnlineList.mockResolvedValueOnce({ items: [], total: 0 });
    const { default: OnlinePage } =
      await import('#/views/infra/online/index.vue');
    const app = createApp(OnlinePage);
    app.use(createPinia());
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    expect(mocks.capturedOnlineQueryFn).not.toBeNull();
    await mocks.capturedOnlineQueryFn!(
      { page: { currentPage: 1, pageSize: 10 } },
      { ipaddr: '  127.0.0.1  ', userName: '   ' },
    );
    expect(mocks.getOnlineList).toHaveBeenCalledWith({
      ipaddr: '127.0.0.1',
      page: 1,
      pageSize: 10,
      userName: undefined,
    });
  });
});
