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

import { VxeGridApi } from '../../dushan-frontend/packages/effects/plugins/src/vxe-table/api';
import { extendProxyOptions } from '../../dushan-frontend/packages/effects/plugins/src/vxe-table/extends';

import { getSession, signedInSession } from './session-fixture';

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

const WAIT_TIMEOUT = 5_000;

const stubs = vi.hoisted(() => ({
  clearCheckboxReserve: vi.fn(),
  clearCheckboxRow: vi.fn(),
  confirmImpl: vi.fn(async () => undefined),
  deleteUser: vi.fn(),
  deleteUserList: vi.fn(),
  getExportUserFields: vi.fn(),
  getUserPage: vi.fn(),
  gridApi: undefined as undefined | VxeGridApi,
  gridEvents: undefined as undefined | Record<string, (...args: any[]) => void>,
  latestRowActionBindings: new Map<string, { actions: any[]; dropDownActions: any[] }>(),
  messageError: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  modalOpen: vi.fn(),
  modalSetData: vi.fn(),
  renderedRowsRef: undefined as undefined | { value: any[] },
  statusChangeHandler: undefined as
    | undefined
    | ((newStatus: number, row: any) => Promise<boolean>),
  tableLoading: false,
  toolbarActions: [] as any[],
  updateUserStatus: vi.fn(),
}));

vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src',
  async (importOriginal) => {
    const actual = await importOriginal<Record<string, unknown>>();
    const { defineComponent: def, h: create } = await import('vue');
    return {
      ...actual,
      Page: def({
        name: 'MockPage',
        setup(_props, { slots }) {
          return () => create('div', { class: 'mock-page' }, slots.default?.());
        },
      }),
      confirm: (...args: unknown[]) => stubs.confirmImpl(...args),
      useVbenModal: () => [
        def({ name: 'MockModal', setup: () => () => null }),
        {
          open: stubs.modalOpen,
          setData: (...args: unknown[]) => {
            stubs.modalSetData(...args);
            return { open: stubs.modalOpen };
          },
        },
      ],
    };
  },
);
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
    post: vi.fn(),
    put: vi.fn(),
  },
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '开启',
    getDictOptions: () => [],
  }),
}));
vi.mock('#/api/system/user', () => ({
  deleteUser: stubs.deleteUser,
  deleteUserList: stubs.deleteUserList,
  exportUser: vi.fn(),
  getExportUserFields: stubs.getExportUserFields,
  getUserPage: stubs.getUserPage,
  updateUserStatus: stubs.updateUserStatus,
}));
vi.mock('#/components', async () => {
  const { defineComponent: def } = await import('vue');
  return {
    useExportModal: () => ({
      ExportModal: def({
        name: 'MockExportModal',
        setup(_props, { expose }) {
          expose({ open: vi.fn(), setData: vi.fn() });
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
  const { defineComponent: def, h: create, ref: createRef } = await import('vue');
  const { StaleProxyQueryError, VxeGridApi: GridApiClass } = await import(
    '../../dushan-frontend/packages/effects/plugins/src/vxe-table/api'
  );
  const { extendProxyOptions: extendProxy } = await import(
    '../../dushan-frontend/packages/effects/plugins/src/vxe-table/extends'
  );
  const renderedRows = createRef<any[]>([]);
  stubs.renderedRowsRef = renderedRows;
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
      props: ['actions', 'dropDownActions'],
      setup(props, { attrs }) {
        return () => {
          const rowId = attrs['data-row-id'] as string | undefined;
          const actions = (props.actions ?? []) as any[];
          const dropDownActions = (props.dropDownActions ?? []) as any[];
          if (rowId) {
            stubs.latestRowActionBindings.set(rowId, {
              actions,
              dropDownActions,
            });
          } else {
            stubs.toolbarActions = actions;
          }
          return create(
            'div',
            { class: rowId ? `row-actions-${rowId}` : 'toolbar-actions' },
            [...actions, ...dropDownActions].map((action: any) =>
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
      stubs.gridEvents = options.gridEvents;
      const statusColumn = (options.gridOptions?.columns ?? []).find(
        (col: any) => col.field === 'status',
      );
      stubs.statusChangeHandler = statusColumn?.cellRender?.props?.change;

      const api = new GridApiClass(options);
      stubs.gridApi = api;
      const formApi = { getValues: vi.fn(async () => ({})) };
      const gridInstance = {
        clearCheckboxReserve: stubs.clearCheckboxReserve,
        clearCheckboxRow: stubs.clearCheckboxRow,
        commitProxy: async (_code: string) => {
          const ajax = api.state?.gridOptions?.proxyConfig?.ajax as any;
          if (!ajax || typeof ajax.query !== 'function') {
            return { status: false };
          }
          if (stubs.tableLoading) {
            await nextTick();
            return undefined;
          }
          stubs.tableLoading = true;
          try {
            const rest = await ajax.query(
              { page: { currentPage: 1, pageSize: 10 } },
              {},
            );
            stubs.tableLoading = false;
            renderedRows.value = rest?.items ?? [];
            await ajax.querySuccess?.(
              { page: { currentPage: 1, pageSize: 10 }, response: rest },
              {},
            );
            return { status: true };
          } catch (error) {
            stubs.tableLoading = false;
            await ajax.queryError?.(
              { page: { currentPage: 1, pageSize: 10 }, response: error },
              {},
            );
            return { status: false };
          }
        },
        getCurrentPage: () => 1,
        getPageSize: () => 10,
      };
      api.mount(gridInstance as any, formApi as any);
      extendProxy(api, options.gridOptions ?? {}, () => ({}));

      const Grid = def({
        name: 'MockUserGrid',
        setup(_props, { slots }) {
          return () =>
            create('div', { class: 'mock-user-grid' }, [
              slots['toolbar-tools']?.(),
              ...renderedRows.value.map((row) =>
                create(
                  'div',
                  { class: `mock-row-${row.id}`, key: row.id },
                  slots.actions?.({ row })?.map((vnode: any) =>
                    create(
                      'div',
                      { class: `row-slot-${row.id}` },
                      [
                        {
                          ...vnode,
                          props: { ...vnode.props, 'data-row-id': row.id },
                        },
                      ],
                    ),
                  ),
                ),
              ),
            ]);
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
  if (stubs.renderedRowsRef) stubs.renderedRowsRef.value = [];
  stubs.toolbarActions = [];
  stubs.latestRowActionBindings.clear();
  stubs.gridApi = undefined;
  stubs.statusChangeHandler = undefined;
  stubs.confirmImpl.mockResolvedValue(undefined);
  stubs.deleteUser.mockResolvedValue(true);
  stubs.deleteUserList.mockResolvedValue(1);
  stubs.updateUserStatus.mockResolvedValue(true);
  stubs.getExportUserFields.mockResolvedValue([
    { field: 'username', title: '账号' },
  ]);
  vi.spyOn(ElMessage, 'error').mockImplementation(stubs.messageError as any);
  vi.spyOn(ElMessage, 'success').mockImplementation(stubs.messageSuccess as any);
  vi.spyOn(ElMessage, 'warning').mockImplementation(stubs.messageWarning as any);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('表格代理返回结果区分成功、被淘汰与真实失败', () => {
  function createGridApiHarness(queryImpl: (...args: any[]) => Promise<any>) {
    let tableLoading = false;
    const api = new VxeGridApi({
      gridOptions: {
        proxyConfig: {
          ajax: {
            query: queryImpl,
          },
        },
      },
    });
    const gridInstance = {
      commitProxy: async (_code: string, params?: Record<string, any>) => {
        const ajax = api.state?.gridOptions?.proxyConfig?.ajax as any;
        if (tableLoading) {
          await nextTick();
          return undefined;
        }
        tableLoading = true;
        try {
          const rest = await ajax.query(
            { page: { currentPage: 1, pageSize: 10 } },
            params ?? {},
          );
          tableLoading = false;
          await ajax.querySuccess?.(
            { page: { currentPage: 1, pageSize: 10 }, response: rest },
            params ?? {},
          );
          return { status: true };
        } catch (error) {
          tableLoading = false;
          await ajax.queryError?.(
            { page: { currentPage: 1, pageSize: 10 }, response: error },
            params ?? {},
          );
          return { status: false };
        }
      },
      getCurrentPage: () => 1,
      getPageSize: () => 10,
      setCurrentPage: vi.fn(),
      setPageSize: vi.fn(),
    };
    api.mount(gridInstance as any, { getValues: vi.fn(async () => ({})) } as any);
    extendProxyOptions(api, api.state?.gridOptions ?? {}, () => ({}));
    return api;
  }

  it('query 与 reload 分别返回 succeeded、stale 与 failed 结果字段', async () => {
    const firstDeferred = createDeferred<{ items: any[]; total: number }>();
    const secondDeferred = createDeferred<{ items: any[]; total: number }>();
    const realFailure = new Error('后端查询异常');
    let callCount = 0;

    const api = createGridApiHarness(async () => {
      callCount += 1;
      if (callCount === 1) return { items: [{ id: '1' }], total: 1 };
      if (callCount === 2) throw realFailure;
      if (callCount === 3) return firstDeferred.promise;
      return secondDeferred.promise;
    });

    // 1. 正常成功
    const okResult = await api.query();
    expect(okResult).toMatchObject({ outcome: 'succeeded', status: true });

    // 2. 真实失败
    const failedResult = await api.reload();
    expect(failedResult).toMatchObject({
      error: realFailure,
      outcome: 'failed',
      status: false,
    });

    // 3. 在途被更新请求淘汰：旧请求返回 stale，排队被覆盖的请求返回 stale，最终请求返回 succeeded
    const firstPromise = api.reload({ tag: 'first' });
    await vi.waitFor(() => expect(callCount).toBe(3), {
      timeout: WAIT_TIMEOUT,
    });
    const replacedPromise = api.reload({ tag: 'replaced' });
    const finalPromise = api.reload({ tag: 'final' });

    firstDeferred.resolve({ items: [{ id: 'stale' }], total: 1 });
    await expect(firstPromise).resolves.toMatchObject({
      outcome: 'stale',
      status: false,
    });
    await expect(replacedPromise).resolves.toMatchObject({
      outcome: 'stale',
      status: false,
    });

    await vi.waitFor(() => expect(callCount).toBe(4), {
      timeout: WAIT_TIMEOUT,
    });
    secondDeferred.resolve({ items: [{ id: 'fresh' }], total: 1 });
    await expect(finalPromise).resolves.toMatchObject({
      outcome: 'succeeded',
      status: true,
    });
  });

  it('底层 commitProxy 直接抛异常时返回 failed，不静默吞错为成功', async () => {
    const api = new VxeGridApi();
    const boom = new Error('proxy crash');
    api.mount(
      {
        commitProxy: vi.fn(async () => {
          throw boom;
        }),
      } as any,
      { getValues: vi.fn(async () => ({})) } as any,
    );

    const result = await api.reload();
    expect(result).toMatchObject({
      error: boom,
      outcome: 'failed',
      status: false,
    });
  });
});

describe('用户列表切部门后旧行写操作失效与统一确认校验', () => {
  it('切部门查询失败后旧行单删、批删、编辑、分配角色、重置密码与状态切换全部零写入', async () => {
    const rowA = { id: '1', nickname: '甲', status: 1, username: 'userA' };
    stubs.getUserPage
      .mockResolvedValueOnce({ items: [rowA], total: 1 })
      .mockRejectedValueOnce(new Error('dept query failed'));

    const host = await mountPage();
    const initialResult = await stubs.gridApi!.query();
    expect(initialResult).toMatchObject({ outcome: 'succeeded', status: true });
    await nextTick();

    // 记录旧行渲染时的确认回调（模拟确认框在切部门前已打开）
    const staleRowBindings = stubs.latestRowActionBindings.get('1')!;
    const staleSingleDeleteConfirm = staleRowBindings.actions.find(
      (item) => item.label === 'common.delete',
    ).popConfirm.confirm;
    const staleEditAction = staleRowBindings.actions.find(
      (item) => item.label === 'common.edit',
    ).onClick;
    const staleAssignRoleAction = staleRowBindings.dropDownActions.find(
      (item) => item.label === 'page.system.user.assignRole',
    ).onClick;
    const staleResetPwdAction = staleRowBindings.dropDownActions.find(
      (item) => item.label === 'recovery.submit',
    ).onClick;

    // 先勾选旧行，记录旧批删确认回调
    stubs.gridEvents!.checkboxChange!({ records: [rowA] });
    await nextTick();
    const staleBatchConfirm = stubs.toolbarActions.find(
      (item) => item.label === 'ui.actionTitle.deleteBatch',
    ).popConfirm.confirm;

    // 切到部门 B，查询失败：旧行仍在表内展示，但所有旧行写入口必须失效
    host.querySelector<HTMLButtonElement>('.select-dept-b')!.click();
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(2), {
      timeout: WAIT_TIMEOUT,
    });
    await vi.waitFor(() => expect(stubs.gridApi!.isQueryBusy()).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    await nextTick();

    // 旧行操作按钮全部禁用
    const rowActionButtons = [
      ...host.querySelectorAll<HTMLButtonElement>('.row-actions-1 button'),
    ];
    expect(rowActionButtons.length).toBe(4);
    for (const btn of rowActionButtons) {
      expect(btn.disabled).toBe(true);
    }

    // 即使绕过禁用态直接触发旧行确认删除、批删、编辑、分配角色、重置密码和状态切换，也必须全部零写入
    await staleSingleDeleteConfirm();
    await staleBatchConfirm();
    staleEditAction();
    staleAssignRoleAction();
    staleResetPwdAction();
    const statusResult = await stubs.statusChangeHandler!(0, rowA);

    expect(statusResult).toBe(false);
    expect(stubs.deleteUser).not.toHaveBeenCalled();
    expect(stubs.deleteUserList).not.toHaveBeenCalled();
    expect(stubs.updateUserStatus).not.toHaveBeenCalled();
    expect(stubs.modalOpen).not.toHaveBeenCalled();
  });

  it('迟到的旧部门查询成功后，旧行仍然零写入', async () => {
    const rowInitial = { id: '1', nickname: '甲', status: 1, username: 'userA' };
    const deptADeferred = createDeferred<{ items: any[]; total: number }>();
    const deptBDeferred = createDeferred<{ items: any[]; total: number }>();

    stubs.getUserPage
      .mockResolvedValueOnce({ items: [rowInitial], total: 1 })
      .mockReturnValueOnce(deptADeferred.promise)
      .mockReturnValueOnce(deptBDeferred.promise);

    const host = await mountPage();
    await stubs.gridApi!.query();
    await nextTick();

    const staleSingleDeleteConfirm = stubs.latestRowActionBindings
      .get('1')!
      .actions.find((item) => item.label === 'common.delete')
      .popConfirm.confirm;

    // 切到部门 A（慢查询在途），再切到部门 B
    host.querySelector<HTMLButtonElement>('.select-dept-a')!.click();
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(2), {
      timeout: WAIT_TIMEOUT,
    });
    host.querySelector<HTMLButtonElement>('.select-dept-b')!.click();
    await nextTick();

    // 部门 A 迟到成功返回，不得恢复旧行写能力；接着部门 B 也失败
    deptADeferred.resolve({ items: [rowInitial], total: 1 });
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(3), {
      timeout: WAIT_TIMEOUT,
    });
    deptBDeferred.reject(new Error('dept B failed'));
    await vi.waitFor(() => expect(stubs.gridApi!.isQueryBusy()).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    await nextTick();

    await staleSingleDeleteConfirm();
    const statusResult = await stubs.statusChangeHandler!(0, rowInitial);

    expect(statusResult).toBe(false);
    expect(stubs.deleteUser).not.toHaveBeenCalled();
    expect(stubs.deleteUserList).not.toHaveBeenCalled();
    expect(stubs.updateUserStatus).not.toHaveBeenCalled();
  });

  it('状态确认期间同人重登且部门和目标不变时仍中止', async () => {
    const row = { id: '1', nickname: '甲', status: 1, username: 'userA' };
    const gate = createDeferred<void>();
    stubs.confirmImpl.mockReturnValueOnce(gate.promise);
    stubs.getUserPage.mockResolvedValueOnce({ items: [row], total: 1 });
    await mountPage();
    await stubs.gridApi!.query();
    await nextTick();
    const pending = stubs.statusChangeHandler!(0, row);
    await vi.waitFor(() => expect(stubs.confirmImpl).toHaveBeenCalledOnce());
    const capture = vi.spyOn(getSession(), 'capture').mockReturnValue({
      ...signedInSession,
      generation: 'next',
    });
    try {
      gate.resolve();
      await expect(pending).resolves.toBe(false);
      expect(stubs.updateUserStatus).not.toHaveBeenCalled();
    } finally {
      capture.mockRestore();
    }
  }, 8000);

  it('状态切换确认框打开期间切换部门，确认后零写入', async () => {
    const rowA = { id: '1', nickname: '甲', status: 1, username: 'userA' };
    const confirmDeferred = createDeferred<void>();
    stubs.confirmImpl.mockReturnValueOnce(confirmDeferred.promise);
    stubs.getUserPage
      .mockResolvedValueOnce({ items: [rowA], total: 1 })
      .mockRejectedValueOnce(new Error('dept B failed'));

    const host = await mountPage();
    await stubs.gridApi!.query();
    await nextTick();

    const togglePromise = stubs.statusChangeHandler!(0, rowA);
    await vi.waitFor(() => expect(stubs.confirmImpl).toHaveBeenCalledTimes(1), {
      timeout: WAIT_TIMEOUT,
    });

    // 确认期间切换部门
    host.querySelector<HTMLButtonElement>('.select-dept-b')!.click();
    await vi.waitFor(() => expect(stubs.getUserPage).toHaveBeenCalledTimes(2), {
      timeout: WAIT_TIMEOUT,
    });
    await vi.waitFor(() => expect(stubs.gridApi!.isQueryBusy()).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });

    confirmDeferred.resolve();
    await expect(togglePromise).resolves.toBe(false);
    expect(stubs.updateUserStatus).not.toHaveBeenCalled();
  });

  it('正常切换部门成功后恢复新行单删、批删与状态切换，同时旧行确认回调仍零写入', async () => {
    const rowA = { id: '1', nickname: '甲', status: 1, username: 'userA' };
    const rowB = { id: '2', nickname: '乙', status: 1, username: 'userB' };

    stubs.getUserPage
      .mockResolvedValueOnce({ items: [rowA], total: 1 })
      .mockResolvedValueOnce({ items: [rowB], total: 1 })
      .mockResolvedValue({ items: [rowB], total: 1 });

    const host = await mountPage();
    await stubs.gridApi!.query();
    await nextTick();

    const staleDeleteRowA = stubs.latestRowActionBindings
      .get('1')!
      .actions.find((item) => item.label === 'common.delete')
      .popConfirm.confirm;

    // 正常切换到部门 B 并成功提交
    host.querySelector<HTMLButtonElement>('.select-dept-b')!.click();
    await vi.waitFor(
      () =>
        expect(stubs.renderedRowsRef!.value.map((row) => row.id)).toEqual(['2']),
      { timeout: WAIT_TIMEOUT },
    );
    await vi.waitFor(() => expect(stubs.gridApi!.isQueryBusy()).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });
    await nextTick();

    // 旧行 1 的删除确认回调依然零写入
    await staleDeleteRowA();
    expect(stubs.deleteUser).not.toHaveBeenCalled();

    // 新行 2 的操作按钮恢复可用并可正常执行单删、批删与状态切换
    const rowBDeleteBtn = host.querySelector<HTMLButtonElement>(
      '.row-actions-2 .action-common\\.delete',
    )!;
    expect(rowBDeleteBtn.disabled).toBe(false);
    rowBDeleteBtn.click();
    await vi.waitFor(
      () =>
        expect(stubs.deleteUser).toHaveBeenCalledExactlyOnceWith('2', {
          __session: signedInSession,
        }),
      { timeout: WAIT_TIMEOUT },
    );
    await vi.waitFor(() => expect(stubs.gridApi!.isQueryBusy()).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });

    stubs.gridEvents!.checkboxChange!({ records: [rowB] });
    await nextTick();
    const batchBtn = host.querySelector<HTMLButtonElement>(
      '.toolbar-actions .action-ui\\.actionTitle\\.deleteBatch',
    )!;
    expect(batchBtn.disabled).toBe(false);
    batchBtn.click();
    await vi.waitFor(
      () =>
        expect(stubs.deleteUserList).toHaveBeenCalledExactlyOnceWith(['2'], {
          __session: signedInSession,
        }),
      { timeout: WAIT_TIMEOUT },
    );
    await vi.waitFor(() => expect(stubs.gridApi!.isQueryBusy()).toBe(false), {
      timeout: WAIT_TIMEOUT,
    });

    await expect(stubs.statusChangeHandler!(0, rowB)).resolves.toBe(true);
    expect(stubs.updateUserStatus).toHaveBeenCalledExactlyOnceWith('2', 0, {
      __session: signedInSession,
    });
  });
});
