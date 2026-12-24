import { createApp, h, nextTick } from 'vue';

import { afterAll, afterEach, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import {
  initSetupVbenForm,
  useVbenForm,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useSendSmsFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/sms/template/data';
import SmsTemplateSendForm from '../../dushan-frontend/apps/web-ele/src/views/system/sms/template/modules/send-form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src/index';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { getSmsTemplate, sendSms } = vi.hoisted(() => ({
  getSmsTemplate: vi.fn(),
  sendSms: vi.fn(),
}));

vi.mock('#/api/system/sms/template', () => ({
  getSmsTemplate,
  sendSms,
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  vi.clearAllMocks();
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountSendSmsForm() {
  await initComponentAdapter();
  await initSetupVbenForm();
  let api!: ReturnType<typeof useVbenForm>[1];
  const app = createApp({
    setup() {
      const [Form, formApi] = useVbenForm({
        schema: useSendSmsFormSchema(),
        showDefaultActions: false,
      });
      api = formApi;
      return () => h(Form);
    },
  });
  const errors: unknown[] = [];
  app.config.errorHandler = (error) => errors.push(error);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();
  await vi.waitFor(
    () =>
      expect(
        host.querySelector('input[placeholder="请输入手机号码"]'),
      ).not.toBeNull(),
    { timeout: 10_000 },
  );
  return { api, errors, host };
}

it('测试短信表单对空手机号与非法手机号给出中文校验提示，合法手机号通过', async () => {
  const { api, errors } = await mountSendSmsForm();

  const emptyResult = await api.validate();
  expect(emptyResult.valid).toBe(false);
  expect(emptyResult.errors?.mobile).toBe('请输入手机号码');

  for (const invalidMobile of ['12345', '10012345678', '+8613800138000']) {
    await api.setValues({ mobile: invalidMobile });
    await nextTick();
    const invalidResult = await api.validate();
    expect(invalidResult.valid).toBe(false);
    expect(invalidResult.errors?.mobile).toBe('手机号格式不正确');
  }

  await api.setValues({ mobile: '13800138000' });
  await nextTick();
  const validResult = await api.validate();
  expect(validResult.valid).toBe(true);
  expect(errors).toEqual([]);
});

it('发送测试短信弹窗输入非法手机号时在提交前被拦截，不调用发送接口', async () => {
  getSmsTemplate.mockResolvedValue({
    code: 'test_01',
    content: '验证码：{code}',
    id: '10',
    params: ['code'],
  });
  sendSms.mockResolvedValue(1);

  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: SmsTemplateSendForm,
  });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });

  modal.setData({ id: '10' }).open();
  await vi.dynamicImportSettled();

  const mobileInput = await vi.waitFor(() => {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入手机号码"]',
    );
    expect(input).not.toBeNull();
    return input!;
  });
  const paramInput = await vi.waitFor(() => {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入 code"]',
    );
    expect(input).not.toBeNull();
    return input!;
  });

  mobileInput.value = '12345';
  mobileInput.dispatchEvent(new Event('input', { bubbles: true }));
  paramInput.value = '1234';
  paramInput.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();

  await modal.onConfirm();
  await nextTick();

  expect(sendSms).not.toHaveBeenCalled();
  await vi.waitFor(() => {
    expect(document.body.textContent).toContain('手机号格式不正确');
  });
});
