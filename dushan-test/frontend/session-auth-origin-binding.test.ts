/* eslint-disable vue/one-component-per-file -- 覆盖登录、注册、短信登录、强制改密与社交授权往返的跨页会话代次绑定。 */
import type { SessionCoordinator } from '#/services/session/coordinator';

import { locks as webLocks } from 'node:worker_threads';

import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { initStores } from '@vben/stores';

import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  AUTH_PASSWORD_CHANGE_REQUIRED,
  BusinessError,
} from '#/api/business-error';
import {
  anonymousClient,
  authenticationClient,
  requestClient,
} from '#/api/request';
import { setupSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store/auth';
import CodeLogin from '#/views/_core/authentication/code-login.vue';
import Login from '#/views/_core/authentication/login.vue';
import Register from '#/views/_core/authentication/register.vue';
import SocialLogin from '#/views/_core/authentication/social-login.vue';
import {
  beginSocialOAuth,
  consumeSocialContext,
} from '#/views/_core/authentication/social-oauth';

const stubs = vi.hoisted(() => ({
  activeSession: undefined as unknown as SessionCoordinator,
  adapter: vi.fn(),
  authAdapter: vi.fn(),
  elError: vi.fn(),
  elSuccess: vi.fn(),
  requestAdapter: vi.fn(),
  submitCode: undefined as ((values: Record<string, string>) => void) | undefined,
  submitLogin: undefined as ((values: Record<string, unknown>) => void) | undefined,
  submitRegister:
    undefined as ((values: Record<string, unknown>) => void) | undefined,
  submitSocialBind:
    undefined as ((values: Record<string, unknown>) => void) | undefined,
  smsSchema: [] as any[],
  smsValues: { code: '8888', mobile: '13800001001' } as Record<string, string>,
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
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/session/runtime', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('#/services/session/runtime')>();
  return {
    ...actual,
    getSession: () => stubs.activeSession,
  };
});
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock('#/services/qr-login', () => ({ isMobileWeb: () => true }));
vi.mock('#/api/core/qr-login', () => ({
  consumeQrLogin: vi.fn(),
  isQrLoginEnabled: async () => false,
}));
vi.mock('#/views/_core/authentication/social-login-options.vue', () => ({
  default: { render: () => null },
}));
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
      success: stubs.elSuccess,
      warning: vi.fn(),
    },
    ElNotification: vi.fn(),
  };
});
vi.mock('#/components', async () => {
  const { defineComponent } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      props: { purpose: String },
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
    const { defineComponent, h: createElement } = await import('vue');
    return {
      default: defineComponent({
        props: { title: String },
        emits: ['submit'],
        setup(props, { emit, expose }) {
          expose({ getFormApi: () => ({ setValues: vi.fn() }) });
          return () => {
            if (props.title === 'socialLogin.bindTitle') {
              stubs.submitSocialBind = (values) => emit('submit', values);
              return createElement('div', { 'data-binding-form': '' });
            }
            stubs.submitLogin = (values) => emit('submit', values);
            return createElement('div', { 'data-login-form': '' });
          };
        },
      }),
    };
  },
);
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/ui/authentication/register.vue',
  async () => {
    const { defineComponent, h: createElement } = await import('vue');
    return {
      default: defineComponent({
        emits: ['submit'],
        setup(_props, { emit }) {
          stubs.submitRegister = (values) => emit('submit', values);
          return () => createElement('div', { 'data-register-form': '' });
        },
      }),
    };
  },
);
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/ui/authentication/code-login.vue',
  async () => {
    const { defineComponent, h: createElement, watchEffect } =
      await import('vue');
    return {
      default: defineComponent({
        props: ['formSchema', 'loading'],
        emits: ['submit'],
        setup(props, { emit, expose }) {
          watchEffect(() => {
            stubs.smsSchema = props.formSchema;
          });
          stubs.submitCode = (values) => emit('submit', values);
          expose({
            getFormApi: () => ({
              getValues: async () => ({ ...stubs.smsValues }),
              isFieldValid: async () => true,
              setFieldValue: (name: string, value: string) => {
                stubs.smsValues[name] = value;
              },
              validateField: async () => {},
            }),
          });
          return () => createElement('div', { 'data-code-login-form': '' });
        },
      }),
    };
  },
);

