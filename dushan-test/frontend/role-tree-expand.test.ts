import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { DataScope } from '../../dushan-frontend/apps/web-ele/src/constants/data-scope';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import AssignDataPermissionForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-data-permission-form.vue';
import AssignMenuForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-menu-form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
const snapshot = { generation: 'g1', token: 'token-1' };
const session = {
  capture: vi.fn(() => snapshot),
};
const validate = vi.spyOn(FormApi.prototype, 'validate');

vi.mock('#/api/request', () => ({ requestClient: { get, post } }));
vi.mock('#/services/session/runtime', () => ({ getSession: () => session }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '指定部门数据权限', value: DataScope.DEPT_CUSTOM },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue(true);
});

afterAll(() => {
  validate.mockRestore();
  return vi.dynamicImportSettled();
});

async function mountDialog(component: object) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({ render: () => h(Modal) });
  app.directive('loading', {});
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

function findCheckboxByText(label: string) {
  const labels = [...document.querySelectorAll('label.el-checkbox')];
  const target = labels.find((el) => el.textContent?.trim() === label);
  expect(target).toBeDefined();
  const input = target!.querySelector<HTMLInputElement>(
    'input[type="checkbox"]',
  );
  expect(input).not.toBeNull();
  return input!;
}

function findDialogButtonByText(label: string) {
  const buttons = [
    ...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button'),
  ];
  const target = buttons.find((el) => el.textContent?.trim() === label);
  expect(target).toBeDefined();
  return target!;
}

async function submitMenuForm() {
  findDialogButtonByText('确认').click();
  await vi.waitFor(() => {
    expect(post).toHaveBeenCalledTimes(1);
  });
  expect(session.capture).toHaveBeenCalled();
  expect(session.capture).toHaveBeenCalledBefore(validate);
  expect(session.capture.mock.invocationCallOrder.at(-1)).toBeGreaterThan(
    validate.mock.invocationCallOrder[0]!,
  );
  expect(post.mock.calls[0]![2].__session).toBe(snapshot);
}

it('菜单权限弹窗勾选全部展开后取消勾选能够收起全部树节点', async () => {
  const menus = [
    {
      delegatable: true,
      id: '1',
      kind: 'group',
      name: '系统管理',
      parentId: '0',
    },
    {
      delegatable: true,
      id: '2',
      kind: 'page',
      name: '用户管理',
      parentId: '1',
    },
    {
      delegatable: true,
      id: '3',
      kind: 'action',
      name: '用户新增',
      parentId: '2',
    },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) {
      return { authorizationRevision: 3, menuIds: ['3'], roleId: '1' };
    }
    return [];
  });

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'admin', id: '1', name: '管理员' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelectorAll('.el-tree-node').length).toBeGreaterThan(
      0,
    );
  });

  const expandCheckbox = findCheckboxByText('全部展开');
  expandCheckbox.click();
  await nextTick();
  await vi.waitFor(() => {
    expect(
      document.querySelectorAll('.el-tree-node.is-expanded').length,
    ).toBeGreaterThan(0);
  });

  expandCheckbox.click();
  await nextTick();
  await vi.waitFor(() => {
    expect(document.querySelectorAll('.el-tree-node.is-expanded')).toHaveLength(
      0,
    );
  });
});

