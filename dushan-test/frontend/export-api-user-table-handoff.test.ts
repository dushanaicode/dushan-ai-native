import { createApp, defineComponent, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import { afterAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { StaleProxyQueryError } from '#/adapter/vxe-table';
import { setupI18n } from '#/locales';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const mocks = vi.hoisted(() => ({
  clearCheckboxReserve: vi.fn(),
  clearCheckboxRow: vi.fn(),
  deleteUserList: vi.fn(async () => 1),
  getExportUserFields: vi.fn(async () => [{ field: 'id', title: '编号' }]),
  getUserPage: vi.fn(),
  gridEvents: null as null | {
    checkboxAll?: (event: { records: any[] }) => void;
    checkboxChange?: (event: { records: any[] }) => void;
  },
  isQueryBusy: vi.fn(() => false),
  queryFn: null as null | ((params: any, formValues: any) => Promise<any>),
  reload: vi.fn(async () => {}),
  query: vi.fn(async () => {}),
  selectDept: null as null | ((dept?: { id: string; name: string }) => void),
  toolbarActions: [] as any[],
}));

vi.mock('#/api/system/user', () => ({
  deleteUser: vi.fn(),
  deleteUserList: mocks.deleteUserList,
  exportUser: vi.fn(),
  getExportUserFields: mocks.getExportUserFields,
  getUserPage: mocks.getUserPage,
  updateUserStatus: vi.fn(),
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: (_type: string, value: unknown) => String(value),
    getDictOptions: () => [],
  }),
}));

vi.mock('#/views/system/user/modules/dept-tree.vue', () => ({
  default: defineComponent({
    name: 'DeptTreeStub',
    emits: ['select'],
    setup(_props, { emit }) {
      mocks.selectDept = (dept) => emit('select', dept);
      return () => h('div', { class: 'dept-tree-stub' });
    },
  }),
}));

vi.mock('#/views/system/user/modules/form.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/views/system/user/modules/reset-password-form.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/views/system/user/modules/assign-role-form.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/views/system/user/modules/import-form.vue', () => ({
  default: { render: () => null },
}));

