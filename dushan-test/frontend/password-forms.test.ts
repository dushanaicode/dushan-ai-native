/* eslint-disable vue/one-component-per-file -- 表单外壳与挂载宿主用于验证实际页面 schema。 */
import type { Component } from 'vue';

import type { AuthApi } from '#/api/core/auth';

import { createApp, defineComponent, nextTick } from 'vue';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import Recovery from '#/views/_core/authentication/forget-password.vue';
import Login from '#/views/_core/authentication/login.vue';
import Register from '#/views/_core/authentication/register.vue';
import ResetPassword from '#/views/_core/profile/modules/reset-pwd.vue';
import {
  useFormSchema,
  useResetPasswordFormSchema,
} from '#/views/system/user/data';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const stubs = vi.hoisted(() => ({
  loadPolicy: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  updatePassword: vi.fn(),
  resetForm: vi.fn(),
  schema: [] as any[],
  profileOptions: {} as any,
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

vi.mock('#/services/password-policy', async (importOriginal) => ({
  ...(await importOriginal<typeof import('#/services/password-policy')>()),
  loadPasswordPolicy: stubs.loadPolicy,
}));
vi.mock('#/api/core/auth', () => ({
  isRegistrationEnabled: async () => false,
}));
vi.mock('#/api/core/profile', () => ({
  updateUserProfilePassword: stubs.updatePassword,
}));
vi.mock('#/api/core/qr-login', () => ({ isQrLoginEnabled: async () => false }));
vi.mock('#/api/system/dept', () => ({ getSimpleDeptList: vi.fn() }));
vi.mock('#/api/system/post', () => ({ getSimplePostList: vi.fn() }));
vi.mock('#/api/system/role', () => ({ getSimpleRoleList: vi.fn() }));
vi.mock('#/store', () => ({
  useAuthStore: () => ({
    authLogin: stubs.login,
    loginLoading: false,
    logout: stubs.logout,
  }),
}));
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock('#/services/qr-login', () => ({ isMobileWeb: () => true }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));
vi.mock('#/components', async () => {
  const { defineComponent } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      setup(_props, { expose }) {
        expose({ verify: async () => null });
        return () => null;
      },
    }),
  };
});
vi.mock('#/views/_core/authentication/social-login-options.vue', () => ({
  default: { render: () => null },
}));
vi.mock('vue-router', () => ({ useRouter: () => ({ replace: vi.fn() }) }));
vi.mock('@vben/locales', () => ({
  $t: (key: string, values: number[] = []) =>
    `${key} ${values.join(' ')}`.trim(),
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/index.ts',
  async (importOriginal) => {
    const actual =
      await importOriginal<
        typeof import('../../dushan-frontend/packages/effects/common-ui/src/index.ts')
      >();
    const { defineComponent, watchEffect } = await import('vue');
    const SchemaForm = defineComponent({
      props: { formSchema: { type: Array, required: true } },
      setup(props, { expose }) {
        watchEffect(() => {
          stubs.schema = props.formSchema;
        });
        expose({ getFormApi: () => ({ setValues: vi.fn() }) });
        return () => null;
      },
    });
    return {
      ...actual,
      AuthenticationForgetPassword: SchemaForm,
      AuthenticationLogin: SchemaForm,
      AuthenticationRegister: SchemaForm,
    };
  },
);
vi.mock('#/adapter/form', async () => {
  const { z } =
    await import('../../dushan-frontend/packages/effects/common-ui/src/index.ts');
  return {
    z,
    useVbenForm: (options: any) => {
      stubs.schema = options.schema;
      stubs.profileOptions = options;
      return [{ render: () => null }, { resetForm: stubs.resetForm }];
    },
  };
});

const cleanups: Array<() => void> = [];

async function mount(component: Component) {
  const app = createApp(component);
  const element = document.createElement('div');
  const instance = app.mount(element);
  cleanups.push(() => {
    app.unmount();
    element.remove();
  });
  await nextTick();
  await nextTick();
  return (instance.$ as unknown as { setupState: any }).setupState;
}

function adminForm(schema: typeof useFormSchema) {
  return defineComponent({
    setup() {
      stubs.schema = schema();
      return () => null;
    },
  });
}

const forms = [
  ['registration', Register, 'password'],
  ['recovery', Recovery, 'password'],
  ['profile new password', ResetPassword, 'newPassword'],
  ['profile confirmation', ResetPassword, 'confirmPassword'],
  ['admin create user', adminForm(useFormSchema), 'password'],
  ['admin reset password', adminForm(useResetPasswordFormSchema), 'password'],
] as const;

function fieldRules(fieldName: string, value: string) {
  const field = stubs.schema.find((entry) => entry.fieldName === fieldName);
  return field.dependencies?.rules
    ? field.dependencies.rules({ oldPassword: 'previous', newPassword: value })
    : field.rules;
}

beforeEach(() => {
  vi.resetAllMocks();
  stubs.loadPolicy.mockResolvedValue({ minLength: 12, maxBytes: 72 });
  stubs.schema = [];
});
afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

it('requires a username and password on the login form', async () => {
  await mount(Login);
  expect(stubs.schema.map((field) => field.fieldName)).toEqual([
    'username',
    'password',
  ]);
  for (const field of stubs.schema) {
    expect(field.rules.safeParse('').success).toBe(false);
    expect(field.rules.safeParse('valid').success).toBe(true);
  }
});

describe.each(forms)('%s', (_name, component, fieldName) => {
  it('uses the backend minimum and UTF-8 byte maximum', async () => {
    await mount(component);
    expect(stubs.loadPolicy).toHaveBeenCalledOnce();
    const tooShort = fieldRules(fieldName, 'a'.repeat(11)).safeParse(
      'a'.repeat(11),
    );
    expect(tooShort.success).toBe(false);
    expect(tooShort.error.issues[0].message).toBe(
      'authentication.passwordPolicy.tooShort 12',
    );
    for (const value of ['a'.repeat(12), 'a'.repeat(72), '汉'.repeat(24)]) {
      expect(fieldRules(fieldName, value).safeParse(value).success).toBe(true);
    }
    for (const value of ['a'.repeat(73), '汉'.repeat(25)]) {
      const result = fieldRules(fieldName, value).safeParse(value);
      expect(result.success).toBe(false);
      expect(result.error.issues[0].message).toBe(
        'authentication.passwordPolicy.tooLong 72',
      );
    }
  });

  it('only requires a value while the policy is pending, then applies the resolved policy', async () => {
    const response = deferred<AuthApi.PasswordPolicyRespVO>();
    stubs.loadPolicy.mockReturnValueOnce(response.promise);
    await mount(component);
    expect(fieldRules(fieldName, '').safeParse('').success).toBe(false);
    expect(fieldRules(fieldName, '').safeParse(undefined).success).toBe(false);
    for (const value of ['a', '汉'.repeat(25)]) {
      expect(fieldRules(fieldName, value).safeParse(value).success).toBe(true);
    }
    response.resolve({ minLength: 12, maxBytes: 72 });
    await nextTick();
    expect(fieldRules(fieldName, 'a').safeParse('a').success).toBe(false);
  });

  it('keeps required validation and delegates length to the backend after a load failure', async () => {
    stubs.loadPolicy.mockRejectedValueOnce(new Error('offline'));
    await mount(component);
    expect(fieldRules(fieldName, '').safeParse('').success).toBe(false);
    for (const value of ['a', '汉'.repeat(25)]) {
      expect(fieldRules(fieldName, value).safeParse(value).success).toBe(true);
    }
  });
});

describe('profile and administrator password schemas', () => {
  it('requires the old password and checks only its byte maximum', async () => {
    await mount(ResetPassword);
    const rules = fieldRules('oldPassword', '');
    expect(rules.safeParse('').success).toBe(false);
    expect(rules.safeParse('a').success).toBe(true);
    expect(rules.safeParse('汉'.repeat(24)).success).toBe(true);
    const tooLong = rules.safeParse('汉'.repeat(25));
    expect(tooLong.success).toBe(false);
    expect(tooLong.error.issues[0].message).toBe(
      'authentication.passwordPolicy.tooLong 72',
    );
  });

  it('preserves equality checks, submits only old/new passwords and logs out', async () => {
    await mount(ResetPassword);
    const newField = stubs.schema.find(
      (field) => field.fieldName === 'newPassword',
    );
    const confirmField = stubs.schema.find(
      (field) => field.fieldName === 'confirmPassword',
    );
    const value = 'a'.repeat(12);
    const same = newField.dependencies
      .rules({ oldPassword: value })
      .safeParse(value);
    expect(same.error.issues[0].message).toBe(
      'authentication.changePassword.sameAsOld',
    );
    const mismatch = confirmField.dependencies
      .rules({ newPassword: value })
      .safeParse('b'.repeat(12));
    expect(mismatch.error.issues[0].message).toBe(
      'authentication.changePassword.mismatch',
    );
    await stubs.profileOptions.handleSubmit({
      oldPassword: 'old',
      newPassword: value,
      confirmPassword: value,
    });
    expect(stubs.updatePassword).toHaveBeenCalledExactlyOnceWith(
      {
        oldPassword: 'old',
        newPassword: value,
      },
      { __session: signedInSession },
    );
    expect(stubs.resetForm).toHaveBeenCalledOnce();
    expect(stubs.logout).toHaveBeenCalledExactlyOnceWith(
      false,
      signedInSession,
    );
  });

  it.each([useFormSchema, useResetPasswordFormSchema])(
    'has no character maxlength on administrator passwords',
    async (schema) => {
      await mount(adminForm(schema));
      const field = stubs.schema.find(
        (entry) => entry.fieldName === 'password',
      );
      expect(field.componentProps).not.toHaveProperty('maxlength');
      expect(field.label).toMatch(/^authentication\.changePassword\./);
      expect(field.componentProps.placeholder).toMatch(
        /^authentication\.changePassword\./,
      );
    },
  );
});

async function mountPasswordDialog(value: string) {
  const state = await mount(Login);
  state.passwordChangeVisible = true;
  state.pendingSession = signedInSession;
  state.pendingCredentials = { username: 'imported', password: 'old' };
  state.newPassword = value;
  state.confirmPassword = value;
  return state;
}

describe('forced password change policy', () => {
  it.each([
    ['a'.repeat(11), 'authentication.passwordPolicy.tooShort 12'],
    ['a'.repeat(12), ''],
    ['汉'.repeat(24), ''],
    ['汉'.repeat(25), 'authentication.passwordPolicy.tooLong 72'],
  ])('validates %s before login', async (value, error) => {
    const state = await mountPasswordDialog(value);
    await state.handlePasswordChange();
    expect(state.passwordChangeError).toBe(error);
    const params = {
      username: 'imported',
      password: 'old',
      newPassword: value,
      verification: undefined,
    };
    expect(stubs.login.mock.calls).toStrictEqual(
      error ? [] : [[params, undefined, signedInSession]],
    );
  });

  it('awaits the pending policy before validating and submitting', async () => {
    const response = deferred<AuthApi.PasswordPolicyRespVO>();
    stubs.loadPolicy.mockReturnValueOnce(response.promise);
    const state = await mountPasswordDialog('a'.repeat(11));
    const submission = state.handlePasswordChange();
    expect(stubs.login).not.toHaveBeenCalled();
    expect(state.passwordChangeError).toBe('');
    response.resolve({ minLength: 12, maxBytes: 72 });
    await submission;
    expect(state.passwordChangeError).toBe(
      'authentication.passwordPolicy.tooShort 12',
    );
    expect(stubs.login).not.toHaveBeenCalled();
  });

  it.each(['', 'a', '汉'.repeat(25)])(
    'uses only required length validation after failure (%s)',
    async (value) => {
      stubs.loadPolicy.mockRejectedValueOnce(new Error('offline'));
      const state = await mountPasswordDialog(value);
      await state.handlePasswordChange();
      expect(stubs.login).toHaveBeenCalledTimes(value ? 1 : 0);
      if (!value)
        expect(state.passwordChangeError).toBe(
          'authentication.forceChangePassword.newPasswordTip',
        );
    },
  );

  it('does not submit cleared credentials when the dialog closes while loading', async () => {
    const response = deferred<AuthApi.PasswordPolicyRespVO>();
    stubs.loadPolicy.mockReturnValueOnce(response.promise);
    const state = await mountPasswordDialog('a'.repeat(12));
    const submission = state.handlePasswordChange();
    state.closePasswordDialog();
    response.resolve({ minLength: 12, maxBytes: 72 });
    await submission;
    expect(stubs.login).not.toHaveBeenCalled();
  });
});