it('菜单权限弹窗不展示不可授出菜单，非可授出上级目录不可勾选且全选仅提交可授出菜单', async () => {
  const menus = [
    {
      delegatable: true,
      id: '1',
      kind: 'group',
      name: '系统管理',
      parentId: '0',
    },
    {
      delegatable: true,
      id: '2',
      kind: 'page',
      name: '角色管理',
      parentId: '1',
    },
    {
      delegatable: true,
      id: '3',
      kind: 'action',
      name: '角色查询',
      parentId: '2',
    },
    {
      delegatable: false,
      id: '4',
      kind: 'action',
      name: '分配菜单',
      parentId: '2',
    },
    {
      delegatable: false,
      id: '5',
      kind: 'page',
      name: '菜单管理',
      parentId: '1',
    },
    {
      delegatable: false,
      id: '6',
      kind: 'action',
      name: '菜单新增',
      parentId: '5',
    },
    {
      delegatable: false,
      id: '7',
      kind: 'group',
      name: '专属目录',
      parentId: '0',
    },
    {
      delegatable: true,
      id: '8',
      kind: 'page',
      name: '普通子页',
      parentId: '7',
    },
    {
      delegatable: true,
      id: '9',
      kind: 'action',
      name: '普通子动作',
      parentId: '8',
    },
    {
      delegatable: false,
      id: '10',
      kind: 'action',
      name: '专属子动作',
      parentId: '8',
    },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) {
      return { authorizationRevision: 4, menuIds: [], roleId: '2' };
    }
    return [];
  });

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'operator', id: '2', name: '运营角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelectorAll('.el-tree-node').length).toBeGreaterThan(
      0,
    );
  });

  const expandCheckbox = findCheckboxByText('全部展开');
  expandCheckbox.click();
  await nextTick();
  await vi.waitFor(() => {
    expect(
      document.querySelector('.el-tree-node[data-key="9"]'),
    ).not.toBeNull();
  });

  const renderedKeys = [
    ...document.querySelectorAll<HTMLElement>('.el-tree-node'),
  ].map((el) => el.dataset.key);
  expect(renderedKeys.toSorted()).toEqual(['1', '2', '3', '7', '8', '9']);
  for (const blockedName of [
    '分配菜单',
    '菜单管理',
    '菜单新增',
    '专属子动作',
  ]) {
    expect(document.body.textContent).not.toContain(blockedName);
  }

  const lockedGroup = document.querySelector<HTMLElement>(
    '.el-tree-node[data-key="7"]',
  );
  expect(lockedGroup).not.toBeNull();
  expect(lockedGroup!.getAttribute('aria-disabled')).toBe('true');
  const lockedCheckbox = lockedGroup!.querySelector<HTMLInputElement>(
    'input[type="checkbox"]',
  );
  expect(lockedCheckbox).not.toBeNull();
  expect(lockedCheckbox!.disabled).toBe(true);

  const delegatableChild = document.querySelector<HTMLElement>(
    '.el-tree-node[data-key="8"]',
  );
  expect(delegatableChild).not.toBeNull();
  const delegatableCheckbox = delegatableChild!.querySelector<HTMLInputElement>(
    'input[type="checkbox"]',
  );
  expect(delegatableCheckbox).not.toBeNull();
  expect(delegatableCheckbox!.disabled).toBe(false);

  const selectAllCheckbox = findCheckboxByText('全选');
  selectAllCheckbox.click();
  await nextTick();

  await submitMenuForm();

  expect(post).toHaveBeenCalledWith(
    '/system/permission/assign-role-menu',
    expect.objectContaining({ authorizationRevision: 4, roleId: '2' }),
    { __session: snapshot },
  );
  const submitted = post.mock.calls[0]![1] as {
    authorizationRevision: number;
    menuIds: string[];
    roleId: string;
  };
  expect(submitted.authorizationRevision).toBe(4);
  expect(submitted.menuIds.toSorted()).toEqual(['1', '2', '3', '8', '9']);
});

it('菜单权限弹窗回填不可授出上级目录的子节点后确认提交不带入该上级目录', async () => {
  const menus = [
    {
      delegatable: false,
      id: '7',
      kind: 'group',
      name: '专属目录',
      parentId: '0',
    },
    {
      delegatable: true,
      id: '8',
      kind: 'page',
      name: '普通子页',
      parentId: '7',
    },
    {
      delegatable: true,
      id: '9',
      kind: 'action',
      name: '普通子动作',
      parentId: '8',
    },
    {
      delegatable: true,
      id: '11',
      kind: 'action',
      name: '另一子动作',
      parentId: '8',
    },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) {
      return { authorizationRevision: 5, menuIds: ['8', '9'], roleId: '3' };
    }
    return [];
  });

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'operator', id: '3', name: '受限角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(
      document.querySelector('.el-tree-node[data-key="7"]'),
    ).not.toBeNull();
  });

  await submitMenuForm();

  const submitted = post.mock.calls[0]![1] as {
    authorizationRevision: number;
    menuIds: string[];
    roleId: string;
  };
  expect(submitted.authorizationRevision).toBe(5);
  expect(submitted.menuIds.toSorted()).toEqual(['8', '9']);
});

