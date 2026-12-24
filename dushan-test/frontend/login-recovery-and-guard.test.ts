/* eslint-disable vue/one-component-per-file -- 覆盖登录、注册、找回密码、路由守卫与外部会话同步恢复边界。 */
import { createApp, h, KeepAlive, nextTick, ref } from 'vue';
import {
  createMemoryHistory,
  createRouter,
  createWebHashHistory,
  createWebHistory,
} from 'vue-router';

import { AxiosError } from '@vben/request';
import { initStores, useAccessStore, useUserStore } from '@vben/stores';

import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest';

import { anonymousClient } from '#/api/request';
import { createRouterGuard } from '#/router/guard';
import {
  createExternalSessionSyncHandler,
  handleExternalSessionSyncFailure,
  installSessionAccess,
  resolveDynamicPageTitle,
} from '#/router/session-access';
import {
  SessionChangedError,
  SessionCoordinator,
} from '#/services/session/coordinator';

const stubs = vi.hoisted(() => ({
  adapter: vi.fn(),
  authLogin: vi.fn(),
  authRegister: vi.fn(),
  confirm: vi.fn(),
  elError: vi.fn(),
  elWarning: vi.fn(),
  fetchUserInfo: vi.fn(),
  forceEmptyIssues: false,
  generateAccess: vi.fn(),
  mountCaptcha: true,
  schema: [] as any[],
  session: undefined as unknown as SessionCoordinator,
  submitLogin: undefined as ((values: Record<string, unknown>) => void) | undefined,
  submitRegister:
    undefined as ((values: Record<string, unknown>) => void) | undefined,
  verify: vi.fn(),
}));

vi.mock('@vben/hooks', () => ({
  useAppConfig: () => ({ apiURL: 'http://testserver/admin-api' }),
}));
vi.mock('@vben/preferences', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@vben/preferences')>();
  return {
    ...actual,
    preferences: {
      ...actual.preferences,
      app: {
        ...actual.preferences.app,
        defaultHomePath: '/home',
        enableRefreshToken: false,
        locale: 'zh-CN',
      },
      transition: { ...actual.preferences.transition, progress: false },
    },
  };
});
vi.mock('@vben/locales', () => ({
  $t: (key: string, values: number[] = []) =>
    `${key} ${values.join(' ')}`.trim(),
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('element-plus', async () => {
  const { defineComponent, h: createElement } = await import('vue');
  const control = (tag: string) =>
    defineComponent({
      setup:
        (_, { attrs, slots }) =>
        () =>
          createElement(tag, attrs, slots.default?.()),
    });
  return {
    ElButton: control('button'),
    ElDialog: defineComponent({
      props: { modelValue: Boolean },
      setup:
        (props, { slots }) =>
        () =>
          props.modelValue
            ? createElement('div', { 'data-dialog': '' }, slots.default?.())
            : null,
    }),
    ElInput: defineComponent({
      props: { id: String, modelValue: String },
      emits: ['update:modelValue'],
      setup:
        (props, { emit }) =>
        () =>
          createElement('input', {
            id: props.id,
            value: props.modelValue,
            onInput: (event: Event) =>
              emit('update:modelValue', (event.target as HTMLInputElement).value),
          }),
    }),
    ElMessage: {
      error: stubs.elError,
      success: vi.fn(),
      warning: stubs.elWarning,
    },
    ElMessageBox: { confirm: stubs.confirm },
    ElNotification: vi.fn(),
  };
});
vi.mock('#/services/session/runtime', () => ({
  getSession: () => stubs.session,
}));
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock('#/router/access', () => ({ generateAccess: stubs.generateAccess }));
vi.mock('#/router/routes', () => ({
  accessRoutes: [],
  coreRouteNames: ['Login'],
}));
vi.mock('#/views/_core/authentication/social-login-options.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/store', async () => {
  const { reactive } = await import('vue');
  const store = reactive({
    authLogin: stubs.authLogin,
    authRegister: stubs.authRegister,
    fetchUserInfo: stubs.fetchUserInfo,
    loginLoading: false,
  });
  return { useAuthStore: () => store };
});
vi.mock('#/components', async () => {
  const { defineComponent } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      setup(_props, { expose }) {
        if (stubs.mountCaptcha) {
          expose({ verify: stubs.verify });
        }
        return () => null;
      },
    }),
  };
});
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/index.ts',
  async (importOriginal) => {
    const actual =
      await importOriginal<
        typeof import('../../dushan-frontend/packages/effects/common-ui/src/index.ts')
      >();
    const { defineComponent, h: createElement, watchEffect } =
      await import('vue');
    const wrappedZ = {
      ...actual.z,
      object: (shape: any) => {
        const schema = actual.z.object(shape);
        if (!stubs.forceEmptyIssues) return schema;
        const originalRefine = schema.refine.bind(schema);
        schema.refine = (...args: any[]) => {
          const refined = (originalRefine as any)(...args);
          refined.safeParse = () => ({
            error: { issues: [] },
            success: false,
          });
          return refined;
        };
        return schema;
      },
    };
    return {
      ...actual,
      z: wrappedZ,
      AuthenticationLogin: defineComponent({
        props: {
          formSchema: Array,
          loading: Boolean,
          showQrcodeLogin: Boolean,
          showRegister: Boolean,
        },
        emits: ['submit'],
        setup(props, { emit, expose, slots }) {
          stubs.submitLogin = (values) => emit('submit', values);
          expose({ getFormApi: () => ({ setValues: vi.fn() }) });
          return () =>
            createElement('div', [
              props.showQrcodeLogin
                ? createElement('button', { 'data-qr-entry': '' }, 'qr-entry')
                : null,
              slots['third-party-login']?.(),
            ]);
        },
      }),
      AuthenticationRegister: defineComponent({
        props: { formSchema: Array, loading: Boolean },
        emits: ['submit'],
        setup(props, { emit }) {
          watchEffect(() => {
            stubs.schema = props.formSchema ?? [];
          });
          stubs.submitRegister = (values) => emit('submit', values);
          return () => createElement('div', { 'data-register-form': '' });
        },
      }),
      AuthenticationForgetPassword: defineComponent({
        props: { formSchema: Array, loading: Boolean },
        emits: ['submit'],
        setup(props, { expose }) {
          watchEffect(() => {
            stubs.schema = props.formSchema ?? [];
          });
          expose({
            getFormApi: () => ({
              getValues: async () => ({}),
              isFieldValid: async () => true,
              setFieldValue: vi.fn(),
              validateField: async () => {},
            }),
          });
          return () => createElement('div', { 'data-recovery-form': '' });
        },
      }),
    };
  },
);

