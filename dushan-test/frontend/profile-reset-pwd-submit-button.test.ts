import { createApp, h } from 'vue';

import {
  afterAll,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import ResetPassword from '../../dushan-frontend/apps/web-ele/src/views/_core/profile/modules/reset-pwd.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

vi.mock('#/api/core/profile', () => ({
  updateUserProfilePassword: vi.fn(async () => true),
}));
vi.mock('#/services/password-policy', () => ({
  checkPasswordLength: () => null,
  loadPasswordPolicy: vi.fn(async () => ({ maxBytes: 72, minLength: 8 })),
  passwordLengthMessage: () => '',
}));
vi.mock('#/store', () => ({
  useAuthStore: () => ({
    logout: vi.fn(),
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('个人中心修改密码表单提交按钮', () => {
  it('渲染提交按钮文案为“修改密码”且保持主按钮样式', async () => {
    await initComponentAdapter();
    await initSetupVbenForm();

    const app = createApp({
      render: () => h(ResetPassword),
    });
    await setupI18n(app);

    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    await vi.dynamicImportSettled();

    const submitButton = await vi.waitFor(() => {
      const button = host.querySelector<HTMLButtonElement>('button.el-button');
      expect(button).not.toBeNull();
      return button!;
    });

    expect(submitButton.textContent?.trim()).toBe('修改密码');
    expect(submitButton.classList.contains('is-text')).toBe(false);
  });
});
