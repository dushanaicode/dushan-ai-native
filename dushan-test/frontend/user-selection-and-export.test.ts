import { createApp, defineComponent, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import {
  afterAll,
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';

import UserManagementPage from '#/views/system/user/index.vue';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const stubs = vi.hoisted(() => ({
  ajaxQuery: undefined as
    | undefined
    | ((
        ctx: { page: { currentPage: number; pageSize: number } },
        formValues: Record<string, unknown>,
      ) => Promise<{ items: any[]; total: number }>),
  clearCheckboxReserve: vi.fn(),
  clearCheckboxRow: vi.fn(),
  deleteUserList: vi.fn(),
  exportModalOpen: vi.fn(),
  exportModalSetData: vi.fn(),
  exportModalMounted: true,
  getExportUserFields: vi.fn(),
  getUserPage: vi.fn(),
  gridEvents: undefined as undefined | Record<string, (...args: any[]) => void>,
  gridQuery: vi.fn(),
  gridReload: vi.fn(),
  isQueryBusy: vi.fn(() => false),
  messageError: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  toolbarActions: [] as any[],
}));

vi.mock('@vben/common-ui', async () => {
  const { defineComponent: def, h: create } = await import('vue');
  return {
    Page: def({
      name: 'MockPage',
      setup(_props, { slots }) {
        return () => create('div', { class: 'mock-page' }, slots.default?.());
      },
    }),
    confirm: vi.fn(async () => undefined),
    useVbenModal: () => [
      def({ name: 'MockModal', setup: () => () => null }),
      { open: vi.fn(), setData: vi.fn().mockReturnThis() },
    ],
  };
});
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('@vben/utils', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    isEmpty: (val: unknown) => !Array.isArray(val) || val.length === 0,
  };
});
vi.mock('#/api/request', () => ({
  anonymousClient: { get: vi.fn(async () => ({ maxBytes: 72, minLength: 8 })) },
  requestClient: { download: vi.fn(), get: vi.fn(async () => []), post: vi.fn(), put: vi.fn() },
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '开启',
    getDictOptions: () => [],
  }),
}));
vi.mock('#/api/system/user', () => ({
  deleteUser: vi.fn(async () => true),
  deleteUserList: stubs.deleteUserList,
  exportUser: vi.fn(),
  getExportUserFields: stubs.getExportUserFields,
  getUserPage: stubs.getUserPage,
  updateUserStatus: vi.fn(async () => true),
}));
vi.mock('#/components', async () => {
  const { defineComponent: def } = await import('vue');
  return {
    useExportModal: () => ({
      ExportModal: def({
        name: 'MockExportModal',
        setup(_props, { expose }) {
          if (stubs.exportModalMounted) {
            expose({
              open: stubs.exportModalOpen,
              setData: stubs.exportModalSetData,
            });
          }
          return () => null;
        },
      }),
    }),
  };
});
vi.mock('#/views/system/user/modules/dept-tree.vue', async () => {
  const { defineComponent: def, h: create } = await import('vue');
  return {
    default: def({
      name: 'MockDeptTree',
      emits: ['select'],
      setup(_props, { emit }) {
        return () =>
          create(
            'button',
            {
              class: 'mock-select-dept-b',
              type: 'button',
              onClick: () => emit('select', { id: '200', name: '部门B' }),
            },
            '切到部门B',
          );
      },
    }),
  };
});
vi.mock('#/views/system/user/modules/form.vue', () => ({
  default: defineComponent({ name: 'MockUserForm', setup: () => () => null }),
}));
vi.mock('#/views/system/user/modules/reset-password-form.vue', () => ({
  default: defineComponent({ name: 'MockResetForm', setup: () => () => null }),
}));
vi.mock('#/views/system/user/modules/assign-role-form.vue', () => ({
  default: defineComponent({ name: 'MockAssignRole', setup: () => () => null }),
}));
vi.mock('#/views/system/user/modules/import-form.vue', () => ({
  default: defineComponent({ name: 'MockImportForm', setup: () => () => null }),
}));
vi.mock('#/adapter/vxe-table', async () => {
  const { defineComponent: def, h: create } = await import('vue');
  const { StaleProxyQueryError } = await import(
    '../../dushan-frontend/packages/effects/plugins/src/vxe-table/api'
  );
  return {
    ACTION_ICON: {
      ADD: 'add',
      DELETE: 'delete',
      DOWNLOAD: 'download',
      EDIT: 'edit',
      UPLOAD: 'upload',
    },
    StaleProxyQueryError,
    TableAction: def({
      name: 'MockTableAction',
      props: ['actions'],
      setup(props) {
        return () => {
          stubs.toolbarActions = props.actions ?? [];
          return create(
            'div',
            { class: 'mock-table-actions' },
            (props.actions ?? []).map((action: any) =>
              create(
                'button',
                {
                  class: `action-${action.label}`,
                  disabled: Boolean(action.disabled),
                  type: 'button',
                  onClick: () => {
                    if (action.onClick) action.onClick();
                    if (action.popConfirm?.confirm) action.popConfirm.confirm();
                  },
                },
                action.label,
              ),
            ),
          );
        };
      },
    }),
    useVbenVxeGrid: (options: any) => {
      stubs.ajaxQuery = options.gridOptions?.proxyConfig?.ajax?.query;
      stubs.gridEvents = options.gridEvents;
      const api = {
        formApi: { getValues: vi.fn(async () => ({})) },
        grid: {
          clearCheckboxReserve: stubs.clearCheckboxReserve,
          clearCheckboxRow: stubs.clearCheckboxRow,
        },
        isQueryBusy: stubs.isQueryBusy,
        query: stubs.gridQuery,
        reload: stubs.gridReload,
      };
      const Grid = def({
        name: 'MockUserGrid',
        setup(_props, { slots }) {
          return () => create('div', { class: 'mock-user-grid' }, slots['toolbar-tools']?.());
        },
      });
      return [Grid, api];
    },
  };
});

