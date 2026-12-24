import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { DataScope } from '../../dushan-frontend/apps/web-ele/src/constants/data-scope';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import AssignDataPermissionForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-data-permission-form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { getSession, signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: { get, post } }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '全部数据权限', value: DataScope.ALL },
      { label: '指定部门数据权限', value: DataScope.DEPT_CUSTOM },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

async function mountDialog() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: AssignDataPermissionForm,
  });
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

function findTreeCheckboxByLabel(label: string) {
  const nodes = [...document.querySelectorAll('.el-tree-node__content')];
  const target = nodes.find((node) => node.textContent?.trim() === label);
  expect(target).toBeDefined();
  const checkbox = target!.querySelector<HTMLInputElement>(
    'input[type="checkbox"]',
  );
  expect(checkbox).not.toBeNull();
  return checkbox!;
}

it('回填只含父部门的数据权限时不自动勾选子部门，直接保存提交原集合', async () => {
  const depts = [
    { id: '1', name: '总公司', parentId: '0' },
    { id: '2', name: '研发部', parentId: '1' },
    { id: '3', name: '市场部', parentId: '1' },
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

  const { modal } = await mountDialog();
  modal.setData({ id: roleDetail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findTreeCheckboxByLabel('总公司').checked).toBe(true);
  });
  expect(findTreeCheckboxByLabel('研发部').checked).toBe(false);
  expect(findTreeCheckboxByLabel('市场部').checked).toBe(false);

  modal.onConfirm();
  await vi.waitFor(() =>
    expect(post).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/assign-role-data-scope',
      {
        authorizationRevision: 7,
        dataScope: DataScope.DEPT_CUSTOM,
        dataScopeDeptIds: ['1'],
        roleId: '42',
      },
      { __session: signedInSession },
    ),
  );
});

it('回填后用户手动勾选父部门时仍按父子联动级联勾选子部门', async () => {
  const depts = [
    { id: '1', name: '总公司', parentId: '0' },
    { id: '2', name: '研发部', parentId: '1' },
    { id: '10', name: '分公司', parentId: '0' },
    { id: '11', name: '客服部', parentId: '10' },
  ];
  const roleDetail = {
    authorizationRevision: 8,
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

  const { modal } = await mountDialog();
  modal.setData({ id: roleDetail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findTreeCheckboxByLabel('总公司').checked).toBe(true);
  });
  expect(findTreeCheckboxByLabel('研发部').checked).toBe(false);

  // 回填完成后手动点击“分公司”复选框，父子联动应级联勾选“客服部”
  findTreeCheckboxByLabel('分公司').click();
  await nextTick();

  await vi.waitFor(() => {
    expect(findTreeCheckboxByLabel('分公司').checked).toBe(true);
    expect(findTreeCheckboxByLabel('客服部').checked).toBe(true);
  });
  expect(findTreeCheckboxByLabel('研发部').checked).toBe(false);

  modal.onConfirm();
  await vi.waitFor(() =>
    expect(post).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/assign-role-data-scope',
      {
        authorizationRevision: 8,
        dataScope: DataScope.DEPT_CUSTOM,
        dataScopeDeptIds: ['1', '10', '11'],
        roleId: '42',
      },
      { __session: signedInSession },
    ),
  );
});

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
  const input = target!.querySelector<HTMLInputElement>(
    'input[type="checkbox"]',
  );
  expect(input).not.toBeNull();
  return input!;
}