function okResponse(config: any, data: unknown) {
  return {
    config,
    data: { code: 0, data, error: null, message: '' },
    headers: { 'content-type': 'application/json' },
    status: 200,
    statusText: 'OK',
  };
}

function errorResponse(config: any, code: number, message = '业务错误') {
  return {
    config,
    data: { code, data: null, error: null, message },
    headers: { 'content-type': 'application/json' },
    status: 200,
    statusText: 'OK',
  };
}

const cleanups: Array<() => void> = [];
let seq = 0;

function nextToken(prefix: string) {
  seq += 1;
  return `${prefix}-${seq}`;
}

async function bootTab(namespace: string, initialPath = '/auth/login') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { render: () => null } },
      { path: '/home', component: { render: () => null } },
      { path: '/workbench', component: { render: () => null } },
      { path: '/auth/login', name: 'Login', component: { render: () => null } },
      {
        path: '/auth/register',
        name: 'Register',
        component: { render: () => null },
      },
      {
        path: '/auth/social-login',
        name: 'SocialLogin',
        component: { render: () => null },
      },
    ],
  });
  await router.push(initialPath);
  await router.isReady();

  const rootApp = createApp({ render: () => null });
  rootApp.use(router);
  await initStores(rootApp, { namespace });
  const session = setupSession({
    expire: async () => {},
    namespace,
    refresh: async () => ({ accessToken: nextToken('refreshed'), userId: '7' }),
  });
  await session.ready;
  stubs.activeSession = session;
  const auth = rootApp.runWithContext(() => useAuthStore());
  const tab = {
    auth,
    router,
    session,
    async run<T>(fn: () => Promise<T> | T): Promise<T> {
      const previous = stubs.activeSession;
      stubs.activeSession = session;
      try {
        return await fn();
      } finally {
        stubs.activeSession = previous;
      }
    },
    async mountComponent(component: object) {
      stubs.activeSession = session;
      const host = document.createElement('div');
      document.body.append(host);
      const app = createApp(component);
      app.use(router);
      app.use(rootApp.config.globalProperties.$pinia);
      const instance = app.mount(host);
      cleanups.push(() => {
        app.unmount();
        host.remove();
      });
      await nextTick();
      return {
        element: host,
        state: (instance.$ as unknown as { setupState: Record<string, any> })
          .setupState,
      };
    },
  };
  cleanups.push(() => {
    session.dispose();
    router.options.history.destroy();
  });
  return tab;
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  vi.stubGlobal('navigator', { locks: webLocks });
  vi.stubEnv('BASE_URL', '/');
  vi.stubEnv('VITE_APP_REGISTER_ENABLE', 'true');
  vi.stubEnv('VITE_APP_SOCIAL_LOGIN_ENABLE', 'true');
  stubs.verify.mockResolvedValue({ verification: 'proof' });
  stubs.smsValues = { code: '8888', mobile: '13800001001' };

  stubs.adapter.mockReset();
  stubs.authAdapter.mockReset();
  stubs.requestAdapter.mockReset();
  anonymousClient.instance.defaults.adapter = stubs.adapter;
  authenticationClient.instance.defaults.adapter = stubs.authAdapter;
  requestClient.instance.defaults.adapter = stubs.requestAdapter;
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0).reverse()) cleanup();
  anonymousClient.instance.defaults.adapter = undefined;
  authenticationClient.instance.defaults.adapter = undefined;
  requestClient.instance.defaults.adapter = undefined;
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe('认证入口与社交授权往返的会话代次绑定', () => {
  it.each(['unchanged', 'relogin', 'different', 'logged-out', 'pre-proof'] as const)(
    '未绑定社交登录经本站登录后重新授权与冷启动回调，%s 场景仅在原会话代次提交绑定',
    async (mode) => {
      const namespace = nextToken(`social-bind-${mode}`);
      const redirects: string[] = [];
      const assignSpy = vi
        .spyOn(window.location, 'assign')
        .mockImplementation((url) => {
          redirects.push(new URL(String(url)).searchParams.get('state')!);
        });

      const flow = await bootTab(namespace);
      const peer = await bootTab(namespace);
      stubs.activeSession = flow.session;

      const sentUrls: string[] = [];
      const boundRequests: Array<{ generation: string; url: string }> = [];
      let loginUserId = '7';
      stubs.adapter.mockImplementation(async (config) => {
        sentUrls.push(String(config.url));
        if (config.url === '/system/auth/social-auth-redirect') {
          return okResponse(
            config,
            `https://vendor.example/oauth?state=${nextToken('oauth-state')}`,
          );
        }
        if (config.url === '/system/auth/social-login') {
          return errorResponse(config, 1_002_000_005, 'not bound');
        }
        if (config.url === '/system/auth/login') {
          return okResponse(config, {
            accessToken: nextToken('login-token'),
            userId: loginUserId,
          });
        }
        throw new Error(`unexpected anonymous ${config.url}`);
      });
      stubs.authAdapter.mockImplementation(async (config) => {
        if (config.url === '/system/auth/logout') {
          return okResponse(config, true);
        }
        throw new Error(`unexpected auth ${config.url}`);
      });
      stubs.requestAdapter.mockImplementation(async (config) => {
        if (config.url === '/system/auth/get-permission-info') {
          const id = stubs.activeSession.capture().userId;
          return okResponse(config, {
            menus: [],
            permissions: ['read'],
            roles: ['admin'],
            user: { avatar: '', id, nickname: `用户${id}`, username: `u${id}` },
          });
        }
        if (config.url === '/system/social/user/bind') {
          boundRequests.push({
            generation: config.__session.generation,
            url: config.url,
          });
          return okResponse(config, true);
        }
        throw new Error(`unexpected protected ${config.url}`);
      });

      // 1. 发起初次社交授权并确认上下文只记录代次不含凭据
      await flow.run(() =>
        beginSocialOAuth({
          codeParameter: 'code',
          returnPath: '/workbench',
          type: 20,
        }),
      );
      expect(redirects).toHaveLength(1);
      const initialRawContext = sessionStorage.getItem(
        `dushan:social-oauth:${redirects[0]}`,
      );
      assert(initialRawContext);
      expect(initialRawContext).toContain(flow.session.capture().generation);
      expect(initialRawContext).not.toContain('accessToken');
      expect(initialRawContext).not.toContain('refreshToken');

      // 2. 回调触发未绑定（1_002_000_005），进入本站登录绑定表单
      await flow.router.replace(
        `/auth/social-login?state=${redirects[0]}&code=first-code`,
      );
      const unboundMount = await flow.mountComponent(SocialLogin);
      await vi.waitFor(() =>
        expect(
          unboundMount.element.querySelector('[data-binding-form]'),
        ).not.toBeNull(),
      );

      // 3. 提交绑定表单，在验证码挂起期间测试跨页接管（pre-proof）
      const gate = Promise.withResolvers<null>();
      stubs.verify.mockReturnValueOnce(gate.promise);
      assert(stubs.submitSocialBind);
      stubs.submitSocialBind({ username: 'admin', password: 'Password123!' });
      await vi.waitFor(() => expect(stubs.verify).toHaveBeenCalledTimes(1));

      if (mode === 'pre-proof') {
        loginUserId = '8';
        await peer.run(() =>
          peer.auth.authLogin({ username: 'peer', password: 'Password123!' }),
        );
        const savedPeer = peer.session.capture();
        const loginsBefore = sentUrls.filter(
          (url) => url === '/system/auth/login',
        ).length;
        stubs.activeSession = flow.session;
        gate.resolve(null);
        await vi.waitFor(() =>
          expect(
            unboundMount.element.querySelector('[role="alert"]')?.textContent,
          ).toContain('socialLogin.sessionChanged'),
        );
        expect(
          sentUrls.filter((url) => url === '/system/auth/login'),
        ).toHaveLength(loginsBefore);
        expect(redirects).toHaveLength(1);
        expect(peer.session.capture().generation).toBe(savedPeer.generation);
        assignSpy.mockRestore();
        return;
      }

      gate.resolve(null);
      await vi.waitFor(() => expect(redirects).toHaveLength(2));
      const original = flow.session.capture();
      expect(original.token).not.toBeNull();
      expect(redirects[1]).not.toBe(redirects[0]);
      const secondRawContext = sessionStorage.getItem(
        `dushan:social-oauth:${redirects[1]}`,
      );
      assert(secondRawContext);
      expect(secondRawContext).toContain(original.generation);
      expect(secondRawContext).not.toContain(original.token!);

      // 4. 在外部授权停留期间，另一页执行同人重登 / 换人 / 退出
      if (mode !== 'unchanged') {
        await peer.run(() => peer.auth.logout(false, peer.session.capture()));
        if (mode !== 'logged-out') {
          loginUserId = mode === 'different' ? '8' : '7';
          await peer.run(() =>
            peer.auth.authLogin({ username: 'peer', password: 'Password123!' }),
          );
        }
      }

      // 5. 模拟原页面销毁后冷启动回到绑定回调
      const cold = await bootTab(
        namespace,
        `/auth/social-login?state=${redirects[1]}&code=second-code`,
      );
      const callbackMount = await cold.mountComponent(SocialLogin);
      if (mode === 'unchanged') {
        await vi.waitFor(() => expect(boundRequests).toHaveLength(1));
        expect(boundRequests[0]!.generation).toBe(original.generation);
      } else {
        await vi.waitFor(() =>
          expect(
            callbackMount.element.querySelector('[role="alert"]')?.textContent,
          ).toContain('socialLogin.sessionChanged'),
        );
        expect(boundRequests).toHaveLength(0);
      }
      expect(sessionStorage.length).toBe(0);
      assignSpy.mockRestore();
    },
  );

  it('普通社交授权离站期间另一页登录，旧回调零发起社交登录并保留新会话', async () => {
    const namespace = nextToken('social-plain-return');
    let state = '';
    const assignSpy = vi
      .spyOn(window.location, 'assign')
      .mockImplementation((url) => {
        state = new URL(String(url)).searchParams.get('state')!;
      });

    const flow = await bootTab(namespace);
    const peer = await bootTab(namespace);
    const socialCalls: string[] = [];

    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/social-auth-redirect') {
        return okResponse(
          config,
          `https://vendor.example/oauth?state=${nextToken('plain-state')}`,
        );
      }
      if (config.url === '/system/auth/social-login') {
        socialCalls.push(config.url);
        return okResponse(config, {
          accessToken: nextToken('stale-social'),
          userId: '7',
        });
      }
      if (config.url === '/system/auth/login') {
        return okResponse(config, {
          accessToken: nextToken('peer-login'),
          userId: '8',
        });
      }
      throw new Error(`unexpected ${config.url}`);
    });
    stubs.requestAdapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/get-permission-info') {
        const id = stubs.activeSession.capture().userId;
        return okResponse(config, {
          menus: [],
          permissions: ['read'],
          roles: ['admin'],
          user: { avatar: '', id, nickname: `用户${id}`, username: `u${id}` },
        });
      }
      throw new Error(`unexpected ${config.url}`);
    });

    await flow.run(() =>
      beginSocialOAuth({
        codeParameter: 'code',
        returnPath: '/workbench',
        type: 20,
      }),
    );
    await peer.run(() =>
      peer.auth.authLogin({ username: 'peer', password: 'Password123!' }),
    );
    const peerSnapshot = peer.session.capture();

    await flow.router.replace(`/auth/social-login?state=${state}&code=c1`);
    const { element } = await flow.mountComponent(SocialLogin);
    await vi.waitFor(() =>
      expect(element.querySelector('[role="alert"]')?.textContent).toContain(
        'socialLogin.sessionChanged',
      ),
    );
    expect(socialCalls).toEqual([]);
    expect(peer.session.capture().generation).toBe(peerSnapshot.generation);
    assignSpy.mockRestore();
  });

  it('社交授权上下文缺少发起代次时拒绝消费', () => {
    sessionStorage.setItem(
      'dushan:social-oauth:legacy-state',
      JSON.stringify({
        codeParameter: 'code',
        returnPath: '/workbench',
        type: 20,
      }),
    );
    expect(() => consumeSocialContext('legacy-state')).toThrow();
  });

  it.each(['login', 'register'] as const)(
    '%s 在验证码等待期间另一页登录时零发包且不覆盖或清空新会话',
    async (mode) => {
      const namespace = nextToken(`wait-${mode}`);
      const left = await bootTab(namespace);
      const right = await bootTab(namespace);
      const issuedByLeft: string[] = [];

      stubs.adapter.mockImplementation(async (config) => {
        if (config.url === '/system/auth/password-policy') {
          return okResponse(config, { maxBytes: 72, minLength: 8 });
        }
        if (
          config.url === '/system/auth/login' ||
          config.url === '/system/auth/register'
        ) {
          if (stubs.activeSession === left.session) {
            issuedByLeft.push(config.url);
            throw new TypeError('unexpected stale call');
          }
          return okResponse(config, {
            accessToken: nextToken('peer-token'),
            userId: '8',
          });
        }
        throw new Error(`unexpected ${config.url}`);
      });
      stubs.authAdapter.mockImplementation(async (config) => {
        if (config.url === '/system/auth/registration-enabled') {
          return okResponse(config, true);
        }
        throw new Error(`unexpected auth ${config.url}`);
      });
      stubs.requestAdapter.mockImplementation(async (config) => {
        if (config.url === '/system/auth/get-permission-info') {
          const id = stubs.activeSession.capture().userId;
          return okResponse(config, {
            menus: [],
            permissions: ['read'],
            roles: ['admin'],
            user: { avatar: '', id, nickname: `用户${id}`, username: `u${id}` },
          });
        }
        throw new Error(`unexpected protected ${config.url}`);
      });

      await left.mountComponent(mode === 'login' ? Login : Register);
      const gate = Promise.withResolvers<null>();
      stubs.verify.mockReturnValueOnce(gate.promise);

      stubs.activeSession = left.session;
      if (mode === 'login') {
        assert(stubs.submitLogin);
        stubs.submitLogin({ username: 'stale', password: 'Password123!' });
      } else {
        assert(stubs.submitRegister);
        stubs.submitRegister({
          nickname: 'Stale',
          password: 'Password123!',
          username: 'staleuser',
        });
      }
      await vi.waitFor(() => expect(stubs.verify).toHaveBeenCalledTimes(1));

      await right.run(() =>
        right.auth.authLogin({ username: 'peer', password: 'Password123!' }),
      );
      const owner = right.session.capture();

      stubs.activeSession = left.session;
      gate.resolve(null);
      await nextTick();
      await vi.waitFor(() =>
        expect(right.session.capture().generation).toBe(owner.generation),
      );
      expect(issuedByLeft).toEqual([]);
      expect(right.session.capture().token).toBe(owner.token);
    },
  );

  it('强制改密接续本次登录清空代完成重提与策略重试，跨页接管时拒绝覆盖新会话', async () => {
    const namespace = nextToken('force-pwd');
    const left = await bootTab(namespace);
    const right = await bootTab(namespace);

    let loginCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/password-policy') {
        return okResponse(config, { maxBytes: 72, minLength: 8 });
      }
      if (config.url === '/system/auth/login') {
        const body = JSON.parse(String(config.data)) as {
          newPassword?: string;
          username: string;
        };
        if (body.username === 'peer') {
          return okResponse(config, {
            accessToken: nextToken('peer-token'),
            userId: '8',
          });
        }
        loginCalls += 1;
        if (loginCalls === 1) {
          return errorResponse(
            config,
            AUTH_PASSWORD_CHANGE_REQUIRED,
            'Change password first',
          );
        }
        if (loginCalls === 2) {
          return errorResponse(config, 1_002_003_014, 'Weak password');
        }
        return okResponse(config, {
          accessToken: nextToken('changed-pwd-token'),
          userId: '7',
        });
      }
      throw new Error(`unexpected ${config.url}`);
    });
    stubs.requestAdapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/get-permission-info') {
        const id = stubs.activeSession.capture().userId;
        return okResponse(config, {
          menus: [],
          permissions: ['read'],
          roles: ['admin'],
          user: { avatar: '', id, nickname: `用户${id}`, username: `u${id}` },
        });
      }
      throw new Error(`unexpected ${config.url}`);
    });

    const { state } = await left.mountComponent(Login);
    stubs.activeSession = left.session;
    assert(stubs.submitLogin);
    stubs.submitLogin({ username: 'imported', password: 'Initial123!' });
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(true));

    // 后端策略拒绝后重试，仍接续本次清空代并成功登录
    state.newPassword = 'Changed123!';
    state.confirmPassword = 'Changed123!';
    await state.handlePasswordChange();
    expect(loginCalls).toBe(2);
    expect(state.passwordChangeVisible).toBe(true);

    state.newPassword = 'Stronger456!';
    state.confirmPassword = 'Stronger456!';
    await state.handlePasswordChange();
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(false));
    expect(loginCalls).toBe(3);
    expect(left.session.capture().userId).toBe('7');

    // 再开一轮强制改密，弹窗打开后另一页接管，提交改密必须零发包并保住对页会话
    loginCalls = 0;
    stubs.activeSession = left.session;
    stubs.submitLogin({ username: 'imported', password: 'Initial123!' });
    await vi.waitFor(() => expect(state.passwordChangeVisible).toBe(true));
    await right.run(() =>
      right.auth.authLogin({ username: 'peer', password: 'Password123!' }),
    );
    const peerOwner = right.session.capture();

    stubs.activeSession = left.session;
    state.newPassword = 'StaleChange789!';
    state.confirmPassword = 'StaleChange789!';
    await state.handlePasswordChange();
    expect(loginCalls).toBe(1);
    expect(state.passwordChangeVisible).toBe(false);
    expect(right.session.capture()).toEqual(peerOwner);
  });

  it('短信登录在发送验证码等待期间另一页接管时不发送短信', async () => {
    const namespace = nextToken('sms-origin');
    const left = await bootTab(namespace);
    const right = await bootTab(namespace);
    let smsSent = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/send-sms-code') {
        smsSent += 1;
        return okResponse(config, 4);
      }
      if (config.url === '/system/auth/login') {
        return okResponse(config, {
          accessToken: nextToken('peer-token'),
          userId: '8',
        });
      }
      throw new Error(`unexpected ${config.url}`);
    });
    stubs.requestAdapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/get-permission-info') {
        const id = stubs.activeSession.capture().userId;
        return okResponse(config, {
          menus: [],
          permissions: ['read'],
          roles: ['admin'],
          user: { avatar: '', id, nickname: `用户${id}`, username: `u${id}` },
        });
      }
      throw new Error(`unexpected ${config.url}`);
    });

    await left.mountComponent(CodeLogin);
    const gate = Promise.withResolvers<{ verification: string }>();
    stubs.verify.mockReturnValueOnce(gate.promise);
    const sendCode = stubs.smsSchema.find(
      (field) => field.fieldName === 'code',
    ).componentProps.handleSendCode;

    stubs.activeSession = left.session;
    const sending = sendCode();
    await vi.waitFor(() => expect(stubs.verify).toHaveBeenCalledTimes(1));

    await right.run(() =>
      right.auth.authLogin({ username: 'peer', password: 'Password123!' }),
    );
    const peerOwner = right.session.capture();

    stubs.activeSession = left.session;
    gate.resolve({ verification: 'proof' });
    await expect(sending).rejects.toThrow();
    expect(smsSent).toBe(0);
    expect(right.session.capture()).toEqual(peerOwner);
  });
});