vi.mock('#/adapter/vxe-table', async (importOriginal) => {
  const actual = await importOriginal<typeof import('#/adapter/vxe-table')>();
  return {
    ...actual,
    TableAction: defineComponent({
      name: 'TableActionStub',
      props: { actions: { default: () => [], type: Array } },
      setup(props) {
        return () => {
          mocks.toolbarActions = props.actions as any[];
          return h('div');
        };
      },
    }),
    useVbenVxeGrid: (options: any) => {
      mocks.queryFn = options.gridOptions.proxyConfig.ajax.query;
      mocks.gridEvents = options.gridEvents ?? null;
      const Grid = defineComponent({
        name: 'UserGridStub',
        setup(_props, { slots }) {
          return () => h('div', [slots['toolbar-tools']?.()]);
        },
      });
      return [
        Grid,
        {
          formApi: { getValues: vi.fn(async () => ({})) },
          grid: {
            clearCheckboxReserve: mocks.clearCheckboxReserve,
            clearCheckboxRow: mocks.clearCheckboxRow,
          },
          isQueryBusy: mocks.isQueryBusy,
          query: mocks.query,
          reload: mocks.reload,
        },
      ];
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  mocks.isQueryBusy.mockReturnValue(false);
  mocks.queryFn = null;
  mocks.gridEvents = null;
  mocks.selectDept = null;
  mocks.toolbarActions = [];
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('用户页交接表格层陈旧响应与忙态保护', () => {
  it('切部门期间旧查询返回时抛出 StaleProxyQueryError 而非返回空页闪空', async () => {
    const first = Promise.withResolvers<any>();
    const second = Promise.withResolvers<any>();
    mocks.getUserPage
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(second.promise);

    const { default: UserPage } = await import(
      '#/views/system/user/index.vue'
    );
    const app = createApp(UserPage);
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

    expect(mocks.queryFn).not.toBeNull();
    expect(mocks.selectDept).not.toBeNull();

    const firstQuery = mocks.queryFn!({ page: { currentPage: 1, pageSize: 10 } }, {});
    mocks.selectDept!({ id: 'dept-2', name: '研发部' });
    expect(mocks.reload).toHaveBeenCalledOnce();

    const secondQuery = mocks.queryFn!(
      { page: { currentPage: 1, pageSize: 10 } },
      {},
    );
    first.resolve({ items: [{ id: 'old-1' }], total: 1 });
    await expect(firstQuery).rejects.toBeInstanceOf(StaleProxyQueryError);

    second.resolve({ items: [{ id: 'new-2' }], total: 1 });
    await expect(secondQuery).resolves.toEqual({
      items: [{ id: 'new-2' }],
      total: 1,
    });
  });

  it('表格忙态下点击导出直接提示等待且不拉取导出字段', async () => {
    const warningSpy = vi
      .spyOn(ElMessage, 'warning')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => warningSpy.mockRestore());

    mocks.isQueryBusy.mockReturnValue(true);
    const { default: UserPage } = await import(
      '#/views/system/user/index.vue'
    );
    const app = createApp(UserPage);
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

    const exportAction = mocks.toolbarActions.find(
      (action) => action.icon === 'lucide:download',
    );
    expect(exportAction).toBeDefined();
    await exportAction.onClick();

    expect(mocks.getExportUserFields).not.toHaveBeenCalled();
    expect(warningSpy).toHaveBeenCalledWith(expect.stringContaining('正在加载'));
  });

  it('切部门后新查询未返回或失败时，旧部门可见行立即失效且重新勾选被拒绝、零删除；查询成功后再次清空勾选', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    const deptB = Promise.withResolvers<any>();
    mocks.getUserPage
      .mockResolvedValueOnce({
        items: [
          { id: 'u-dept-a-1', username: 'userA1' },
          { id: 'u-dept-a-2', username: 'userA2' },
        ],
        total: 2,
      })
      .mockReturnValueOnce(deptB.promise)
      .mockRejectedValueOnce(new Error('部门C查询失败'));

    const { default: UserPage } = await import(
      '#/views/system/user/index.vue'
    );
    const app = createApp(UserPage);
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

    // 部门 A 加载完成
    await mocks.queryFn!({ page: { currentPage: 1, pageSize: 10 } }, {});
    mocks.gridEvents!.checkboxChange!({ records: [{ id: 'u-dept-a-1' }] });
    await nextTick();

    const getBatchDeleteAction = () =>
      mocks.toolbarActions.find((action) => action.popConfirm?.confirm);
    expect(getBatchDeleteAction()?.disabled).toBe(false);

    // 切换到部门 B，但部门 B 查询尚未返回
    mocks.selectDept!({ id: 'dept-b', name: '部门B' });
    await nextTick();
    expect(getBatchDeleteAction()?.disabled).toBe(true);

    // 表格视图尚未替换时用户重新勾选旧部门行 u-dept-a-1，必须被拒绝
    mocks.gridEvents!.checkboxChange!({ records: [{ id: 'u-dept-a-1' }] });
    await nextTick();
    expect(getBatchDeleteAction()?.disabled).toBe(true);

    await getBatchDeleteAction()!.popConfirm.confirm();
    expect(mocks.deleteUserList).not.toHaveBeenCalled();

    // 发起部门 B 查询并在返回后验证再次清空勾选（query 前 1 次 + 响应后 1 次）
    mocks.clearCheckboxRow.mockClear();
    const deptBQuery = mocks.queryFn!(
      { page: { currentPage: 1, pageSize: 10 } },
      {},
    );
    deptB.resolve({
      items: [{ id: 'u-dept-b-1', username: 'userB1' }],
      total: 1,
    });
    await deptBQuery;
    expect(mocks.clearCheckboxRow).toHaveBeenCalledTimes(2);

    // 切换到部门 C 且查询失败时，部门 B 的旧行 u-dept-b-1 也必须失效
    mocks.selectDept!({ id: 'dept-c', name: '部门C' });
    await expect(
      mocks.queryFn!({ page: { currentPage: 1, pageSize: 10 } }, {}),
    ).rejects.toThrow('部门C查询失败');
    mocks.gridEvents!.checkboxChange!({ records: [{ id: 'u-dept-b-1' }] });
    await nextTick();
    expect(getBatchDeleteAction()?.disabled).toBe(true);
    await getBatchDeleteAction()!.popConfirm.confirm();
    expect(mocks.deleteUserList).not.toHaveBeenCalled();
  });
});