it('数据权限弹窗取消全部展开后能够收起全部树节点并支持再次展开', async () => {
  const depts = [
    { id: '1', name: '总公司', parentId: '0' },
    { id: '2', name: '研发部', parentId: '1' },
    { id: '3', name: '前端组', parentId: '2' },
  ];
  const roleDetail = {
    authorizationRevision: 7,
    code: 'auditor',
    dataScope: DataScope.DEPT_CUSTOM,
    dataScopeDeptIds: ['1'],
    id: '42',
    name: '审计员',
    sort: 1,
  };
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/dept/')) return depts;
    if (url.includes('/system/permission/role/get')) return roleDetail;
    return [];
  });

  const { modal } = await mountDialog(AssignDataPermissionForm);
  modal.setData({ id: roleDetail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(
      document.querySelectorAll('.el-tree-node.is-expanded').length,
    ).toBeGreaterThan(0);
  });

  const expandCheckbox = findCheckboxByText('全部展开');
  expandCheckbox.click();
  await nextTick();
  await vi.waitFor(() => {
    expect(document.querySelectorAll('.el-tree-node.is-expanded')).toHaveLength(
      0,
    );
  });

  expandCheckbox.click();
  await nextTick();
  await vi.waitFor(() => {
    expect(
      document.querySelectorAll('.el-tree-node.is-expanded').length,
    ).toBeGreaterThan(0);
  });
});

it('菜单权限弹窗回填仅父节点授权时不级联扩展子节点，直接保存原样提交', async () => {
  const menus = [
    {
      delegatable: true,
      id: '1',
      kind: 'group',
      name: '系统管理',
      parentId: '0',
    },
    {
      delegatable: true,
      id: '2',
      kind: 'page',
      name: '用户管理',
      parentId: '1',
    },
    {
      delegatable: true,
      id: '3',
      kind: 'action',
      name: '用户新增',
      parentId: '2',
    },
    {
      delegatable: true,
      id: '11',
      kind: 'action',
      name: '用户导出',
      parentId: '2',
    },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) {
      return { authorizationRevision: 9, menuIds: ['1', '2'], roleId: '12' };
    }
    return [];
  });

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'parent-only', id: '12', name: '仅父节点角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  await submitMenuForm();
  const submitted = post.mock.calls[0]![1] as {
    authorizationRevision: number;
    menuIds: string[];
    roleId: string;
  };
  expect(submitted.roleId).toBe('12');
  expect(submitted.authorizationRevision).toBe(9);
  expect(submitted.menuIds.toSorted()).toEqual(['1', '2']);
});

it('菜单权限弹窗显式清空勾选后提交空数组与基线版本', async () => {
  const menus = [
    {
      delegatable: true,
      id: '1',
      kind: 'group',
      name: '系统管理',
      parentId: '0',
    },
    {
      delegatable: true,
      id: '2',
      kind: 'page',
      name: '用户管理',
      parentId: '1',
    },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) {
      return { authorizationRevision: 0, menuIds: ['1', '2'], roleId: '15' };
    }
    return [];
  });

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'clear-role', id: '15', name: '清空角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  const selectAllCheckbox = findCheckboxByText('全选');
  expect(selectAllCheckbox.checked).toBe(true);
  selectAllCheckbox.click();
  await nextTick();

  await submitMenuForm();
  expect(post).toHaveBeenCalledExactlyOnceWith(
    '/system/permission/assign-role-menu',
    {
      authorizationRevision: 0,
      menuIds: [],
      roleId: '15',
    },
    { __session: snapshot },
  );
});

