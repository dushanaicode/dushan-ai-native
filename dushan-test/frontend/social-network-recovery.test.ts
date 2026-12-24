/* eslint-disable vue/one-component-per-file -- 分别验证社交渠道与社交回调经过真实请求拦截器时的故障恢复。 */
import { createApp, h, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { AxiosError } from '@vben/request';
import { initStores, useAccessStore, useUserStore } from '@vben/stores';

import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest';

import { anonymousClient, requestClient } from '#/api/request';
import {
  SessionCoordinator,
  type SessionSnapshot,
} from '#/services/session/coordinator';
import SocialLoginOptions from '#/views/_core/authentication/social-login-options.vue';
import SocialLogin from '#/views/_core/authentication/social-login.vue';

const stubs = vi.hoisted(() => ({
  elError: vi.fn(),
  elWarning: vi.fn(),
  verify: vi.fn(),
  session: undefined as unknown as SessionCoordinator,
  submit: undefined as ((values: Record<string, unknown>) => void) | undefined,
  adapter: vi.fn(),
}));

vi.mock('@vben/hooks', () => ({
  useAppConfig: () => ({ apiURL: 'http://testserver/admin-api' }),
}));
vi.mock('@vben/preferences', () => ({
  preferences: {
    app: {
      defaultHomePath: '/home',
      enableRefreshToken: false,
      locale: 'zh-CN',
    },
  },
}));
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('element-plus', () => ({
  ElMessage: { error: stubs.elError, warning: stubs.elWarning },
  ElNotification: vi.fn(),
}));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => stubs.session,
}));
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock('#/components', async () => {
  const { defineComponent, h: createElement } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      props: { purpose: String },
      setup(_props, { expose }) {
        expose({ verify: stubs.verify });
        return () => createElement('div');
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
        emits: ['submit'],
        setup(_props, { emit }) {
          stubs.submit = (values) => emit('submit', values);
          return () => createElement('div', { 'data-binding-form': '' });
        },
      }),
    };
  },
);

const cleanups: Array<() => void> = [];
const provider = {
  type: 20,
  source: 'DINGTALK',
  name: '钉钉',
  mode: 'browser' as const,
  codeParameter: 'code',
};

function networkError(config: any) {
  return new AxiosError('Network Error', 'ERR_NETWORK', config);
}

function timeoutError(config: any) {
  return new AxiosError('timeout of 5000ms exceeded', 'ECONNABORTED', config);
}

function okResponse(config: any, data: unknown) {
  return {
    config,
    data: { code: 0, message: '', data, error: null },
    headers: { 'content-type': 'application/json' },
    status: 200,
    statusText: 'OK',
  };
}

const userId = '501';
let storedSession: SessionSnapshot;

beforeEach(() => {
  vi.clearAllMocks();
  stubs.adapter.mockReset();
  sessionStorage.clear();
  localStorage.clear();
  vi.stubEnv('VITE_APP_SOCIAL_LOGIN_ENABLE', 'true');
  vi.stubEnv('BASE_URL', '/');
  storedSession = { generation: 'g1', userId, token: 'token-1' };
  stubs.session = new SessionCoordinator({
    read: () => storedSession,
    write: (next) => {
      storedSession = next;
    },
    expire: async () => {},
    refresh: async () => ({ accessToken: 'refreshed', userId }),
    lock: (operation) => operation(),
    subscribe: () => () => {},
  });
  stubs.verify.mockResolvedValue({ verification: 'proof' });
  anonymousClient.instance.defaults.adapter = stubs.adapter;
  requestClient.instance.defaults.adapter = stubs.adapter;
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  stubs.session.dispose();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

async function mountWithRouter(
  component: object,
  initialPath: string,
  props: Record<string, unknown> = {},
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/auth/login', name: 'Login', component: { render: () => null } },
      {
        path: '/auth/social-login',
        name: 'SocialLogin',
        component: { render: () => null },
      },
      { path: '/workbench', component: { render: () => null } },
    ],
  });
  await router.push(initialPath);
  await router.isReady();
  const element = document.createElement('div');
  const app = createApp(() => h(component, props));
  app.use(router);
  await initStores(app, { namespace: 'social-network-recovery' });
  useAccessStore().setAccessToken(storedSession.token);
  useUserStore().setUserInfo({
    avatar: '',
    desc: '',
    homePath: '/home',
    realName: '管理员',
    roles: ['super_admin'],
    token: '',
    userId,
    username: 'admin',
  });
  app.mount(element);
  cleanups.push(() => {
    app.unmount();
    router.options.history.destroy();
  });
  await nextTick();
  return { element, router };
}

