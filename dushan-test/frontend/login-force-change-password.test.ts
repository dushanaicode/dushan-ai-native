/* eslint-disable vue/one-component-per-file -- 登录表单与验证码分别使用组件测试替身。 */
import type { AuthApi } from '#/api/core/auth';

import { createApp, h, KeepAlive, nextTick, ref } from 'vue';

import { ElMessage } from 'element-plus';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  AUTH_PASSWORD_CHANGE_REQUIRED,
  BusinessError,
} from '#/api/business-error';
import { loginApi } from '#/api/core/auth';
import { useAuthStore } from '#/store';
import Login from '#/views/_core/authentication/login.vue';

const stubs = vi.hoisted(() => ({
  authLogin: vi.fn(),
  post: vi.fn(),
  sessionSnapshot: { generation: 'login-gen', token: null, userId: null },
  setValues: vi.fn(),
  submit: (_values: { password: string; username: string }) => {},
  verify: vi.fn(),
}));

vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: () => stubs.sessionSnapshot }),
}));

vi.mock('#/api/request', () => ({
  anonymousClient: {
    post: stubs.post,
    get: async () => ({ minLength: 8, maxBytes: 72 }),
  },
  authenticationClient: {},
  requestClient: {},
}));
vi.mock('#/api/core/qr-login', () => ({ isQrLoginEnabled: async () => false }));
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock('#/services/qr-login', () => ({ isMobileWeb: () => true }));
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/views/_core/authentication/social-login-options.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/store', async () => {
  const { reactive } = await import('vue');
  const store = reactive({ authLogin: stubs.authLogin, loginLoading: false });
  return { useAuthStore: () => store };
});
vi.mock('#/components', async () => {
  const { defineComponent } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      setup(_props, { expose }) {
        expose({ verify: stubs.verify });
        return () => null;
      },
    }),
  };
});
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/ui/authentication/login.vue',
  async () => {
    const { defineComponent } = await import('vue');
    return {
      default: defineComponent({
        emits: ['submit'],
        setup(_props, { emit, expose }) {
          stubs.submit = (values) => emit('submit', values);
          expose({ getFormApi: () => ({ setValues: stubs.setValues }) });
          return () => null;
        },
      }),
    };
  },
);

const cleanups: Array<() => void> = [];
const credentials = { username: 'imported', password: 'Initial123' };

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

function businessError(code: number, message: string) {
  return new BusinessError({ code, message, data: null, error: null }, {});
}

async function mountPage() {
  const visible = ref(true);
  const login = ref<InstanceType<typeof Login>>();
  const element = document.createElement('div');
  document.body.append(element);
  const app = createApp(() =>
    h(KeepAlive, () => (visible.value ? h(Login, { ref: login }) : null)),
  );
  app.mount(element);
  cleanups.push(() => {
    app.unmount();
    element.remove();
  });
  await nextTick();
  const state = (
    login.value!.$ as unknown as {
      setupState: {
        confirmPassword: string;
        newPassword: string;
        passwordChangeError: string;
        passwordChangeVisible: boolean;
        pendingCredentials: { password: string; username: string };
      };
    }
  ).setupState;
  return { visible, state };
}

async function openPasswordDialog() {
  const page = await mountPage();
  stubs.post.mockRejectedValueOnce(
    businessError(AUTH_PASSWORD_CHANGE_REQUIRED, 'Change password first'),
  );
  stubs.submit({ ...credentials });
  await vi.waitFor(() =>
    expect(document.querySelector('#login-new-password')).not.toBeNull(),
  );
  return page;
}

async function fillPasswords(password: string, confirmation = password) {
  for (const [id, value] of [
    ['login-new-password', password],
    ['login-confirm-password', confirmation],
  ] as const) {
    const input = document.querySelector<HTMLInputElement>(`#${id}`)!;
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }
  await nextTick();
}

function passwordForm() {
  return document
    .querySelector<HTMLInputElement>('#login-new-password')!
    .closest('form')!;
}

async function submitPassword() {
  passwordForm().dispatchEvent(
    new Event('submit', { bubbles: true, cancelable: true }),
  );
  await nextTick();
}

function expectCleared(state: Awaited<ReturnType<typeof mountPage>>['state']) {
  expect(state.passwordChangeVisible).toBe(false);
  expect(state.pendingCredentials).toEqual({ username: '', password: '' });
  expect(state.newPassword).toBe('');
  expect(state.confirmPassword).toBe('');
  expect(state.passwordChangeError).toBe('');
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
}

beforeEach(() => {
  vi.resetAllMocks();
  vi.stubEnv('VITE_APP_REGISTER_ENABLE', 'false');
  localStorage.clear();
  sessionStorage.clear();
  useAuthStore().loginLoading = false;
  stubs.authLogin.mockImplementation(async (params: AuthApi.LoginParams) => {
    useAuthStore().loginLoading = true;
    try {
      return await loginApi(params);
    } finally {
      useAuthStore().loginLoading = false;
    }
  });
  stubs.post.mockResolvedValue({ accessToken: 'login-token', userId: '1' });
  stubs.verify.mockResolvedValue({ verification: 'first-proof' });
  vi.spyOn(ElMessage, 'error').mockImplementation(() => ({ close: vi.fn() }));
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.restoreAllMocks();
  vi.unstubAllEnvs();
});