it.each(['原会话', '同人重登'])(
  '非自定义数据范围只允许原编辑会话携带基线版本提交（%s）',
  async (mode) => {
    const depts = [{ id: '1', name: '总公司', parentId: '0' }];
    const roleDetail = {
      authorizationRevision: 0,
      code: 'all-scope',
      dataScope: DataScope.ALL,
      dataScopeDeptIds: [],
      id: '45',
      name: '全部范围角色',
      sort: 1,
    };
    get.mockImplementation(async (url: string) => {
      if (url.includes('/system/dept/')) return depts;
      if (url.includes('/system/permission/role/get')) return roleDetail;
      return [];
    });

    const { modal } = await mountDialog();
    modal.setData({ id: roleDetail.id }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => {
      expect(findDialogButtonByText('确认').disabled).toBe(false);
    });
    expect(document.querySelector('.el-tree')).toBeNull();
    if (mode === '同人重登') {
      const capture = vi.spyOn(getSession(), 'capture').mockReturnValue({
        ...signedInSession,
        generation: 'next',
      });
      onTestFinished(() => capture.mockRestore());
      await modal.onConfirm();
      await vi.dynamicImportSettled();
      expect(post).not.toHaveBeenCalled();
      return;
    }

    modal.onConfirm();
    await vi.waitFor(() =>
      expect(post).toHaveBeenCalledExactlyOnceWith(
        '/system/permission/assign-role-data-scope',
        {
          authorizationRevision: 0,
          dataScope: DataScope.ALL,
          roleId: '45',
        },
        { __session: signedInSession },
      ),
    );
  },
);

it.each([
  {
    depts: [{ id: '1', name: '缺少父节点字段' }],
    detail: {
      authorizationRevision: 3,
      code: 'auditor',
      dataScope: DataScope.DEPT_CUSTOM,
      dataScopeDeptIds: ['1'],
      id: '42',
      name: '审计员',
      sort: 1,
    },
    label: '部门缺少 parentId 字段',
  },
  {
    depts: [{ id: '2', name: '孤儿部门', parentId: '999' }],
    detail: {
      authorizationRevision: 3,
      code: 'auditor',
      dataScope: DataScope.DEPT_CUSTOM,
      dataScopeDeptIds: ['2'],
      id: '42',
      name: '审计员',
      sort: 1,
    },
    label: '部门父节点不存在',
  },
  {
    depts: [{ id: '1', name: '总公司', parentId: '0' }],
    detail: {
      authorizationRevision: 3,
      code: 'auditor',
      dataScope: DataScope.DEPT_CUSTOM,
      dataScopeDeptIds: ['1', '999'],
      id: '42',
      name: '审计员',
      sort: 1,
    },
    label: '已存自定义部门在部门树中缺失',
  },
  {
    depts: [{ id: '1', name: '总公司', parentId: '0' }],
    detail: {
      code: 'auditor',
      dataScope: DataScope.ALL,
      id: '42',
      name: '审计员',
      sort: 1,
    },
    label: '角色详情缺少 authorizationRevision',
  },
])('数据权限弹窗在 $label 时禁止保存且零提交', async ({ depts, detail }) => {
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/dept/')) return depts;
    if (url.includes('/system/permission/role/get')) return detail;
    return [];
  });

  const { modal } = await mountDialog();
  modal.setData({ id: '42' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  if (detail.dataScope === DataScope.DEPT_CUSTOM && depts.length > 0 && 'parentId' in depts[0]! && depts[0]!.parentId === '0') {
    const selectAllCheckbox = findCheckboxByText('全选');
    expect(selectAllCheckbox.disabled).toBe(true);
    expect(selectAllCheckbox.checked).toBe(false);
  }

  modal.onConfirm();
  await nextTick();
  expect(post).not.toHaveBeenCalled();
});

it('数据权限弹窗缺少角色编号时拒绝加载且零提交', async () => {
  const { modal } = await mountDialog();
  modal.setData({}).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  expect(get).not.toHaveBeenCalled();

  modal.onConfirm();
  await nextTick();
  expect(post).not.toHaveBeenCalled();
});

it('数据权限弹窗遇到 409 版本冲突后锁定保存并阻止旧页再次提交', async () => {
  const depts = [{ id: '1', name: '总公司', parentId: '0' }];
  const roleDetail = {
    authorizationRevision: 11,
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
  post.mockRejectedValueOnce(
    new BusinessError(
      {
        code: 409,
        data: null,
        error: null,
        message: '数据权限版本已变更，请刷新后重试',
      },
      {},
    ),
  );

  const { modal } = await mountDialog();
  modal.setData({ id: '42' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  modal.onConfirm();
  await vi.waitFor(() => {
    expect(post).toHaveBeenCalledTimes(1);
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  expect(findCheckboxByText('全选').disabled).toBe(true);

  modal.onConfirm();
  await nextTick();
  expect(post).toHaveBeenCalledTimes(1);
});
