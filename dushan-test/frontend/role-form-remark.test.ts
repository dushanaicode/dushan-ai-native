import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { DataScope } from '../../dushan-frontend/apps/web-ele/src/constants/data-scope';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import RoleForm from '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('99');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountRoleForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: RoleForm });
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

it('备注为 null 的角色只修改名称也能通过校验并原样提交备注', async () => {
  const detail = {
    authorizationRevision: 2,
    code: 'auditor',
    dataScope: DataScope.ALL,
    id: '42',
    name: '审核员',
    remark: null,
    sort: 1,
  };
  get.mockResolvedValue(detail);
  const validate = vi.spyOn(FormApi.prototype, 'validate');
  onTestFinished(() => validate.mockRestore());

  const { modal } = await mountRoleForm();

  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();
  expect(get).toHaveBeenCalledExactlyOnceWith(
    '/system/permission/role/get?id=42',
  );
  const nameInput = () =>
    document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入角色名称"]',
    );
  await vi.waitFor(() => expect(nameInput()?.value).toBe(detail.name));
  const input = nameInput()!;
  input.value = '复核员';
  input.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();
  modal.onConfirm();

  await expect.soft(validate.mock.results[0]!.value).resolves.toMatchObject({
    valid: true,
  });
  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/permission/role/update',
      {
        code: 'auditor',
        id: '42',
        name: '复核员',
        remark: null,
        sort: 1,
      },
      { __session: signedInSession },
    ),
  );
});

it('编辑角色详情加载失败时保持编辑态、禁用保存且绝不退化为新建提交', async () => {
  get.mockRejectedValueOnce(new Error('角色详情服务不可用'));

  const { modal } = await mountRoleForm();
  modal.setData({ id: '42', name: '审核员' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  const dialog = document.querySelector('[role="dialog"]');
  expect(dialog?.textContent).toContain('修改角色');
  expect(dialog?.textContent).not.toContain('新增角色');
  expect(findDialogButtonByText('确认').disabled).toBe(true);

  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());
  modal.onConfirm();
  await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled());
  expect(post).not.toHaveBeenCalled();
  expect(put).not.toHaveBeenCalled();
});

it('编辑角色缺少编号时报错锁定且不发送请求', async () => {
  const { modal } = await mountRoleForm();
  modal.setData({ name: '无编号角色' }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(document.querySelector('.el-alert')).not.toBeNull();
  });
  expect(findDialogButtonByText('确认').disabled).toBe(true);
  expect(get).not.toHaveBeenCalled();

  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());
  modal.onConfirm();
  await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled());
  expect(post).not.toHaveBeenCalled();
  expect(put).not.toHaveBeenCalled();
});