it.each([
  {
    label: '缺少 delegatable 字段',
    menus: [{ id: '1', kind: 'group', name: '系统管理', parentId: '0' }],
    roleMenus: { authorizationRevision: 1, menuIds: [], roleId: '20' },
  },
  {
    label: 'delegatable 非布尔字符串',
    menus: [
      {
        delegatable: 'true',
        id: '1',
        kind: 'group',
        name: '系统管理',
        parentId: '0',
      },
    ],
    roleMenus: { authorizationRevision: 1, menuIds: [], roleId: '20' },
  },
  {
    label: '已存菜单节点在菜单树中缺失',
    menus: [
      {
        delegatable: true,
        id: '1',
        kind: 'group',
        name: '系统管理',
        parentId: '0',
      },
    ],
    roleMenus: { authorizationRevision: 1, menuIds: ['999'], roleId: '20' },
  },
  {
    label: '已存菜单节点为不可授出项',
    menus: [
      {
        delegatable: true,
        id: '1',
        kind: 'group',
        name: '系统管理',
        parentId: '0',
      },
      {
        delegatable: false,
        id: '4',
        kind: 'action',
        name: '分配菜单',
        parentId: '1',
      },
    ],
    roleMenus: { authorizationRevision: 1, menuIds: ['4'], roleId: '20' },
  },
  {
    label: '菜单树存在孤儿父节点',
    menus: [
      {
        delegatable: true,
        id: '2',
        kind: 'page',
        name: '孤儿页',
        parentId: '888',
      },
    ],
    roleMenus: { authorizationRevision: 1, menuIds: [], roleId: '20' },
  },
  {
    label: '角色菜单响应为旧版裸数组缺少基线版本',
    menus: [
      {
        delegatable: true,
        id: '1',
        kind: 'group',
        name: '系统管理',
        parentId: '0',
      },
    ],
    roleMenus: ['1'],
  },
])('菜单权限弹窗在 $label 时禁止保存且零提交', async ({ menus, roleMenus }) => {
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) return roleMenus;
    return [];
  });

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'broken', id: '20', name: '异常角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  const selectAllCheckbox = findCheckboxByText('全选');
  expect(selectAllCheckbox.disabled).toBe(true);
  expect(selectAllCheckbox.checked).toBe(false);

  modal.onConfirm();
  await nextTick();
  expect(post).not.toHaveBeenCalled();
});

it('菜单权限弹窗缺少角色编号时拒绝加载且零提交', async () => {
  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({}).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  const selectAllCheckbox = findCheckboxByText('全选');
  expect(selectAllCheckbox.disabled).toBe(true);
  expect(selectAllCheckbox.checked).toBe(false);
  expect(get).not.toHaveBeenCalled();

  modal.onConfirm();
  await nextTick();
  expect(post).not.toHaveBeenCalled();
});

it('菜单权限弹窗遇到 409 版本冲突后锁定保存并阻止旧页再次提交', async () => {
  const menus = [
    {
      delegatable: true,
      id: '1',
      kind: 'group',
      name: '系统管理',
      parentId: '0',
    },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/menu/simple-list')) return menus;
    if (url.includes('/system/permission/list-role-menus')) {
      return { authorizationRevision: 6, menuIds: ['1'], roleId: '25' };
    }
    return [];
  });
  post.mockRejectedValueOnce(
    new BusinessError(
      {
        code: 409,
        data: null,
        error: null,
        message: '',
      },
      {},
    ),
  );

  const { modal } = await mountDialog(AssignMenuForm);
  modal.setData({ code: 'stale', id: '25', name: '并发角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  await submitMenuForm();
  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')?.textContent).toContain(
      '授权版本已变更',
    );
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  expect(findCheckboxByText('全选').disabled).toBe(true);

  modal.onConfirm();
  await nextTick();
  expect(post).toHaveBeenCalledTimes(1);
});