describe('社交登录渠道经真实拦截器故障恢复', () => {
  it.each([
    ['断网', networkError, 'ui.fallback.http.networkError'],
    ['超时', timeoutError, 'ui.fallback.http.requestTimeout'],
  ] as const)(
    '渠道列表%s已弹全局提示后仍保留重试入口，恢复后显示渠道按钮',
    async (_label, makeError, toastKey) => {
      stubs.adapter
        .mockImplementationOnce(async (config) => {
          throw makeError(config);
        })
        .mockImplementationOnce(async (config) => okResponse(config, [provider]));

      const { element } = await mountWithRouter(
        SocialLoginOptions,
        '/auth/login?redirect=/workbench',
        { disabled: false },
      );

      await vi.waitFor(() => {
        const alert = element.querySelector('[role="alert"]');
        assert(alert);
        expect(alert.textContent).toContain('socialLogin.loadFailed');
        expect(alert.textContent).toContain('socialLogin.retry');
      });
      expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(toastKey);

      const retryButton = element.querySelector<HTMLButtonElement>(
        '[role="alert"] button',
      );
      assert(retryButton);
      retryButton.click();

      await vi.waitFor(() =>
        expect(
          element.querySelector('button[aria-label="钉钉"]'),
        ).not.toBeNull(),
      );
      expect(element.querySelector('[role="alert"]')).toBeNull();
      expect(stubs.adapter).toHaveBeenCalledTimes(2);
    },
  );

  it('发起授权时断网已弹全局提示仍显示局部错误并释放点击态', async () => {
    stubs.adapter
      .mockImplementationOnce(async (config) => okResponse(config, [provider]))
      .mockImplementationOnce(async (config) => {
        throw timeoutError(config);
      });

    const { element } = await mountWithRouter(
      SocialLoginOptions,
      '/auth/login?redirect=/workbench',
      { disabled: false },
    );

    await vi.waitFor(() =>
      expect(element.querySelector('button[aria-label="钉钉"]')).not.toBeNull(),
    );
    const button = element.querySelector<HTMLButtonElement>(
      'button[aria-label="钉钉"]',
    )!;
    button.click();

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('socialLogin.loadFailed');
    });
    expect(button.disabled).toBe(false);
    expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(
      'ui.fallback.http.requestTimeout',
    );
  });

  it.each([
    '/auth/login?redirect=/a&redirect=/b',
    '/auth/login?redirect=//evil.example',
    '/auth/login?redirect=',
    '/auth/login?redirect',
  ])('拒绝非法或重复回跳参数，不发起社交授权：%s', async (path) => {
    stubs.adapter.mockImplementationOnce(async (config) =>
      okResponse(config, [provider]),
    );

    const { element } = await mountWithRouter(SocialLoginOptions, path, {
      disabled: false,
    });

    await vi.waitFor(() =>
      expect(element.querySelector('button[aria-label="钉钉"]')).not.toBeNull(),
    );
    element
      .querySelector<HTMLButtonElement>('button[aria-label="钉钉"]')!
      .click();

    await vi.waitFor(() =>
      expect(element.querySelector('[role="alert"]')).not.toBeNull(),
    );
    expect(stubs.adapter).toHaveBeenCalledTimes(1);
  });
});

