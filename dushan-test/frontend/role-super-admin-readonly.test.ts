import { createApp, defineComponent, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { DataScope } from '../../dushan-frontend/apps/web-ele/src/constants/data-scope';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import RolePage from '../../dushan-frontend/apps/web-ele/src/views/system/role/index.vue';
import AssignDataPermissionForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-data-permission-form.vue';
import AssignMenuForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-menu-form.vue';
import RoleForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const stubs = vi.hoisted(() => ({
  capturedGridOptions: undefined as any,
  capturedGridEvents: undefined as any,
  del: vi.fn(),
  get: vi.fn(),
  messageInfo: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  renderedActions: [] as Array<{ actions: any[]; dropDownActions: any[] }>,
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    delete: stubs.del,
    download: vi.fn(),
    get: stubs.get,
    post: stubs.post,
    put: stubs.put,
  },
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '停用',
    getDictOptions: () => [
      { label: '全部数据权限', value: DataScope.ALL },
      { label: '指定部门数据权限', value: DataScope.DEPT_CUSTOM },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  stubs.capturedGridOptions = undefined;
  stubs.capturedGridEvents = undefined;
  stubs.renderedActions = [];
  stubs.del.mockResolvedValue(true);
  stubs.get.mockResolvedValue([]);
  stubs.post.mockResolvedValue(true);
  stubs.put.mockResolvedValue(true);
  vi.spyOn(ElMessage, 'info').mockImplementation(stubs.messageInfo as any);
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountDialog(component: any) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { modal };
}

function findDialogButtonByText(label: string) {
  const buttons = [
    ...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button'),
  ];
  const target = buttons.find((el) => el.textContent?.trim() === label);
  expect(target).toBeDefined();
  return target!;
}

function findCheckboxByText(label: string) {
  const labels = [...document.querySelectorAll('label.el-checkbox')];
  const target = labels.find((el) => el.textContent?.trim() === label);
  expect(target).toBeDefined();
  const input = target!.querySelector<HTMLInputElement>('input[type="checkbox"]');
  expect(input).not.toBeNull();
  return input!;
}

describe('内置超管角色只读保护', () => {
  it('菜单权限弹窗打开内置超管角色时只读展示且禁用确认与全选、零提交', async () => {
    const { modal } = await mountDialog(AssignMenuForm);
    modal
      .setData({ code: 'super_admin', id: '1', name: '超级管理员' })
      .open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.querySelector('.el-alert--info')?.textContent).toContain(
        '超级管理员',
      );
    });
    expect(findDialogButtonByText('确认').disabled).toBe(true);
    expect(findCheckboxByText('全选').disabled).toBe(true);
    expect(stubs.get).not.toHaveBeenCalled();

    await modal.onConfirm();
    await nextTick();
    expect(stubs.post).not.toHaveBeenCalled();
  });

  it('数据权限弹窗按超管详情打开时进入只读态、禁用确认且零提交', async () => {
    stubs.get.mockImplementation(async (url: string) => {
      if (url.includes('/system/dept/')) {
        return [{ id: '1', name: '总公司', parentId: '0' }];
      }
      if (url.includes('/system/permission/role/get')) {
        return {
          authorizationRevision: 5,
          code: 'super_admin',
          dataScope: DataScope.ALL,
          dataScopeDeptIds: [],
          id: '1',
          name: '超级管理员',
          sort: 1,
        };
      }
      return [];
    });

    const { modal } = await mountDialog(AssignDataPermissionForm);
    modal.setData({ id: '1' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.querySelector('.el-alert--info')?.textContent).toContain(
        '超级管理员',
      );
    });
    expect(findDialogButtonByText('确认').disabled).toBe(true);

    await modal.onConfirm();
    await nextTick();
    expect(stubs.post).not.toHaveBeenCalled();
  });

  it('角色编辑弹窗打开内置超管角色时只读展示、禁用确认且零提交', async () => {
    stubs.get.mockResolvedValue({
      authorizationRevision: 5,
      code: 'super_admin',
      dataScope: DataScope.ALL,
      id: '1',
      name: '超级管理员',
      remark: '内置角色',
      sort: 1,
    });

    const { modal } = await mountDialog(RoleForm);
    modal.setData({ id: '1' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(document.querySelector('.el-alert--info')?.textContent).toContain(
        '超级管理员',
      );
    });
    expect(findDialogButtonByText('确认').disabled).toBe(true);

    await modal.onConfirm();
    await nextTick();
    expect(stubs.put).not.toHaveBeenCalled();
    expect(stubs.post).not.toHaveBeenCalled();
  });

  it('角色列表页对内置超管禁用编辑删除与权限分配并拒绝复选与状态切换', async () => {
    const superRow = {
      builtin: 1,
      code: 'super_admin',
      createTime: '2026-01-01 00:00:00',
      id: '1',
      name: '超级管理员',
      sort: 1,
      status: 1,
    };
    const normalRow = {
      builtin: 2,
      code: 'operator',
      createTime: '2026-01-01 00:00:00',
      id: '2',
      name: '运维员',
      sort: 2,
      status: 1,
    };

    const adapter = await import('#/adapter/vxe-table');
    const tableActionSpy = vi
      .spyOn(adapter, 'TableAction', 'get')
      .mockReturnValue(
        defineComponent({
          name: 'MockRoleTableAction',
          props: {
            actions: { default: () => [], type: Array },
            dropDownActions: { default: () => [], type: Array },
          },
          setup(props) {
            return () => {
              stubs.renderedActions.push({
                actions: props.actions as any[],
                dropDownActions: props.dropDownActions as any[],
              });
              const all = [
                ...(props.actions as any[]),
                ...(props.dropDownActions as any[]),
              ];
              return h(
                'div',
                all.map((item) =>
                  h(
                    'button',
                    {
                      'data-label': item.label,
                      disabled: Boolean(item.disabled),
                      type: 'button',
                      onClick: () => {
                        item.onClick?.();
                        item.popConfirm?.confirm?.();
                      },
                    },
                    item.label,
                  ),
                ),
              );
            };
          },
        }) as any,
      );
    const useGridSpy = vi
      .spyOn(adapter, 'useVbenVxeGrid')
      .mockImplementation((options: any) => {
        stubs.capturedGridOptions = options.gridOptions;
        stubs.capturedGridEvents = options.gridEvents;
        const Grid = defineComponent({
          name: 'MockRoleGrid',
          setup(_props, { slots }) {
            return () =>
              h('div', { class: 'mock-role-grid' }, [
                h('div', { class: 'row-super' }, slots.actions?.({ row: superRow })),
                h('div', { class: 'row-normal' }, slots.actions?.({ row: normalRow })),
              ]);
          },
        });
        return [
          Grid,
          { formApi: { getValues: vi.fn(async () => ({})) }, query: vi.fn() },
        ] as any;
      });
    onTestFinished(() => {
      useGridSpy.mockRestore();
      tableActionSpy.mockRestore();
    });

    const app = createApp({ render: () => h(RolePage) });
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    const checkMethod = stubs.capturedGridOptions?.checkboxConfig?.checkMethod;
    expect(typeof checkMethod).toBe('function');
    expect(checkMethod({ row: superRow })).toBe(false);
    expect(checkMethod({ row: normalRow })).toBe(true);

    const statusCol = stubs.capturedGridOptions?.columns?.find(
      (col: any) => col.field === 'status',
    );
    const onStatusChange = statusCol?.cellRender?.props?.change;
    expect(typeof onStatusChange).toBe('function');
    const statusResult = await onStatusChange(0, superRow);
    expect(statusResult).toBe(false);
    expect(stubs.put).not.toHaveBeenCalled();

    const superButtons = [
      ...host.querySelectorAll<HTMLButtonElement>('.row-super button'),
    ];
    expect(superButtons.map((btn) => btn.dataset.label)).toEqual([
      '修改',
      '删除',
      '数据权限',
      '菜单权限',
    ]);
    for (const button of superButtons) {
      expect(button.disabled).toBe(true);
    }

    const normalButtons = [
      ...host.querySelectorAll<HTMLButtonElement>('.row-normal button'),
    ];
    expect(normalButtons.map((btn) => btn.dataset.label)).toEqual([
      '修改',
      '删除',
      '数据权限',
      '菜单权限',
    ]);
    for (const button of normalButtons) {
      expect(button.disabled).toBe(false);
    }

    // 即使直接触发超管动作回调，也不得发送删除请求
    const superActionProps = stubs.renderedActions[0]!;
    for (const item of [...superActionProps.actions, ...superActionProps.dropDownActions]) {
      item.onClick?.();
      await item.popConfirm?.confirm?.();
    }
    expect(stubs.del).not.toHaveBeenCalled();
    expect(stubs.messageInfo).toHaveBeenCalled();
  });
});
