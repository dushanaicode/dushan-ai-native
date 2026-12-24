import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { afterAll, afterEach, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import MailTemplateSendForm from '../../dushan-frontend/apps/web-ele/src/views/system/mail/template/modules/send-form.vue';
import SmsTemplateSendForm from '../../dushan-frontend/apps/web-ele/src/views/system/sms/template/modules/send-form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src/index';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { getMailTemplate, getSmsTemplate, sendMail, sendSms } = vi.hoisted(
  () => ({
    getMailTemplate: vi.fn(),
    getSmsTemplate: vi.fn(),
    sendMail: vi.fn(),
    sendSms: vi.fn(),
  }),
);

vi.mock('#/api/system/mail/template', () => ({
  getMailTemplate,
  sendMail,
}));
vi.mock('#/api/system/sms/template', () => ({
  getSmsTemplate,
  sendSms,
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('测试发送邮件提交后提示“已提交发送，结果请在邮件日志查看”', async () => {
  const successSpy = vi
    .spyOn(ElMessage, 'success')
    .mockImplementation(() => ({ close: vi.fn() }) as never);
  getMailTemplate.mockResolvedValue({
    code: 'mail_01',
    content: '<p>验证码：{code}</p>',
    id: '1',
    params: ['code'],
  });
  sendMail.mockResolvedValue(101);

  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: MailTemplateSendForm,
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

  modal.setData({ id: '1' }).open();
  await vi.dynamicImportSettled();

  const toMailsInput = await vi.waitFor(() => {
    const input = document.querySelector<HTMLTextAreaElement>(
      'textarea[placeholder*="收件"]',
    );
    expect(input).not.toBeNull();
    return input!;
  });
  const paramInput = await vi.waitFor(() => {
    const input = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入参数 code"]',
    );
    expect(input).not.toBeNull();
    return input!;
  });

  toMailsInput.value = 'tester@example.com';
  toMailsInput.dispatchEvent(new Event('input', { bubbles: true }));
  paramInput.value = '1234';
  paramInput.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();

  await modal.onConfirm();

  await vi.waitFor(() => expect(sendMail).toHaveBeenCalledTimes(1));
  expect(successSpy).toHaveBeenCalledWith('已提交发送，结果请在邮件日志查看');
});

it('测试发送短信提交后提示“已提交发送，结果请在短信日志查看”', async () => {
  const successSpy = vi
    .spyOn(ElMessage, 'success')
    .mockImplementation(() => ({ close: vi.fn() }) as never);
  getSmsTemplate.mockResolvedValue({
    code: 'sms_01',
    content: '验证码：{code}',
    id: '2',
    params: ['code'],
  });
  sendSms.mockResolvedValue(202);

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

  modal.setData({ id: '2' }).open();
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

  mobileInput.value = '13800138000';
  mobileInput.dispatchEvent(new Event('input', { bubbles: true }));
  paramInput.value = '5678';
  paramInput.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();

  await modal.onConfirm();

  await vi.waitFor(() => expect(sendSms).toHaveBeenCalledTimes(1));
  expect(successSpy).toHaveBeenCalledWith('已提交发送，结果请在短信日志查看');
});