const cleanups: Array<() => void> = [];

function okResponse(config: any, data: unknown) {
  return {
    config,
    data: { code: 0, message: '', data, error: null },
    headers: { 'content-type': 'application/json' },
    status: 200,
    statusText: 'OK',
  };
}

function networkError(config: any) {
  return new AxiosError('Network Error', 'ERR_NETWORK', config);
}

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  stubs.mountCaptcha = true;
  stubs.forceEmptyIssues = false;
  stubs.schema = [];
  vi.stubEnv('VITE_APP_QR_LOGIN_ENABLE', 'true');
  vi.stubEnv('VITE_APP_REGISTER_ENABLE', 'false');
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
  );
  stubs.verify.mockResolvedValue({ verification: 'proof' });
  stubs.authLogin.mockResolvedValue(undefined);
  stubs.authRegister.mockResolvedValue(undefined);
  stubs.confirm.mockResolvedValue('confirm');
  stubs.generateAccess.mockResolvedValue({
    accessibleMenus: [],
    accessibleRoutes: [],
  });
  let stored = {
    generation: 'g1',
    userId: '1' as null | string,
    token: 'token-1' as null | string,
  };
  stubs.session = new SessionCoordinator({
    read: () => stored,
    write: (next) => {
      stored = next;
    },
    expire: async () => {},
    refresh: async () => ({ accessToken: 'refreshed', userId: '1' }),
    lock: (op) => op(),
    subscribe: () => () => {},
  });
  anonymousClient.instance.defaults.adapter = stubs.adapter;
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  stubs.session.dispose();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

async function mountLogin() {
  const { anonymousClient: client } = await import('#/api/request');
  client.instance.defaults.adapter = stubs.adapter;
  const { default: Login } = await import(
    '#/views/_core/authentication/login.vue'
  );
  const loginRef = ref<any>();
  const element = document.createElement('div');
  document.body.append(element);
  const app = createApp(() => h(KeepAlive, () => h(Login, { ref: loginRef })));
  app.mount(element);
  cleanups.push(() => {
    app.unmount();
    element.remove();
  });
  await nextTick();
  return {
    element,
    state: loginRef.value.$.setupState as any,
  };
}

