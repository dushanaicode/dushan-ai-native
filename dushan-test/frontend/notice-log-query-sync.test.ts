import { createApp, defineComponent, h, KeepAlive, nextTick } from 'vue';
import { createMemoryHistory, createRouter, RouterView } from 'vue-router';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import NoticeLogPage from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice-log/index.vue';

const { getNoticeLogPage, gridState, useVbenVxeGrid } = vi.hoisted(() => {
  const state = {
    formValues: {} as Record<string, unknown>,
    query: undefined as
      | ((
          ctx: { page: { currentPage: number; pageSize: number } },
          values: Record<string, unknown>,
        ) => Promise<unknown>)
      | undefined,
    setFieldValue: vi.fn(),
    submitForm: vi.fn(),
  };

  const mockUseVbenVxeGrid = vi.fn((options: any) => {
    state.formValues = {};
    state.query = options.gridOptions.proxyConfig.ajax.query;
    state.setFieldValue = vi.fn(async (field: string, value: unknown) => {
      state.formValues[field] = value || undefined;
    });
    state.submitForm = vi.fn(async () => {
      await state.query?.(
        { page: { currentPage: 1, pageSize: 10 } },
        { ...state.formValues },
      );
    });
    const Grid = defineComponent({
      name: 'MockGrid',
      setup() {
        return () => h('div', { class: 'mock-grid' });
      },
    });
    return [
      Grid,
      {
        formApi: {
          setFieldValue: state.setFieldValue,
          submitForm: state.submitForm,
        },
      },
    ];
  });

  return {
    getNoticeLogPage: vi.fn(),
    gridState: state,
    useVbenVxeGrid: mockUseVbenVxeGrid,
  };
});

vi.mock('#/adapter/vxe-table', () => ({
  ACTION_ICON: { VIEW: 'view' },
  TableAction: () => null,
  useVbenVxeGrid,
}));
vi.mock('#/api/system/notification/notice-log', () => ({ getNoticeLogPage }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));
vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({
    setup(_props, { slots }) {
      return () => h('div', slots.default?.());
    },
  }),
  useVbenModal: () => [() => null, { open: vi.fn(), setData: vi.fn() }],
}));

beforeEach(() => {
  vi.clearAllMocks();
  getNoticeLogPage.mockResolvedValue({ items: [], total: 0 });
});

afterAll(() => vi.dynamicImportSettled());

async function mountWithKeepAlive(initialPath: string) {
  const OtherPage = defineComponent({
    name: 'OtherPage',
    setup() {
      return () => h('div', 'other');
    },
  });
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { component: NoticeLogPage, name: 'SystemNoticeLog', path: '/notice-log' },
      { component: OtherPage, name: 'OtherPage', path: '/other' },
    ],
  });
  await router.push(initialPath);
  await router.isReady();

  const Root = defineComponent({
    setup() {
      return () =>
        h(RouterView, null, {
          default: ({ Component }: { Component: any }) =>
            h(KeepAlive, null, Component ? [h(Component)] : []),
        });
    },
  });

  const app = createApp(Root);
  app.use(router);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
    router.options.history.destroy();
  });
  return { router };
}

it('KeepAlive 缓存下再次携带新 noticeId 或无参切回推送日志时同步筛选并刷新，离开时不误触发', async () => {
  const { router } = await mountWithKeepAlive('/notice-log?noticeId=101');

  await vi.waitFor(() => {
    expect(getNoticeLogPage).toHaveBeenCalledTimes(1);
  });
  expect(getNoticeLogPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ noticeId: '101' }),
  );

  // 切回通知管理页，不应在失活状态误发请求
  await router.push('/other');
  await nextTick();
  expect(getNoticeLogPage).toHaveBeenCalledTimes(1);

  // 再次从通知管理点击另一条通知的推送日志
  await router.push('/notice-log?noticeId=202');
  await nextTick();
  await vi.waitFor(() => {
    expect(getNoticeLogPage).toHaveBeenCalledTimes(2);
  });
  expect(gridState.setFieldValue).toHaveBeenLastCalledWith('noticeId', '202');
  expect(getNoticeLogPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ noticeId: '202' }),
  );

  // 当前页活跃态直接变更路由 query
  await router.push('/notice-log?noticeId=303');
  await nextTick();
  await vi.waitFor(() => {
    expect(getNoticeLogPage).toHaveBeenCalledTimes(3);
  });
  expect(getNoticeLogPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ noticeId: '303' }),
  );

  // 离开后从左侧菜单无参重新进入，应清空筛选条件并刷新
  await router.push('/other');
  await nextTick();
  await router.push('/notice-log');
  await nextTick();
  await vi.waitFor(() => {
    expect(getNoticeLogPage).toHaveBeenCalledTimes(4);
  });
  expect(getNoticeLogPage.mock.lastCall?.[0]?.noticeId).toBeUndefined();
});
