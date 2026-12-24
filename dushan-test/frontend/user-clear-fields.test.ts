import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import UserForm from '../../dushan-frontend/apps/web-ele/src/views/system/user/modules/form.vue';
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
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '男', value: 1 },
      { label: '女', value: 2 },
      { label: '未知', value: 0 },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('100');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

async function mountUserForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: UserForm });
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

it('编辑用户清空手机号、备注和性别时显式提交 null', async () => {
  const detail = {
    email: 'tester@example.com',
    id: '42',
    mobile: '13800138000',
    nickname: '测试用户',
    postIds: [],
    remark: '旧备注',
    sex: 1,
    username: 'tester01',
  };
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/user/get')) return detail;
    return [];
  });

  const capturedForms: FormApi[] = [];
  const origSetValues = FormApi.prototype.setValues;
  const setValuesSpy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!capturedForms.includes(this)) capturedForms.push(this);
      return origSetValues.apply(this, args);
    });
  onTestFinished(() => setValuesSpy.mockRestore());

  const { modal } = await mountUserForm();
  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  const mobileInput = () =>
    document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入手机号"]',
    );
  const remarkInput = () =>
    document.querySelector<HTMLTextAreaElement>(
      'textarea[placeholder="请输入备注"]',
    );
  await vi.waitFor(() => {
    expect(mobileInput()?.value).toBe(detail.mobile);
    expect(remarkInput()?.value).toBe(detail.remark);
  });

  const mobile = mobileInput()!;
  mobile.value = '';
  mobile.dispatchEvent(new Event('input', { bubbles: true }));

  const remark = remarkInput()!;
  remark.value = '';
  remark.dispatchEvent(new Event('input', { bubbles: true }));

  await capturedForms[0]!.setFieldValue('sex', undefined);
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/user/update',
      expect.objectContaining({
        id: '42',
        mobile: null,
        remark: null,
        sex: null,
      }),
      { __session: signedInSession },
    ),
  );
});

it('编辑用户未清空的性别为 0 时保留 0，清空时仍提交 null', async () => {
  const detail = {
    id: '43',
    mobile: '13900139000',
    nickname: '未知性别用户',
    postIds: [],
    remark: '',
    sex: 0,
    username: 'tester02',
  };
  get.mockImplementation(async (url: string) => {
    if (url.includes('/system/user/get')) return detail;
    return [];
  });

  const capturedForms: FormApi[] = [];
  const origSetValues = FormApi.prototype.setValues;
  const setValuesSpy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!capturedForms.includes(this)) capturedForms.push(this);
      return origSetValues.apply(this, args);
    });
  onTestFinished(() => setValuesSpy.mockRestore());

  const { modal } = await mountUserForm();
  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  const mobileInput = () =>
    document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入手机号"]',
    );
  await vi.waitFor(() => expect(mobileInput()?.value).toBe(detail.mobile));

  await capturedForms[0]!.setFieldValue('sex', undefined);
  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() =>
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/system/user/update',
      expect.objectContaining({
        id: '43',
        sex: null,
      }),
      { __session: signedInSession },
    ),
  );
  const payload = put.mock.calls[0]?.[1] as Record<string, unknown>;
  expect('mobile' in payload).toBe(false);
});