const cleanups: Array<() => void> = [];

async function mountPage() {
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(UserManagementPage);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await nextTick();
  return host;
}

beforeEach(() => {
  vi.resetAllMocks();
  stubs.exportModalMounted = true;
  stubs.toolbarActions = [];
  stubs.deleteUserList.mockResolvedValue(1);
  stubs.getExportUserFields.mockResolvedValue([{ field: 'username', title: '账号' }]);
  stubs.getUserPage.mockResolvedValue({
    items: [
      { id: '1', nickname: '甲', status: 1, username: 'user1' },
      { id: '2', nickname: '乙', status: 1, username: 'user2' },
    ],
    total: 2,
  });
  stubs.isQueryBusy.mockReturnValue(false);
  stubs.gridQuery.mockImplementation(async () => {
    if (stubs.ajaxQuery) {
      await stubs.ajaxQuery({ page: { currentPage: 1, pageSize: 10 } }, {});
    }
  });
  stubs.gridReload.mockImplementation(async () => {
    if (stubs.ajaxQuery) {
      await stubs.ajaxQuery({ page: { currentPage: 1, pageSize: 10 } }, {});
    }
  });
  vi.spyOn(ElMessage, 'error').mockImplementation(stubs.messageError as any);
  vi.spyOn(ElMessage, 'success').mockImplementation(stubs.messageSuccess as any);
  vi.spyOn(ElMessage, 'warning').mockImplementation(stubs.messageWarning as any);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('用户列表跨页跨部门选择清理与导出弹窗就绪校验', () => {
  it('翻页或切换部门后清空旧勾选，批量删除不会作用到上一页或旧部门行', async () => {
    const host = await mountPage();

    // 第 1 页加载并勾选行 1
    await stubs.ajaxQuery!({ page: { currentPage: 1, pageSize: 10 } }, {});
    stubs.gridEvents!.checkboxChange!({ records: [{ id: '1' }] });
    await nextTick();

    const batchBtn = () =>
      host.querySelector<HTMLButtonElement>('.action-ui\\.actionTitle\\.deleteBatch')!;
    expect(batchBtn().disabled).toBe(false);

    // 切到第 2 页（返回行 3）
    stubs.getUserPage.mockResolvedValueOnce({
      items: [{ id: '3', nickname: '丙', status: 1, username: 'user3' }],
      total: 3,
    });
    await stubs.ajaxQuery!({ page: { currentPage: 2, pageSize: 10 } }, {});
    await nextTick();

    expect(stubs.clearCheckboxRow).toHaveBeenCalled();
    expect(batchBtn().disabled).toBe(true);

    // 即使外部注入旧行勾选记录（行 1 不在当前可见行集合内），批删也必须拒绝且零删除
    stubs.gridEvents!.checkboxChange!({ records: [{ id: '1' }] });
    await nextTick();
    expect(batchBtn().disabled).toBe(true);

    // 勾选当前页真实可见行 3 后，切换部门同样必须清空选择
    stubs.gridEvents!.checkboxChange!({ records: [{ id: '3' }] });
    await nextTick();
    expect(batchBtn().disabled).toBe(false);

    stubs.getUserPage.mockResolvedValueOnce({
      items: [{ id: '4', nickname: '丁', status: 1, username: 'user4' }],
      total: 1,
    });
    host.querySelector<HTMLButtonElement>('.mock-select-dept-b')!.click();
    await vi.waitFor(() => expect(stubs.gridReload).toHaveBeenCalled(), {
      timeout: 5000,
    });
    await nextTick();
    expect(batchBtn().disabled).toBe(true);

    // 勾选当前部门可见行 4 后批删，只删除 ['4']
    stubs.gridEvents!.checkboxChange!({ records: [{ id: '4' }] });
    await nextTick();
    batchBtn().click();
    await vi.waitFor(
      () =>
        expect(stubs.deleteUserList).toHaveBeenCalledExactlyOnceWith(['4'], {
          __session: signedInSession,
        }),
      { timeout: 5000 },
    );

    // 切部门且新查询在途未返回时，尝试重新勾选旧行 4 必须被拒绝且零删除
    stubs.deleteUserList.mockClear();
    stubs.gridReload.mockImplementationOnce(() => new Promise(() => {}));
    host.querySelector<HTMLButtonElement>('.mock-select-dept-b')!.click();
    await nextTick();
    stubs.gridEvents!.checkboxChange!({ records: [{ id: '4' }] });
    await nextTick();
    expect(batchBtn().disabled).toBe(true);
    batchBtn().click();
    await nextTick();
    expect(stubs.deleteUserList).not.toHaveBeenCalled();
  });

  it('导出弹窗引用缺失时显式提示无法打开导出，就绪时正常写入并打开', async () => {
    const host = await mountPage();

    // 就绪路径
    const exportBtn = host.querySelector<HTMLButtonElement>('[class~="action-utils.export.title"]')!;
    exportBtn.click();
    await vi.waitFor(() => expect(stubs.exportModalOpen).toHaveBeenCalledOnce());
    expect(stubs.exportModalSetData).toHaveBeenCalledOnce();

    // 异步返回期间弹窗卸载/未就绪路径
    stubs.exportModalOpen.mockClear();
    stubs.exportModalSetData.mockClear();
    let resolveFields!: (val: any) => void;
    stubs.getExportUserFields.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveFields = resolve;
      }),
    );

    const exportBtn2 = host.querySelector<HTMLButtonElement>('[class~="action-utils.export.title"]')!;
    exportBtn2.click();
    // 卸载页面使 exportTableRef 变为 null
    for (const cleanup of cleanups.splice(0)) cleanup();
    resolveFields([{ field: 'username', title: '账号' }]);

    await vi.waitFor(() =>
      expect(stubs.messageError).toHaveBeenCalledWith(
        'page.system.common.exportNotReady',
      ),
    );
    expect(stubs.exportModalSetData).not.toHaveBeenCalled();
    expect(stubs.exportModalOpen).not.toHaveBeenCalled();
  });
});
