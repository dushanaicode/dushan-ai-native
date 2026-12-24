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

import {
  createUser,
  updateUser,
} from '../../dushan-frontend/apps/web-ele/src/api/system/user';
import UserManagementPage from '#/views/system/user/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

interface Deferred<T> {
  promise: Promise<T>;
  reject: (reason?: unknown) => void;
  resolve: (value: T) => void;
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

const stubs = vi.hoisted(() => ({
  ajaxConfig: undefined as any,
  clearCheckboxReserve: vi.fn(),
  clearCheckboxRow: vi.fn(),
  exportModalOpen: vi.fn(),
  exportModalSetData: vi.fn(),
  getExportUserFields: vi.fn(),
  getUserPage: vi.fn(),
  gridEvents: undefined as any,
  messageError: vi.fn(),
  messageWarning: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  renderedRows: [] as any[],
  tableLoading: false,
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
  requestClient: {
    delete: vi.fn(),
    download: vi.fn(),
    get: vi.fn(async () => []),
    post: stubs.post,
    put: stubs.put,
  },
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '开启',
    getDictOptions: () => [],
  }),
}));
vi.mock('#/api/system/user', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    deleteUser: vi.fn(async () => true),
    deleteUserList: vi.fn(async () => 1),
    exportUser: vi.fn(),
    getExportUserFields: stubs.getExportUserFields,
    getUserPage: stubs.getUserPage,
    updateUserStatus: vi.fn(async () => true),
  };
});
vi.mock('#/components', async () => {
  const { defineComponent: def } = await import('vue');
  return {
    useExportModal: () => ({
      ExportModal: def({
        name: 'MockExportModal',
        setup(_props, { expose }) {
          expose({
            open: stubs.exportModalOpen,
            setData: stubs.exportModalSetData,
          });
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
          create('div', { class: 'mock-dept-tree' }, [
            create(
              'button',
              {
                class: 'select-dept-a',
                type: 'button',
                onClick: () => emit('select', { id: '100', name: '部门A' }),
              },
              '部门A',
            ),
            create(
              'button',
              {
                class: 'select-dept-b',
                type: 'button',
                onClick: () => emit('select', { id: '200', name: '部门B' }),
              },
              '部门B',
            ),
            create(
              'button',
              {
                class: 'select-dept-c',
                type: 'button',
                onClick: () => emit('select', { id: '300', name: '部门C' }),
              },
              '部门C',
            ),
            create(
              'button',
              {
                class: 'select-dept-all',
                type: 'button',
                onClick: () => emit('select'),
              },
              '全部',
            ),
          ]);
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
  const {
    StaleProxyQueryError,
    VxeGridApi,
  } = await import('../../dushan-frontend/packages/effects/plugins/src/vxe-table/api');
  const { extendProxyOptions } = await import(
    '../../dushan-frontend/packages/effects/plugins/src/vxe-table/extends'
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
        return () =>
          create(
            'div',
            { class: 'mock-table-actions' },
            (props.actions ?? []).map((action: any) =>
              create(
                'button',
                {
                  class: `action-${action.label}`,
                  disabled: Boolean(action.disabled),
                  type: 'button',
                  onClick: () => action.onClick?.(),
                },
                action.label,
              ),
            ),
          );
      },
    }),
    useVbenVxeGrid: (options: any) => {
      stubs.gridEvents = options.gridEvents;

      const api = new VxeGridApi(options);
      const formApi = { getValues: vi.fn(async () => ({})) };
      const gridInstance = {
        clearCheckboxReserve: stubs.clearCheckboxReserve,
        clearCheckboxRow: stubs.clearCheckboxRow,
        commitProxy: async (_code: string) => {
          const ajax = api.state?.gridOptions?.proxyConfig?.ajax as any;
          if (!ajax || typeof ajax.query !== 'function') {
            return;
          }
          if (stubs.tableLoading) {
            await nextTick();
            return;
          }
          stubs.tableLoading = true;
          try {
            const rest = await ajax.query(
              { page: { currentPage: 1, pageSize: 10 } },
              {},
            );
            stubs.tableLoading = false;
            stubs.renderedRows = rest?.items ?? [];
            await ajax.querySuccess?.(
              { page: { currentPage: 1, pageSize: 10 }, response: rest },
              {},
            );
          } catch (error) {
            stubs.tableLoading = false;
            await ajax.queryError?.(
              { page: { currentPage: 1, pageSize: 10 }, response: error },
              {},
            );
          }
        },
        getCurrentPage: () => 1,
        getPageSize: () => 10,
      };
      api.mount(gridInstance as any, formApi as any);
      extendProxyOptions(api, options.gridOptions ?? {}, () => ({}));
      stubs.ajaxConfig = api.state?.gridOptions?.proxyConfig?.ajax;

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
  stubs.tableLoading = false;
  stubs.renderedRows = [];
  stubs.getExportUserFields.mockResolvedValue([{ field: 'username', title: '账号' }]);
  stubs.post.mockResolvedValue('100');
  stubs.put.mockResolvedValue(true);
  vi.spyOn(ElMessage, 'error').mockImplementation(stubs.messageError as any);
  vi.spyOn(ElMessage, 'warning').mockImplementation(stubs.messageWarning as any);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('用户列表忙态切换部门保留最后查询与请求契约', () => {
  it('前一次部门查询在途时切换部门，结束后自动补发最后部门查询并保持导出归属一致', async () => {
    const deptADeferred = createDeferred<{ items: any[]; total: number }>();
    const deptBDeferred = createDeferred<{ items: any[]; total: number }>();
    stubs.getUserPage
      .mockReturnValueOnce(deptADeferred.promise)
      .mockReturnValueOnce(deptBDeferred.promise);

    const host = await mountPage();

    host.querySelector<HTMLButtonElement>('.select-dept-a')!.click();
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(1));
    expect(stubs.getUserPage.mock.calls[0]?.[0]).toMatchObject({ deptId: '100' });

    // 忙态期间连续切换部门 B、C，最后切回 B
    host.querySelector<HTMLButtonElement>('.select-dept-c')!.click();
    host.querySelector<HTMLButtonElement>('.select-dept-b')!.click();

    // 切换未完成时点击导出必须提示等待并阻止错配导出
    host.querySelector<HTMLButtonElement>('[class~="action-utils.export.title"]')!.click();
    await nextTick();
    expect(stubs.exportModalOpen).not.toHaveBeenCalled();
    expect(stubs.messageWarning).toHaveBeenCalled();

    // 部门 A 响应返回，不得被当作最终结果，并应自动触发部门 B 查询
    deptADeferred.resolve({
      items: [{ id: '11', nickname: '甲', status: 1, username: 'userA' }],
      total: 1,
    });
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(2));
    expect(stubs.getUserPage.mock.calls[1]?.[0]).toMatchObject({ deptId: '200' });

    deptBDeferred.resolve({
      items: [{ id: '22', nickname: '乙', status: 1, username: 'userB' }],
      total: 1,
    });
    await vi.waitFor(() => expect(stubs.renderedRows).toEqual([{ id: '22', nickname: '乙', status: 1, username: 'userB' }]));

    // 切换完成后导出参数与当前表格部门一致
    stubs.messageWarning.mockClear();
    host.querySelector<HTMLButtonElement>('[class~="action-utils.export.title"]')!.click();
    await vi.waitFor(() => expect(stubs.exportModalOpen).toHaveBeenCalledOnce());
    expect(stubs.exportModalSetData).toHaveBeenCalledWith(
      expect.objectContaining({
        searchParams: expect.objectContaining({ deptId: '200' }),
      }),
    );
  });

  it('前一次部门查询失败时仍执行忙态期间最后一次部门切换查询', async () => {
    const deptADeferred = createDeferred<{ items: any[]; total: number }>();
    const allDeferred = createDeferred<{ items: any[]; total: number }>();
    stubs.getUserPage
      .mockReturnValueOnce(deptADeferred.promise)
      .mockReturnValueOnce(allDeferred.promise);

    const host = await mountPage();

    host.querySelector<HTMLButtonElement>('.select-dept-a')!.click();
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(1));

    // 在途失败前切换到“全部”
    host.querySelector<HTMLButtonElement>('.select-dept-all')!.click();

    deptADeferred.reject(new Error('网络中断'));
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(2));
    expect(stubs.getUserPage.mock.calls[1]?.[0]?.deptId).toBeUndefined();

    allDeferred.resolve({
      items: [{ id: '99', nickname: '全部用户', status: 1, username: 'allUser' }],
      total: 1,
    });
    await vi.waitFor(() =>
      expect(stubs.renderedRows.map((row) => row.id)).toEqual(['99']),
    );
  });

  it('用户新增与修改 API 客户端入口显式拒绝越界主键与密码字段', async () => {
    await expect(
      createUser({
        id: '99',
        nickname: '非法新增',
        password: 'ValidPassword1!',
        username: 'alice01',
      } as any),
    ).rejects.toThrow(/主键|编号/);
    await expect(
      createUser({
        nickname: '无密码',
        password: '',
        username: 'alice02',
      }),
    ).rejects.toThrow(/密码/);

    await expect(
      updateUser({
        id: '',
        nickname: '无主键',
        username: 'alice03',
      }),
    ).rejects.toThrow(/编号|主键/);
    await expect(
      updateUser({
        id: '10',
        nickname: '带密码更新',
        password: 'NewPassword1!',
        username: 'alice04',
      } as any),
    ).rejects.toThrow(/密码/);

    expect(stubs.post).not.toHaveBeenCalled();
    expect(stubs.put).not.toHaveBeenCalled();
  });
});
