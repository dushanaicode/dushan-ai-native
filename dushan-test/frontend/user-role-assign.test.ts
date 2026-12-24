import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import AssignRoleForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/assign-role-form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: { get, post } }));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

async function mountDialog() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: AssignRoleForm,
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

function findDialogButtonByText(label: string) {
  const buttons = [
    ...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button'),
  ];
  const target = buttons.find((el) => el.textContent?.trim() === label);
  expect(target).toBeDefined();
  return target!;
}

it('用户角色弹窗完整回填并提交全集与基线版本', async () => {
  const roles = [
    { id: '10', name: '运营角色' },
    { id: '20', name: '审计角色' },
  ];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/role/simple-list')) return roles;
    if (url.includes('/system/permission/list-user-roles')) {
      return { authorizationRevision: 5, roleIds: ['10'], userId: '88' };
    }
    return [];
  });

  const { modal } = await mountDialog();
  modal.setData({ id: '88', nickname: 'Alice', username: 'alice' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  modal.onConfirm();
  await vi.waitFor(() =>
    expect(post).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/assign-user-role',
      {
        authorizationRevision: 5,
        roleIds: ['10'],
        userId: '88',
      },
      { __session: signedInSession },
    ),
  );
});

it('用户角色弹窗显式清空角色集合后允许提交空数组与基线版本', async () => {
  const roles = [{ id: '10', name: '运营角色' }];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/role/simple-list')) return roles;
    if (url.includes('/system/permission/list-user-roles')) {
      return { authorizationRevision: 6, roleIds: ['10'], userId: '88' };
    }
    return [];
  });

  let overrideConfirmValues: Record<string, unknown> | null = null;
  const originalGetValues = FormApi.prototype.getValues;
  const getValuesSpy = vi
    .spyOn(FormApi.prototype, 'getValues')
    .mockImplementation(async function (this: FormApi) {
      if (overrideConfirmValues !== null) {
        return overrideConfirmValues as never;
      }
      return await originalGetValues.call(this);
    });
  onTestFinished(() => getValuesSpy.mockRestore());

  const { modal } = await mountDialog();
  modal.setData({ id: '88', nickname: 'Alice', username: 'alice' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  overrideConfirmValues = { id: '88', roleIds: [] };
  modal.onConfirm();
  await vi.waitFor(() =>
    expect(post).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/assign-user-role',
      {
        authorizationRevision: 6,
        roleIds: [],
        userId: '88',
      },
      { __session: signedInSession },
    ),
  );
});

it('用户角色表单缺失 roleIds 字段时拒绝提交，不退化为空数组误清空', async () => {
  const roles = [{ id: '10', name: '运营角色' }];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/role/simple-list')) return roles;
    if (url.includes('/system/permission/list-user-roles')) {
      return { authorizationRevision: 5, roleIds: ['10'], userId: '88' };
    }
    return [];
  });

  let overrideConfirmValues: Record<string, unknown> | null = null;
  const originalGetValues = FormApi.prototype.getValues;
  const getValuesSpy = vi
    .spyOn(FormApi.prototype, 'getValues')
    .mockImplementation(async function (this: FormApi) {
      if (overrideConfirmValues !== null) {
        return overrideConfirmValues as never;
      }
      return await originalGetValues.call(this);
    });
  onTestFinished(() => getValuesSpy.mockRestore());

  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());

  const { modal } = await mountDialog();
  modal.setData({ id: '88', nickname: 'Alice', username: 'alice' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(findDialogButtonByText('确认').disabled).toBe(false);
  });

  overrideConfirmValues = { id: '88', roleIds: undefined };
  modal.onConfirm();
  await vi.waitFor(() =>
    expect(errorSpy).toHaveBeenCalledWith(
      '用户角色集合缺失，请重新打开弹窗后再保存',
    ),
  );
  expect(post).not.toHaveBeenCalled();
});

it.each([
  {
    assignment: {
      authorizationRevision: 5,
      roleIds: ['10', '999'],
      userId: '88',
    },
    label: '已存角色缺失于可选角色列表',
    roles: [{ id: '10', name: '运营角色' }],
  },
  {
    assignment: ['10'],
    label: '后端返回旧版裸数组缺少基线版本',
    roles: [{ id: '10', name: '运营角色' }],
  },
  {
    assignment: {
      authorizationRevision: -1,
      roleIds: ['10'],
      userId: '88',
    },
    label: '基线版本为负数',
    roles: [{ id: '10', name: '运营角色' }],
  },
])('用户角色弹窗在 $label 时禁止保存且零提交', async ({ assignment, roles }) => {
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/role/simple-list')) return roles;
    if (url.includes('/system/permission/list-user-roles')) return assignment;
    return [];
  });

  const { modal } = await mountDialog();
  modal.setData({ id: '88', nickname: 'Alice', username: 'alice' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);

  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());
  modal.onConfirm();
  await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled());
  expect(post).not.toHaveBeenCalled();
});

it('用户角色弹窗缺少用户编号时拒绝加载角色授权且零提交', async () => {
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/role/simple-list')) return [];
    return [];
  });
  const { modal } = await mountDialog();
  modal.setData({}).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  expect(get).not.toHaveBeenCalledWith(
    '/system/permission/list-user-roles',
    expect.anything(),
  );

  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());
  modal.onConfirm();
  await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled());
  expect(post).not.toHaveBeenCalled();
});

it('用户角色弹窗遇到 409 版本冲突后锁定保存并阻止旧页再次提交', async () => {
  const roles = [{ id: '10', name: '运营角色' }];
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/permission/role/simple-list')) return roles;
    if (url.includes('/system/permission/list-user-roles')) {
      return { authorizationRevision: 5, roleIds: ['10'], userId: '88' };
    }
    return [];
  });
  post.mockRejectedValueOnce(
    new BusinessError(
      {
        code: 409,
        data: null,
        error: null,
        message: '用户角色版本已变更，请刷新后重试',
      },
      {},
    ),
  );

  const { modal } = await mountDialog();
  modal.setData({ id: '88', nickname: 'Alice', username: 'alice' }).open();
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

  modal.onConfirm();
  await nextTick();
  expect(post).toHaveBeenCalledTimes(1);
});