describe('登录页扫码能力故障恢复与验证码边界', () => {
  it('扫码能力检查经真实拦截器断网失败时展示局部重试，恢复后显示扫码入口', async () => {
    let calls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        calls += 1;
        if (calls === 1) throw networkError(config);
        return okResponse(config, true);
      }
      throw new Error(`unexpected ${config.url}`);
    });

    const { element } = await mountLogin();

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('qrLogin.title');
      expect(alert.textContent).toContain('qrLogin.retry');
    });
    expect(element.querySelector('[data-qr-entry]')).toBeNull();
    expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(
      'ui.fallback.http.networkError',
    );

    element.querySelector<HTMLButtonElement>('[role="alert"] button')!.click();
    await vi.waitFor(() =>
      expect(element.querySelector('[data-qr-entry]')).not.toBeNull(),
    );
    expect(element.querySelector('[role="alert"]')).toBeNull();
    expect(calls).toBe(2);
  });

  it('扫码能力明确关闭时隐藏入口且不展示故障提示', async () => {
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        return okResponse(config, false);
      }
      throw new Error(`unexpected ${config.url}`);
    });

    const { element } = await mountLogin();
    await nextTick();
    await vi.waitFor(() => expect(stubs.adapter).toHaveBeenCalledOnce());
    expect(element.querySelector('[data-qr-entry]')).toBeNull();
    expect(element.querySelector('[role="alert"]')).toBeNull();
  });

  it('缺少验证组件或验证抛出非取消错误时报错并中止登录，取消保持静默', async () => {
    stubs.adapter.mockResolvedValue(okResponse({}, false));
    const { state } = await mountLogin();

    // 1) 验证组件缺失时不能跳过验证提交登录
    state.captchaRef = undefined;
    stubs.submitLogin!({ username: 'admin', password: 'Fixture-Passw0rd!' });
    await nextTick();
    expect(stubs.elError).toHaveBeenCalledWith('utils.captcha.failed');
    expect(stubs.authLogin).not.toHaveBeenCalled();

    // 2) 非取消验证错误应提示且中止登录
    stubs.elError.mockClear();
    state.captchaRef = { verify: stubs.verify };
    stubs.verify.mockRejectedValueOnce(
      new DOMException('验证码实例已关闭', 'InvalidStateError'),
    );
    stubs.submitLogin!({ username: 'admin', password: 'Fixture-Passw0rd!' });
    await vi.waitFor(() =>
      expect(stubs.elError).toHaveBeenCalledWith('utils.captcha.failed'),
    );
    expect(stubs.authLogin).not.toHaveBeenCalled();

    // 3) 用户主动取消验证保持静默且中止登录
    stubs.elError.mockClear();
    stubs.verify.mockRejectedValueOnce(new DOMException('cancelled', 'AbortError'));
    stubs.submitLogin!({ username: 'admin', password: 'Fixture-Passw0rd!' });
    await nextTick();
    expect(stubs.elError).not.toHaveBeenCalled();
    expect(stubs.authLogin).not.toHaveBeenCalled();
  });

  it('强制改密弹窗密码策略加载失败展示可重试提示，重试成功后按新策略校验', async () => {
    const {
      AUTH_PASSWORD_CHANGE_REQUIRED,
      BusinessError,
    } = await import('#/api/business-error');
    let policyCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        return okResponse(config, false);
      }
      if (config.url === '/system/auth/password-policy') {
        policyCalls += 1;
        if (policyCalls === 1) throw networkError(config);
        return okResponse(config, { minLength: 12, maxBytes: 72 });
      }
      throw new Error(`unexpected ${config.url}`);
    });
    stubs.authLogin
      .mockRejectedValueOnce(
        new BusinessError(
          {
            code: AUTH_PASSWORD_CHANGE_REQUIRED,
            message: 'Change password',
            data: null,
            error: null,
          },
          {},
        ),
      )
      .mockRejectedValueOnce(
        new BusinessError(
          {
            code: 1_002_003_014,
            message: 'Backend length rejected',
            data: null,
            error: null,
          },
          {},
        ),
      );

    const { state } = await mountLogin();
    stubs.submitLogin!({ username: 'imported', password: 'Initial-Pass1!' });
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(true));

    state.newPassword = 'Short1!';
    state.confirmPassword = 'Short1!';
    await state.handlePasswordChange();
    // 策略加载失败后仍保留后端长度校验，且弹窗内保留可重试提示
    expect(stubs.authLogin).toHaveBeenCalledTimes(2);
    expect(state.passwordPolicyFailed).toBe(true);
    const retryBtn = document.querySelector<HTMLButtonElement>(
      '[data-dialog] [role="alert"] button',
    );
    assert(retryBtn);
    retryBtn.click();

    await vi.waitFor(() =>
      expect(state.passwordPolicy).toEqual({ minLength: 12, maxBytes: 72 }),
    );
    expect(state.passwordPolicyFailed).toBe(false);
    expect(policyCalls).toBe(2);

    await state.handlePasswordChange();
    expect(state.passwordChangeError).toBe(
      'authentication.passwordPolicy.tooShort 12',
    );
    expect(stubs.authLogin).toHaveBeenCalledTimes(2);
  });

  it('强制改密弹窗在策略加载完成前禁止提交，双击确认不会跳过前端长度校验', async () => {
    const {
      AUTH_PASSWORD_CHANGE_REQUIRED,
      BusinessError,
    } = await import('#/api/business-error');
    const pendingPolicy = Promise.withResolvers<any>();
    let policyCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        return okResponse(config, false);
      }
      if (config.url === '/system/auth/password-policy') {
        policyCalls += 1;
        const data = await pendingPolicy.promise;
        return okResponse(config, data);
      }
      throw new Error(`unexpected ${config.url}`);
    });
    stubs.authLogin.mockRejectedValueOnce(
      new BusinessError(
        {
          code: AUTH_PASSWORD_CHANGE_REQUIRED,
          message: 'Change password',
          data: null,
          error: null,
        },
        {},
      ),
    );

    const { state } = await mountLogin();
    stubs.submitLogin!({ username: 'imported', password: 'Initial-Pass1!' });
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(true));

    state.newPassword = 'Short1!';
    state.confirmPassword = 'Short1!';
    const first = state.handlePasswordChange();
    const second = state.handlePasswordChange();
    await nextTick();

    const submitButton = document.querySelector<HTMLButtonElement>(
      '[data-dialog] button[native-type="submit"]',
    );
    assert(submitButton);
    expect(state.passwordPolicyLoading).toBe(true);
    expect(submitButton.disabled).toBe(true);
    expect(stubs.authLogin).toHaveBeenCalledTimes(1);

    pendingPolicy.resolve({ minLength: 12, maxBytes: 72 });
    await Promise.all([first, second]);

    expect(policyCalls).toBe(1);
    expect(state.passwordPolicyLoading).toBe(false);
    expect(submitButton.disabled).toBe(false);
    expect(state.passwordChangeError).toBe(
      'authentication.passwordPolicy.tooShort 12',
    );
    expect(stubs.authLogin).toHaveBeenCalledTimes(1);
  });

  it('强制改密校验失败但缺少校验问题项时抛出协议错误', async () => {
    stubs.forceEmptyIssues = true;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled')
        return okResponse(config, false);
      if (config.url === '/system/auth/password-policy')
        return okResponse(config, { minLength: 8, maxBytes: 72 });
      throw new Error(`unexpected ${config.url}`);
    });

    const { state } = await mountLogin();
    state.passwordChangeVisible = true;
    state.pendingSession = stubs.session.capture();
    state.pendingCredentials = {
      username: 'imported',
      password: 'Initial-Pass1!',
    };
    state.newPassword = 'Changed123!';
    state.confirmPassword = 'Changed123!';
    await expect(state.handlePasswordChange()).rejects.toThrow(
      '密码校验失败但未返回校验错误原因',
    );
  });
});