describe('社交回调经真实拦截器断网与超时可退出', () => {
  it.each([
    ['断网', networkError, 'ui.fallback.http.networkError'],
    ['超时', timeoutError, 'ui.fallback.http.requestTimeout'],
  ] as const)(
    '社交登录回调%s已弹全局提示后结束处理中状态并可返回登录页',
    async (_label, makeError, toastKey) => {
      sessionStorage.setItem(
        'dushan:social-oauth:once-state',
        JSON.stringify({
          type: 20,
          codeParameter: 'code',
          returnPath: '/workbench',
          sessionGeneration: 'g1',
        }),
      );
      stubs.adapter.mockImplementationOnce(async (config) => {
        throw makeError(config);
      });

      const { element, router } = await mountWithRouter(
        SocialLogin,
        '/auth/social-login?state=once-state&code=once-code',
      );

      await vi.waitFor(() => {
        const alert = element.querySelector('[role="alert"]');
        assert(alert);
        expect(alert.textContent).toContain('socialLogin.failed');
      });
      expect(element.textContent).not.toContain('socialLogin.processing');
      expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(toastKey);

      const backButton = [...element.querySelectorAll('button')].find(
        (button) => button.textContent?.trim() === 'authentication.goToLogin',
      );
      assert(backButton);
      backButton.click();
      await vi.waitFor(() =>
        expect(router.currentRoute.value.path).toBe('/auth/login'),
      );
    },
  );

  it('社交绑定回调超时已弹全局提示后结束处理中并允许返回登录页', async () => {
    sessionStorage.setItem(
      'dushan:social-oauth:bind-state',
      JSON.stringify({
        type: 20,
        codeParameter: 'code',
        returnPath: '/workbench',
        bindingAccountId: userId,
        sessionGeneration: 'g1',
      }),
    );
    stubs.adapter
      .mockImplementationOnce(async (config) =>
        okResponse(config, {
          menus: [],
          permissions: ['read'],
          roles: ['super_admin'],
          user: {
            avatar: '',
            id: userId,
            nickname: '管理员',
            username: 'admin',
          },
        }),
      )
      .mockImplementationOnce(async (config) => {
        throw timeoutError(config);
      });

    const { element, router } = await mountWithRouter(
      SocialLogin,
      '/auth/social-login?state=bind-state&code=bind-code',
    );

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('socialLogin.failed');
    });
    expect(element.textContent).not.toContain('socialLogin.processing');
    expect(stubs.adapter.mock.calls.map(([config]) => config.url)).toEqual([
      '/system/auth/get-permission-info',
      '/system/social/user/bind',
    ]);
    expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(
      'ui.fallback.http.requestTimeout',
    );

    const backButton = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'authentication.goToLogin',
    );
    assert(backButton);
    backButton.click();
    await vi.waitFor(() =>
      expect(router.currentRoute.value.path).toBe('/auth/login'),
    );
  });

  it('未绑定表单验证抛出非取消错误时显式呈现失败且不提交登录', async () => {
    sessionStorage.setItem(
      'dushan:social-oauth:unbound-state',
      JSON.stringify({
        type: 20,
        codeParameter: 'code',
        returnPath: '/workbench',
        sessionGeneration: 'g1',
      }),
    );
    stubs.adapter.mockImplementationOnce(async (config) => ({
      config,
      data: {
        code: 1_002_000_005,
        message: 'not bound',
        data: null,
        error: null,
      },
      headers: { 'content-type': 'application/json' },
      status: 200,
      statusText: 'OK',
    }));

    const { element } = await mountWithRouter(
      SocialLogin,
      '/auth/social-login?state=unbound-state&code=unbound-code',
    );

    await vi.waitFor(() =>
      expect(element.querySelector('[data-binding-form]')).not.toBeNull(),
    );

    stubs.verify.mockRejectedValueOnce(
      new DOMException('验证码实例已关闭', 'InvalidStateError'),
    );
    stubs.submit!({ username: 'admin', password: 'Fixture-Passw0rd!' });

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('utils.captcha.failed');
    });
    expect(stubs.adapter).toHaveBeenCalledTimes(1);
    expect(stubs.adapter.mock.calls.map(([config]) => config.url)).toEqual([
      '/system/auth/social-login',
    ]);
  });
});