describe('first login password change', () => {
  it.each([null, { verification: 'first-proof' }])(
    'submits credentials once without resetting the form on success (%j)',
    async (proof) => {
      const { state } = await mountPage();
      stubs.verify.mockResolvedValueOnce(proof);
      stubs.submit({ ...credentials });
      await vi.waitFor(() => expect(stubs.post).toHaveBeenCalledOnce());
      const params = { ...credentials, verification: proof?.verification };
      expect(stubs.authLogin.mock.calls).toStrictEqual([
        [params, undefined, stubs.sessionSnapshot],
      ]);
      expect(stubs.post.mock.calls).toStrictEqual([
        [
          '/system/auth/login',
          params,
          { withCredentials: true, errorMessageMode: 'form' },
        ],
      ]);
      await vi.waitFor(() => expect(useAuthStore().loginLoading).toBe(false));
      expectCleared(state);
      expect(stubs.setValues).not.toHaveBeenCalled();
    },
  );

  it.each(['deactivation', 'unmount'])(
    'does not reset an unopened password dialog on %s',
    async (lifecycle) => {
      const { state, visible } = await mountPage();
      if (lifecycle === 'deactivation') {
        visible.value = false;
        await nextTick();
      } else {
        cleanups.pop()!();
      }
      expectCleared(state);
      expect(stubs.setValues).not.toHaveBeenCalled();
    },
  );

  it('opens the dialog for the backend requirement without a generic error', async () => {
    const { state } = await openPasswordDialog();
    expect(state.passwordChangeVisible).toBe(true);
    expect(state.pendingCredentials).toStrictEqual(credentials);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(stubs.post).toHaveBeenCalledWith(
      '/system/auth/login',
      { ...credentials, verification: 'first-proof' },
      { withCredentials: true, errorMessageMode: 'form' },
    );
  });

  it.each([
    ['Changed123', 'Other123', 'mismatch'],
    ['Short12', 'Short12', 'tooShort'],
    ['a'.repeat(73), 'a'.repeat(73), 'tooLong'],
    ['Initial123', 'Initial123', 'sameAsOld'],
    ['Changed123', '', 'confirmRequired'],
  ])(
    'rejects invalid passwords (%s, %s)',
    async (password, confirmation, errorKey) => {
      await openPasswordDialog();
      await fillPasswords(password, confirmation);
      await submitPassword();
      expect(stubs.authLogin).toHaveBeenCalledTimes(1);
      expect(stubs.verify).toHaveBeenCalledTimes(1);
      await vi.waitFor(() =>
        expect(document.querySelector('[role="alert"]')!.textContent).toBe(
          `authentication.${errorKey === 'tooShort' || errorKey === 'tooLong' ? 'passwordPolicy' : 'forceChangePassword'}.${errorKey}`,
        ),
      );
    },
  );

  it.each([8, 72])(
    'accepts %s characters, reacquires captcha and clears state on success',
    async (length) => {
      const { state, visible } = await openPasswordDialog();
      const password = 'A'.repeat(length);
      await fillPasswords(password);
      stubs.verify.mockResolvedValueOnce({ verification: 'fresh-proof' });
      await submitPassword();
      await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(false));
      expect(stubs.verify).toHaveBeenCalledTimes(2);
      expect(stubs.authLogin).toHaveBeenLastCalledWith(
        {
          ...credentials,
          newPassword: password,
          verification: 'fresh-proof',
        },
        undefined,
        stubs.sessionSnapshot,
      );
      expect(stubs.post).toHaveBeenLastCalledWith(
        '/system/auth/login',
        { ...credentials, newPassword: password, verification: 'fresh-proof' },
        { withCredentials: true, errorMessageMode: 'form' },
      );
      expectCleared(state);
      visible.value = false;
      await nextTick();
      expect(stubs.setValues).toHaveBeenCalledExactlyOnceWith({
        username: '',
        password: '',
      });
    },
  );

  it('keeps the dialog open and displays the backend policy error before a retry', async () => {
    const { state } = await openPasswordDialog();
    await fillPasswords('Changed123');
    stubs.post.mockRejectedValueOnce(
      businessError(1_002_003_014, 'Backend password policy'),
    );
    await submitPassword();
    await vi.waitFor(() =>
      expect(ElMessage.error).toHaveBeenCalledWith('Backend password policy'),
    );
    expect(state.passwordChangeVisible).toBe(true);
    expect(state.pendingCredentials).toStrictEqual(credentials);
    expect(state.newPassword).toBe('Changed123');
    expect(stubs.setValues).not.toHaveBeenCalled();
    await fillPasswords('Different456');
    await submitPassword();
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(false));
    expect(stubs.verify).toHaveBeenCalledTimes(3);
    expectCleared(state);
    expect(stubs.setValues).toHaveBeenCalledExactlyOnceWith({
      username: '',
      password: '',
    });
  });

  it.each([1_002_000_000, 1_002_000_019])(
    'still displays ordinary login error %s',
    async (code) => {
      const { state } = await mountPage();
      stubs.post.mockRejectedValueOnce(
        businessError(code, 'Backend login error'),
      );
      stubs.submit({ ...credentials });
      await vi.waitFor(() =>
        expect(ElMessage.error).toHaveBeenCalledExactlyOnceWith(
          'Backend login error',
        ),
      );
      expect(state.passwordChangeVisible).toBe(false);
      expect(state.pendingCredentials).toEqual({ username: '', password: '' });
    },
  );

  it('cancels without retaining credentials and reopens with empty password inputs', async () => {
    const { state } = await openPasswordDialog();
    await fillPasswords('Changed123');
    passwordForm()
      .querySelector<HTMLButtonElement>('button[type="button"]')!
      .click();
    await nextTick();
    expectCleared(state);
    expect(stubs.setValues).toHaveBeenCalledExactlyOnceWith({
      username: '',
      password: '',
    });
    stubs.post.mockRejectedValueOnce(
      businessError(AUTH_PASSWORD_CHANGE_REQUIRED, 'Change password'),
    );
    stubs.submit({ username: 'another', password: 'Another123' });
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(true));
    expect(state.pendingCredentials).toEqual({
      username: 'another',
      password: 'Another123',
    });
    expect(state.newPassword).toBe('');
    expect(state.confirmPassword).toBe('');
  });

  it('clears passwords when the cached login page is deactivated', async () => {
    const { state, visible } = await openPasswordDialog();
    await fillPasswords('Changed123');
    visible.value = false;
    await nextTick();
    expectCleared(state);
    expect(stubs.setValues).toHaveBeenCalledExactlyOnceWith({
      username: '',
      password: '',
    });
  });

  it('resets the form once when an open password dialog is unmounted', async () => {
    const { state } = await openPasswordDialog();
    await fillPasswords('Changed123');
    cleanups.pop()!();
    expectCleared(state);
    expect(stubs.setValues).toHaveBeenCalledExactlyOnceWith({
      username: '',
      password: '',
    });
  });

  it('does not restore credentials when a pending login fails after deactivation', async () => {
    const { state, visible } = await mountPage();
    const response = deferred<AuthApi.LoginResult>();
    stubs.post.mockReturnValueOnce(response.promise);
    stubs.submit({ ...credentials });
    await vi.waitFor(() => expect(stubs.post).toHaveBeenCalledTimes(1));
    visible.value = false;
    await nextTick();
    response.reject(
      businessError(AUTH_PASSWORD_CHANGE_REQUIRED, 'Change password'),
    );
    await vi.waitFor(() => expect(useAuthStore().loginLoading).toBe(false));
    expectCleared(state);
    expect(stubs.setValues).not.toHaveBeenCalled();
  });

  it('aborts a cancelled second captcha without logging in or closing the dialog', async () => {
    const { state } = await openPasswordDialog();
    await fillPasswords('Changed123');
    stubs.verify.mockRejectedValueOnce(
      new DOMException('Cancelled', 'AbortError'),
    );
    await submitPassword();
    expect(stubs.authLogin).toHaveBeenCalledTimes(1);
    expect(state.passwordChangeVisible).toBe(true);
    expect(ElMessage.error).not.toHaveBeenCalled();
    expect(
      passwordForm().querySelector<HTMLButtonElement>('button[type="submit"]')!
        .disabled,
    ).toBe(false);
  });

  it('prevents duplicate submissions during captcha and the login request', async () => {
    const { state } = await openPasswordDialog();
    await fillPasswords('Changed123');
    const captcha = deferred<{ verification: string }>();
    const response = deferred<AuthApi.LoginResult>();
    stubs.verify.mockReturnValueOnce(captcha.promise);
    stubs.post.mockReturnValueOnce(response.promise);
    await submitPassword();
    await submitPassword();
    expect(stubs.verify).toHaveBeenCalledTimes(2);
    expect(
      passwordForm().querySelector<HTMLButtonElement>('button[type="submit"]')!
        .disabled,
    ).toBe(true);
    expect(
      passwordForm().querySelector<HTMLButtonElement>('button[type="button"]')!
        .disabled,
    ).toBe(true);
    captcha.resolve({ verification: 'fresh-proof' });
    await vi.waitFor(() => expect(stubs.authLogin).toHaveBeenCalledTimes(2));
    await submitPassword();
    expect(stubs.verify).toHaveBeenCalledTimes(2);
    expect(stubs.authLogin).toHaveBeenCalledTimes(2);
    response.resolve({ accessToken: 'login-token', userId: '1' });
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(false));
    expectCleared(state);
    expect(stubs.setValues).toHaveBeenCalledExactlyOnceWith({
      username: '',
      password: '',
    });
  });
});