describe('注册与找回密码策略故障重试及注册验证边界', () => {
  it('注册页密码策略加载失败展示重试入口，恢复后应用长度策略；缺验证实例和非取消异常均阻断提交', async () => {
    vi.stubEnv('VITE_APP_REGISTER_ENABLE', 'true');
    let policyCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/password-policy') {
        policyCalls += 1;
        if (policyCalls === 1) throw networkError(config);
        return okResponse(config, { minLength: 12, maxBytes: 72 });
      }
      throw new Error(`unexpected ${config.url}`);
    });
    const { anonymousClient: client, authenticationClient } = await import(
      '#/api/request'
    );
    client.instance.defaults.adapter = stubs.adapter;
    authenticationClient.instance.defaults.adapter = async (config) =>
      okResponse(config, true);
    const { default: Register } = await import(
      '#/views/_core/authentication/register.vue'
    );

    const element = document.createElement('div');
    const app = createApp(Register);
    const instance = app.mount(element);
    cleanups.push(() => app.unmount());
    await nextTick();

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('qrLogin.retry');
    });

    const passwordRule = () =>
      stubs.schema.find((field) => field.fieldName === 'password').rules;
    expect(passwordRule().safeParse('').success).toBe(false);
    expect(passwordRule().safeParse('short').success).toBe(true);

    element.querySelector<HTMLButtonElement>('[role="alert"] button')!.click();
    await vi.waitFor(() =>
      expect(element.querySelector('[role="alert"]')).toBeNull(),
    );
    expect(policyCalls).toBe(2);
    expect(passwordRule().safeParse('short').success).toBe(false);

    const state = (instance.$ as any).setupState;
    stubs.elError.mockClear();
    state.captchaRef = undefined;
    stubs.submitRegister!({
      username: 'newuser',
      nickname: 'New',
      password: 'LongEnoughPassword1!',
    });
    await nextTick();
    expect(stubs.elError).toHaveBeenCalledWith('utils.captcha.failed');
    expect(stubs.authRegister).not.toHaveBeenCalled();

    stubs.elError.mockClear();
    state.captchaRef = { verify: stubs.verify };
    stubs.verify.mockRejectedValueOnce(
      new DOMException('验证码实例已关闭', 'InvalidStateError'),
    );
    stubs.submitRegister!({
      username: 'newuser',
      nickname: 'New',
      password: 'LongEnoughPassword1!',
    });
    await vi.waitFor(() =>
      expect(stubs.elError).toHaveBeenCalledWith('utils.captcha.failed'),
    );
    expect(stubs.authRegister).not.toHaveBeenCalled();

    stubs.elError.mockClear();
    stubs.verify.mockRejectedValueOnce(new DOMException('cancelled', 'AbortError'));
    stubs.submitRegister!({
      username: 'newuser',
      nickname: 'New',
      password: 'LongEnoughPassword1!',
    });
    await nextTick();
    expect(stubs.elError).not.toHaveBeenCalled();
    expect(stubs.authRegister).not.toHaveBeenCalled();
  });

  it('找回密码页策略加载失败保留可重取提示，重试后生效且仍保留必填校验', async () => {
    let policyCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/password-policy') {
        policyCalls += 1;
        if (policyCalls === 1) throw networkError(config);
        return okResponse(config, { minLength: 10, maxBytes: 72 });
      }
      throw new Error(`unexpected ${config.url}`);
    });
    const { anonymousClient: client } = await import('#/api/request');
    client.instance.defaults.adapter = stubs.adapter;
    const { default: ForgetPassword } = await import(
      '#/views/_core/authentication/forget-password.vue'
    );

    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/auth/login', component: { render: () => null } },
        { path: '/auth/forget-password', component: ForgetPassword },
      ],
    });
    await router.push('/auth/forget-password');
    await router.isReady();
    const element = document.createElement('div');
    const app = createApp(ForgetPassword);
    app.use(router);
    app.mount(element);
    cleanups.push(() => {
      app.unmount();
      router.options.history.destroy();
    });
    await nextTick();

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('qrLogin.retry');
    });

    const passwordRule = () =>
      stubs.schema.find((field) => field.fieldName === 'password').rules;
    expect(passwordRule().safeParse('').success).toBe(false);
    expect(passwordRule().safeParse('short').success).toBe(true);

    element.querySelector<HTMLButtonElement>('[role="alert"] button')!.click();
    await vi.waitFor(() =>
      expect(element.querySelector('[role="alert"]')).toBeNull(),
    );
    expect(policyCalls).toBe(2);
    expect(passwordRule().safeParse('short').success).toBe(false);
    expect(passwordRule().safeParse('LongPass123').success).toBe(true);
  });
});

