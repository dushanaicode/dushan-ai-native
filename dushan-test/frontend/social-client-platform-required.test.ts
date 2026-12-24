import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import SocialClientForm from '#/views/system/social/client/modules/form.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const requests = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));

vi.mock('#/api/request', () => ({ requestClient: requests }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictData: () => undefined,
    getDictOptions: (type: string) =>
      type === 'user_type'
        ? [
            { label: '会员', value: 1 },
            { label: '管理员', value: 2 },
          ]
        : [
            { label: '开启', value: 1 },
            { label: '关闭', value: 0 },
          ],
  }),
}));

const PROVIDERS = [
  {
    codeParameter: 'auth_code',
    mode: 'browser',
    name: '支付宝',
    source: 'ALIPAY',
    type: 10,
  },
  {
    codeParameter: 'code',
    mode: 'browser',
    name: '企业微信',
    source: 'WECHAT_ENTERPRISE',
    type: 30,
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  requests.get.mockImplementation(async (url: string) => {
    if (url === '/system/social/client/types') return PROVIDERS;
    return null;
  });
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('新增社交客户端时社交平台初始为空并显示占位符，空提交报请选择社交平台', async () => {
  const validateSpy = vi.spyOn(FormApi.prototype, 'validate');
  let capturedFormApi: FormApi | undefined;
  const setValuesOrig = FormApi.prototype.setValues;
  const setValuesSpy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      capturedFormApi = this;
      return setValuesOrig.apply(this, args);
    });
  onTestFinished(() => {
    validateSpy.mockRestore();
    setValuesSpy.mockRestore();
  });

  await initComponentAdapter();
  await initSetupVbenForm();

  const [Modal, modal] = useVbenModal({
    connectedComponent: SocialClientForm,
  });
  const app = createApp(() => h(Modal));
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  modal.setData(null).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    expect(capturedFormApi).toBeDefined();
    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
  });
  await nextTick();
  await nextTick();

  const dialog = document.querySelector('[role="dialog"]')!;
  const socialLabel = [...dialog.querySelectorAll('label')].find((el) =>
    el.textContent?.includes('社交平台'),
  );
  const socialItem = socialLabel?.parentElement;
  expect(socialItem).toBeTruthy();

  const rawValues = await capturedFormApi!.getRawValues();
  expect(rawValues.socialType).toBeUndefined();
  expect(socialItem!.textContent).toContain('请选择社交平台');
  expect(socialItem!.textContent).not.toContain('0');

  await modal.onConfirm();
  await vi.waitFor(() => expect(validateSpy).toHaveBeenCalled());
  const result = await validateSpy.mock.results[0]!.value;
  expect(result.valid).toBe(false);
  expect(result.errors.socialType).toBe('请选择社交平台');
  expect(requests.post).not.toHaveBeenCalled();
});