describe('路由守卫角色校验、子路径扫码回跳与外部会话同步恢复', () => {
  it('路由守卫在角色数组缺失时直接报协议错误，合法空角色数组正常通行', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', redirect: '/home' },
        { path: '/auth/login', name: 'Login', component: { render: () => null } },
        { path: '/home', name: 'Home', component: { render: () => null } },
        { path: '/work', name: 'Work', component: { render: () => null } },
      ],
    });
    const app = createApp({ render: () => null });
    await initStores(app, { namespace: 'guard-roles-check' });
    app.use(router);
    createRouterGuard(router);
    app.mount(document.createElement('div'));
    cleanups.push(() => {
      app.unmount();
      router.options.history.destroy();
    });

    const accessStore = useAccessStore();
    const userStore = useUserStore();
    accessStore.setAccessToken('token-1');

    // 缺少 roles 字段直接抛出 TypeError
    userStore.setUserInfo({
      avatar: '',
      desc: '',
      homePath: '/home',
      realName: 'Broken',
      roles: undefined as unknown as string[],
      token: '',
      userId: '1',
      username: 'broken',
    });
    await expect(router.push('/work')).rejects.toThrow(
      '登录用户信息缺少角色数组',
    );
    expect(stubs.generateAccess).not.toHaveBeenCalled();

    // 合法空角色数组正常放行
    userStore.setUserInfo({
      avatar: '',
      desc: '',
      homePath: '/home',
      realName: 'EmptyRoles',
      roles: [],
      token: '',
      userId: '2',
      username: 'empty',
    });
    await router.push('/work');
    expect(stubs.generateAccess).toHaveBeenCalledWith(
      expect.objectContaining({ roles: [] }),
    );
  });

  it.each([
    ['hash', '/console/#/auth/login'],
    ['history', '/console/auth/login'],
  ] as const)(
    '%s 子路径 /console/ 下未登录访问扫码链接先去登录，登录后回跳原扫码路由并保留票据',
    async (mode, startUrl) => {
      const originalHref = location.href;
      const originalState = history.state;
      const ticket = 'c'.repeat(43);
      history.replaceState(null, '', startUrl);
      const router = createRouter({
        history:
          mode === 'hash'
            ? createWebHashHistory('/console/')
            : createWebHistory('/console/'),
        routes: [
          { path: '/', redirect: '/home' },
          { path: '/auth/login', name: 'Login', component: { render: () => null } },
          {
            path: '/auth/qr-scan',
            name: 'QrLoginScan',
            component: { render: () => null },
          },
          { path: '/home', name: 'Home', component: { render: () => null } },
        ],
      });
      const app = createApp({ render: () => null });
      await initStores(app, { namespace: `subpath-redirect-${mode}` });
      await stubs.session.replace(null);
      app.use(router);
      createRouterGuard(router);
      app.mount(document.createElement('div'));
      cleanups.push(() => {
        app.unmount();
        router.options.history.destroy();
        history.replaceState(originalState, '', originalHref);
      });

      const accessStore = useAccessStore();
      const userStore = useUserStore();
      // Pinia 还留有旧令牌，空会话仍须跳转登录。
      accessStore.setAccessToken('stale-token');

      await router.push(`/auth/qr-scan?ticket=${ticket}`);
      expect(stubs.fetchUserInfo).not.toHaveBeenCalled();
      expect(stubs.generateAccess).not.toHaveBeenCalled();
      expect(router.currentRoute.value.path).toBe('/auth/login');
      expect(router.currentRoute.value.query.redirect).toBe(
        encodeURIComponent(`/auth/qr-scan?ticket=${ticket}`),
      );

      // 已验证会话恢复后，即使 Pinia 仍为空也应放行。
      accessStore.setAccessToken(null);
      await stubs.session.replace({ accessToken: 'token-1', userId: '1' });
      userStore.setUserInfo({
        avatar: '',
        desc: '',
        homePath: '/home',
        realName: '手机用户',
        roles: ['super_admin'],
        token: '',
        userId: '10',
        username: 'mobile',
      });
      await router.push('/home');
      expect(stubs.generateAccess).toHaveBeenCalledTimes(1);
      expect(router.currentRoute.value.name).toBe('QrLoginScan');
      expect(router.currentRoute.value.fullPath).toBe(
        `/auth/qr-scan?ticket=${ticket}`,
      );
      if (mode === 'hash') {
        expect(location.pathname).toBe('/console/');
        expect(location.hash).toBe(`#/auth/qr-scan?ticket=${ticket}`);
      } else {
        expect(location.pathname).toBe('/console/auth/qr-scan');
        expect(location.search).toBe(`?ticket=${ticket}`);
      }
    },
  );

  it('外部会话同步失败在导航边界弹出重试与重新登录入口，弹窗异常直接上抛而不被吞掉', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    const onRetry = vi.fn(async () => {});
    const onRelogin = vi.fn(async () => {});
    const secretError = Object.assign(new Error('secret-token-leak'), {
      config: { headers: { Authorization: 'Bearer secret-token-leak' } },
    });

    // 确认 -> 触发重试
    stubs.confirm.mockResolvedValueOnce('confirm');
    await handleExternalSessionSyncFailure({
      error: secretError,
      isStale: () => false,
      onRelogin,
      onRetry,
    });
    expect(stubs.confirm).toHaveBeenCalledOnce();
    expect(onRetry).toHaveBeenCalledOnce();
    expect(onRelogin).not.toHaveBeenCalled();
    expect(JSON.stringify(consoleError.mock.calls)).not.toContain(
      'secret-token-leak',
    );

    // 取消与关闭 -> 触发重新登录
    stubs.confirm.mockRejectedValueOnce('cancel');
    await handleExternalSessionSyncFailure({
      error: new Error('network failed'),
      isStale: () => false,
      onRelogin,
      onRetry,
    });
    stubs.confirm.mockRejectedValueOnce('close');
    await handleExternalSessionSyncFailure({
      error: new Error('network failed'),
      isStale: () => false,
      onRelogin,
      onRetry,
    });
    expect(onRelogin).toHaveBeenCalledTimes(2);

    // 非 cancel/close 的弹窗异常必须原样抛出，不能静默转为重新登录
    onRelogin.mockClear();
    onRetry.mockClear();
    stubs.confirm.mockRejectedValueOnce(new Error('unexpected DOM failure'));
    await expect(
      handleExternalSessionSyncFailure({
        error: new Error('network failed'),
        isStale: () => false,
        onRelogin,
        onRetry,
      }),
    ).rejects.toThrow('unexpected DOM failure');
    expect(onRelogin).not.toHaveBeenCalled();
    expect(onRetry).not.toHaveBeenCalled();

    // SessionChangedError 与取消不弹窗
    stubs.confirm.mockClear();
    await handleExternalSessionSyncFailure({
      error: new SessionChangedError(),
      isStale: () => false,
      onRelogin,
      onRetry,
    });
    await handleExternalSessionSyncFailure({
      error: new DOMException('cancelled', 'AbortError'),
      isStale: () => false,
      onRelogin,
      onRetry,
    });
    expect(stubs.confirm).not.toHaveBeenCalled();
  });

  it('外部切换账号同步权限失败后点击重新登录会先清会话并落到登录页，不被路由守卫拦回', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    let stored = {
      generation: 'g1',
      userId: '1' as null | string,
      token: 'token-a' as null | string,
    };
    let notifyExternal: (() => void) | undefined;
    const session = new SessionCoordinator({
      read: () => stored,
      write: (next) => {
        stored = next;
      },
      expire: async () => {},
      refresh: async () => ({ accessToken: 'refreshed', userId: '1' }),
      lock: (op) => op(),
      subscribe: (listener) => {
        notifyExternal = listener;
        return () => {
          notifyExternal = undefined;
        };
      },
    });
    stubs.session = session;

    const baseRoutes = [
      { path: '/', redirect: '/home' },
      { path: '/auth/login', name: 'Login', component: { render: () => null } },
      { path: '/home', name: 'Home', component: { render: () => null } },
      { path: '/work', name: 'Work', component: { render: () => null } },
    ];
    const router = createRouter({
      history: createMemoryHistory(),
      routes: baseRoutes,
    });
    const app = createApp({ render: () => null });
    await initStores(app, { namespace: 'external-sync-relogin-e2e' });
    const accessStore = useAccessStore();
    const userStore = useUserStore();
    session.subscribe((snapshot) => accessStore.setAccessToken(snapshot.token));
    session.install();
    app.use(router);
    createRouterGuard(router);
    const releaseAccess = installSessionAccess({
      session,
      router,
      routes: baseRoutes,
      clear: () => {
        userStore.$reset();
        accessStore.setIsAccessChecked(false);
      },
      onExternalChange: createExternalSessionSyncHandler({
        loginPath: '/auth/login',
        router,
        session,
        sync: async () => {
          accessStore.setLoginExpired(false);
          await (session.capture().token === null
            ? router.replace('/auth/login')
            : router.replace(router.currentRoute.value.fullPath));
        },
      }),
    });
    app.mount(document.createElement('div'));
    cleanups.push(() => {
      releaseAccess();
      session.dispose();
      app.unmount();
      router.options.history.destroy();
    });

    accessStore.setAccessToken('token-a');
    accessStore.setIsAccessChecked(true);
    await router.push('/work');
    expect(router.currentRoute.value.path).toBe('/work');

    stubs.fetchUserInfo.mockRejectedValueOnce(new Error('permission offline'));
    stubs.confirm.mockRejectedValueOnce('cancel');

    stored = { generation: 'g2', userId: '2', token: 'token-b' };
    assert(notifyExternal);
    notifyExternal();

    await vi.waitFor(() =>
      expect(router.currentRoute.value.path).toBe('/auth/login'),
    );
    expect(accessStore.accessToken).toBeNull();
    expect(session.capture().token).toBeNull();
    expect(stubs.fetchUserInfo).toHaveBeenCalledTimes(1);
    expect(stubs.confirm).toHaveBeenCalledTimes(1);
  });

  it.each(['接管', '写失败', '提交后接管'])(
    '点击重新登录后发生%s时不跳登录页且保留实际会话',
    async (mode) => {
      vi.spyOn(console, 'error').mockImplementation(() => {});
      const gate = Promise.withResolvers<void>();
      let stored = {
        generation: 'g1',
        userId: '1' as null | string,
        token: 'original' as null | string,
      };
      const peer = { generation: 'g2', userId: '2', token: 'peer' };
      const write = vi.fn((next: typeof stored) => {
        if (mode === '写失败') throw new Error('write failed');
        stored = next;
      });
      const lock = vi.fn(async <T>(op: () => T | Promise<T>) => {
        await gate.promise;
        const result = await op();
        if (mode === '提交后接管') stored = peer;
        return result;
      });
      const session = new SessionCoordinator({
        commitLock: lock,
        expire: vi.fn(),
        lock: (op) => op(),
        read: () => stored,
        refresh: vi.fn(),
        subscribe: () => () => {},
        write,
      });
      cleanups.push(() => session.dispose());
      const router = createRouter({
        history: createMemoryHistory(),
        routes: [],
      });
      const redirect = vi.spyOn(router, 'replace').mockResolvedValue(undefined);
      stubs.confirm.mockRejectedValueOnce('cancel');
      const sync = createExternalSessionSyncHandler({
        loginPath: '/auth/login',
        router,
        session,
        sync: vi.fn().mockRejectedValue(new Error('unavailable')),
      });
      const pending = sync(session.capture());
      await vi.waitFor(() => expect(lock).toHaveBeenCalledOnce());
      if (mode === '接管') stored = peer;
      gate.resolve();
      await pending;
      await nextTick();
      expect(redirect).not.toHaveBeenCalled();
      if (mode === '写失败') {
        expect(stubs.elError).toHaveBeenCalledOnce();
      } else {
        expect(stored).toEqual(peer);
        expect(session.capture()).toEqual(peer);
        expect(stubs.elError).not.toHaveBeenCalled();
      }
    },
    5000,
  );

  it('外部同步失败弹窗打开期间若后续同步已成功，关闭陈旧弹窗不会误触登出或覆盖新会话', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    let stored = {
      generation: 'g1',
      userId: '1' as null | string,
      token: 'token-a' as null | string,
    };
    let notifyExternal: (() => void) | undefined;
    const session = new SessionCoordinator({
      read: () => stored,
      write: (next) => {
        stored = next;
      },
      expire: async () => {},
      refresh: async () => ({ accessToken: 'refreshed', userId: '1' }),
      lock: (op) => op(),
      subscribe: (listener) => {
        notifyExternal = listener;
        return () => {
          notifyExternal = undefined;
        };
      },
    });
    stubs.session = session;

    const baseRoutes = [
      { path: '/', redirect: '/home' },
      { path: '/auth/login', name: 'Login', component: { render: () => null } },
      { path: '/home', name: 'Home', component: { render: () => null } },
      { path: '/work', name: 'Work', component: { render: () => null } },
    ];
    const router = createRouter({
      history: createMemoryHistory(),
      routes: baseRoutes,
    });
    const app = createApp({ render: () => null });
    await initStores(app, { namespace: 'external-sync-stale-dialog' });
    const accessStore = useAccessStore();
    const userStore = useUserStore();
    session.subscribe((snapshot) => accessStore.setAccessToken(snapshot.token));
    session.install();
    app.use(router);
    createRouterGuard(router);
    const releaseAccess = installSessionAccess({
      session,
      router,
      routes: baseRoutes,
      clear: () => {
        userStore.$reset();
        accessStore.setIsAccessChecked(false);
      },
      onExternalChange: createExternalSessionSyncHandler({
        loginPath: '/auth/login',
        router,
        session,
        sync: async () => {
          accessStore.setLoginExpired(false);
          await (session.capture().token === null
            ? router.replace('/auth/login')
            : router.replace(router.currentRoute.value.fullPath));
        },
      }),
    });
    app.mount(document.createElement('div'));
    cleanups.push(() => {
      releaseAccess();
      session.dispose();
      app.unmount();
      router.options.history.destroy();
    });

    accessStore.setAccessToken('token-a');
    accessStore.setIsAccessChecked(true);
    await router.push('/work');

    const staleDialog = Promise.withResolvers<string>();
    stubs.confirm.mockReturnValueOnce(staleDialog.promise);
    stubs.fetchUserInfo
      .mockRejectedValueOnce(new Error('temporary 503'))
      .mockResolvedValueOnce({
        avatar: '',
        desc: '',
        homePath: '/home',
        realName: 'User C',
        roles: ['super_admin'],
        token: '',
        userId: '3',
        username: 'user-c',
      });

    // 第一次外部切换失败，确认框挂起
    stored = { generation: 'g2', userId: '2', token: 'token-b' };
    assert(notifyExternal);
    notifyExternal();
    await vi.waitFor(() => expect(stubs.confirm).toHaveBeenCalledTimes(1));

    // 确认框尚未关闭期间，另一标签页再次切换账号且新同步成功
    stored = { generation: 'g3', userId: '3', token: 'token-c' };
    notifyExternal();
    await vi.waitFor(() => expect(accessStore.isAccessChecked).toBe(true));
    expect(router.currentRoute.value.path).toBe('/work');
    expect(session.capture()).toEqual({
      generation: 'g3',
      userId: '3',
      token: 'token-c',
    });

    // 此时点击陈旧弹窗的“重新登录”，不得干扰已成功的新会话
    staleDialog.reject('cancel');
    await Promise.resolve();
    await nextTick();
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(router.currentRoute.value.path).toBe('/work');
    expect(accessStore.accessToken).toBe('token-c');
    expect(session.capture()).toEqual({
      generation: 'g3',
      userId: '3',
      token: 'token-c',
    });
  });

  it('动态页面标题要求存在路由 meta 对象，缺少时立即报结构错误', () => {
    expect(
      resolveDynamicPageTitle(
        { meta: { title: 'page.auth.login' } },
        (key) => `T(${key})`,
        'Admin',
      ),
    ).toBe('T(page.auth.login) - Admin');
    expect(resolveDynamicPageTitle({ meta: {} }, (key) => key, 'Admin')).toBe(
      'Admin',
    );
    expect(() =>
      resolveDynamicPageTitle({ meta: undefined }, (key) => key, 'Admin'),
    ).toThrow('路由元信息缺失');
    expect(() =>
      resolveDynamicPageTitle({ meta: null }, (key) => key, 'Admin'),
    ).toThrow('路由元信息缺失');
    expect(() =>
      resolveDynamicPageTitle({ meta: { title: 123 } }, (key) => key, 'Admin'),
    ).toThrow('路由标题元信息必须是字符串');
  });
});
