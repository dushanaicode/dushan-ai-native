/* eslint-disable vue/one-component-per-file -- 覆盖扫码登录页在双路由子路径与真实拦截器故障下的可恢复行为。 */
import { createApp, nextTick } from 'vue';
import {
  createRouter,
  createWebHashHistory,
  createWebHistory,
} from 'vue-router';

import { AxiosError } from '@vben/request';

import { afterEach, assert, beforeEach, describe, expect, it, vi } from 'vitest';

import { parseQrLoginUrl, qrLoginUrl } from '#/services/qr-login';

const stubs = vi.hoisted(() => ({
  adapter: vi.fn(),
  elError: vi.fn(),
  elWarning: vi.fn(),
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
vi.mock('#/locales', () => ({
  $t: (key: string, params?: Record<string, unknown>) =>
    `${key} ${params ? Object.values(params).join(' ') : ''}`.trim(),
}));
vi.mock('element-plus', async () => {
  const { defineComponent, h } = await import('vue');
  const control = (tag: string) =>
    defineComponent({
      setup:
        (_, { attrs, slots }) =>
        () =>
          h(tag, attrs, slots.default?.()),
    });
  return {
    ElButton: control('button'),
    ElMessage: { error: stubs.elError, warning: stubs.elWarning },
    ElNotification: vi.fn(),
  };
});

const ticket = 'b'.repeat(43);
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

function createdTicket() {
  return {
    ticket,
    code: '654321',
    expiresAt: Date.now() + 180_000,
    pollInterval: 60_000,
  };
}

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  vi.stubEnv('VITE_APP_QR_LOGIN_ENABLE', 'true');
  vi.stubEnv('VITE_APP_QR_LOGIN_ORIGIN', '');
  vi.stubEnv('BASE_URL', '/');
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue(
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
  );
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

async function mountQrCodeLogin(mode: 'hash' | 'history', base: string) {
  vi.stubEnv('BASE_URL', base);
  vi.stubEnv('VITE_ROUTER_HISTORY', mode);
  const { anonymousClient } = await import('#/api/request');
  anonymousClient.instance.defaults.adapter = stubs.adapter;
  const { default: QrCodeLogin } = await import(
    '#/views/_core/authentication/qrcode-login.vue'
  );
  const originalHref = location.href;
  const originalState = history.state;
  const startUrl =
    mode === 'hash'
      ? `${base}#/auth/qrcode-login`
      : `${base}auth/qrcode-login`;
  history.replaceState(null, '', startUrl);
  const router = createRouter({
    history:
      mode === 'hash' ? createWebHashHistory(base) : createWebHistory(base),
    routes: [
      { path: '/auth/login', name: 'Login', component: { render: () => null } },
      {
        path: '/auth/qrcode-login',
        name: 'QrCodeLogin',
        component: QrCodeLogin,
      },
      {
        path: '/auth/qr-scan',
        name: 'QrLoginScan',
        component: { render: () => null },
      },
    ],
  });
  await router.push('/auth/qrcode-login');
  await router.isReady();
  const element = document.createElement('div');
  const app = createApp(QrCodeLogin);
  app.use(router);
  app.directive('loading', () => {});
  const { initStores } = await import('@vben/stores');
  await initStores(app, { namespace: 'qr-login-recovery-test' });
  const { setupSession } = await import('#/services/session/runtime');
  const session = setupSession({
    expire: vi.fn(),
    namespace: 'qr-login-recovery-test',
    refresh: vi.fn(),
  });
  await session.ready;
  cleanups.push(() => session.dispose());
  const instance = app.mount(element);
  cleanups.push(() => {
    app.unmount();
    router.options.history.destroy();
    history.replaceState(originalState, '', originalHref);
  });
  await nextTick();
  const state = (instance.$ as unknown as { setupState: { url: string } })
    .setupState;
  return { element, router, state };
}

describe('真实双路由基路径二维码生成与识别', () => {
  it.each([
    ['hash', '/', '/#/auth/qr-scan'],
    ['hash', '/console/', '/console/#/auth/qr-scan'],
    ['history', '/', '/auth/qr-scan'],
    ['history', '/console/', '/console/auth/qr-scan'],
  ] as const)(
    '%s 路由在基路径 %s 下生成的二维码保留完整部署路径并可被同源识别',
    async (mode, base, expectedPath) => {
      stubs.adapter.mockImplementation(async (config) => {
        if (config.url === '/system/auth/qr-login/enabled')
          return okResponse(config, true);
        if (config.url === '/system/auth/qr-login/create')
          return okResponse(config, createdTicket());
        return okResponse(config, { status: 'waiting' });
      });

      const { element, router, state } = await mountQrCodeLogin(mode, base);

      await vi.waitFor(() => expect(element.textContent).toContain('654321'));
      const expectedUrl = `${window.location.origin}${expectedPath}?ticket=${ticket}`;
      expect(state.url).toBe(expectedUrl);
      const image = element.querySelector<HTMLImageElement>('img');
      assert(image);
      await vi.waitFor(() =>
        expect(image.getAttribute('src')).toMatch(/^data:image\/png;base64,/),
      );

      const scanHref = router.resolve({ name: 'QrLoginScan' }).href;
      expect(
        parseQrLoginUrl(expectedUrl, scanHref, window.location.origin),
      ).toEqual({ ticket });
      expect(() =>
        parseQrLoginUrl(expectedUrl, scanHref, 'https://other.example'),
      ).toThrow('invalid QR origin');
      if (mode === 'hash' && base !== '/') {
        expect(() =>
          parseQrLoginUrl(
            `${window.location.origin}/#/auth/qr-scan?ticket=${ticket}`,
            scanHref,
            window.location.origin,
          ),
        ).toThrow('invalid QR base');
      }
      expect(
        qrLoginUrl(
          router.resolve({ name: 'QrLoginScan', query: { ticket } }).href,
          'https://mobile.example:8443',
        ),
      ).toBe(`https://mobile.example:8443${expectedPath}?ticket=${ticket}`);
    },
  );
});

describe('扫码登录页能力检查故障可恢复', () => {
  it('首次能力检查经真实拦截器断网失败后保留重试按钮，重试恢复后生成二维码', async () => {
    let enabledCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        enabledCalls += 1;
        if (enabledCalls === 1) {
          throw new AxiosError('Network Error', 'ERR_NETWORK', config);
        }
        return okResponse(config, true);
      }
      if (config.url === '/system/auth/qr-login/create') {
        return okResponse(config, createdTicket());
      }
      return okResponse(config, { status: 'waiting' });
    });

    const { element, router } = await mountQrCodeLogin('history', '/');

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('ui.actionMessage.operationFailed');
    });
    expect(router.currentRoute.value.path).toBe('/auth/qrcode-login');
    expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(
      'ui.fallback.http.networkError',
    );

    const retryButton = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'qrLogin.retry',
    );
    assert(retryButton);
    expect(retryButton.disabled).toBe(false);
    retryButton.click();

    await vi.waitFor(() => expect(element.textContent).toContain('654321'));
    expect(enabledCalls).toBe(2);
    expect(element.querySelector('[role="alert"]')).toBeNull();
  });

  it('能力接口明确关闭时直接返回密码登录页且不展示故障提示', async () => {
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        return okResponse(config, false);
      }
      throw new Error(`unexpected ${config.url}`);
    });

    const { router } = await mountQrCodeLogin('history', '/');

    await vi.waitFor(() =>
      expect(router.currentRoute.value.path).toBe('/auth/login'),
    );
    expect(stubs.elError).not.toHaveBeenCalled();
  });

  it('建票超时已弹全局提示后保留局部失败文案并可刷新恢复', async () => {
    let createCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        return okResponse(config, true);
      }
      if (config.url === '/system/auth/qr-login/create') {
        createCalls += 1;
        if (createCalls === 1) {
          throw new AxiosError(
            'timeout of 5000ms exceeded',
            'ECONNABORTED',
            config,
          );
        }
        return okResponse(config, createdTicket());
      }
      return okResponse(config, { status: 'waiting' });
    });

    const { element } = await mountQrCodeLogin('history', '/');

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('ui.actionMessage.operationFailed');
    });
    expect(stubs.elError).toHaveBeenCalledExactlyOnceWith(
      'ui.fallback.http.requestTimeout',
    );

    const refreshButton = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'qrLogin.refresh',
    );
    assert(refreshButton);
    expect(refreshButton.disabled).toBe(false);
    refreshButton.click();

    await vi.waitFor(() => expect(element.textContent).toContain('654321'));
    expect(createCalls).toBe(2);
    expect(element.querySelector('[role="alert"]')).toBeNull();
  });

  it('能力查询收到取消错误时进入失败重试态而不停留在检查中', async () => {
    let enabledCalls = 0;
    stubs.adapter.mockImplementation(async (config) => {
      if (config.url === '/system/auth/qr-login/enabled') {
        enabledCalls += 1;
        if (enabledCalls === 1) {
          throw new AxiosError('canceled', 'ERR_CANCELED', config);
        }
        return okResponse(config, true);
      }
      if (config.url === '/system/auth/qr-login/create') {
        return okResponse(config, createdTicket());
      }
      return okResponse(config, { status: 'waiting' });
    });

    const { element } = await mountQrCodeLogin('history', '/');

    await vi.waitFor(() => {
      const alert = element.querySelector('[role="alert"]');
      assert(alert);
      expect(alert.textContent).toContain('ui.actionMessage.operationFailed');
    });
    const retryButton = [...element.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'qrLogin.retry',
    );
    assert(retryButton);
    expect(retryButton.disabled).toBe(false);
    retryButton.click();

    await vi.waitFor(() => expect(element.textContent).toContain('654321'));
    expect(enabledCalls).toBe(2);
  });
});

describe('扫码扫描与确认接口透传会话快照防跨微任务换人误发包', () => {
  it('调用 scanQrLogin 与 confirmQrLogin 时会话在发包前切换直接拒绝且零发包', async () => {
    const { requestClient } = await import('#/api/request');
    const { confirmQrLogin, scanQrLogin } = await import('#/api/core/qr-login');
    const { SessionChangedError } = await import(
      '#/services/session/coordinator'
    );
    const { setupSession } = await import('#/services/session/runtime');

    const app = createApp({ render: () => null });
    const { initStores: initSessionStores } = await import('@vben/stores');
    await initSessionStores(app, { namespace: 'qr-session-pin-e2e' });
    const session = setupSession({
      namespace: 'qr-session-pin-e2e',
      refresh: async () => ({ accessToken: 'refreshed', userId: '1' }),
      expire: async () => {},
    });
    const sentRequests: Array<{ auth: unknown; url: unknown }> = [];
    requestClient.instance.defaults.adapter = async (config) => {
      sentRequests.push({
        auth: config.headers.Authorization,
        url: config.url,
      });
      if (config.url === '/system/auth/qr-login/scan') {
        return okResponse(config, {
          code: '123456',
          expiresAt: Date.now() + 180_000,
          status: 'scanned',
          browser: 'Chrome',
          ip: '127.0.0.1',
        });
      }
      return okResponse(config, true);
    };

    try {
      // 1) scanQrLogin：本地捕获会话 A 后在请求发出前切换到会话 B -> 拦截器在发包前以 SessionChangedError 拒绝且零发包。
      session.replace({ accessToken: 'token-user-a', userId: '1' });
      const snapshotA = session.capture();
      const scanPromise = scanQrLogin(ticket, snapshotA);
      session.replace({ accessToken: 'token-user-b', userId: '1' });
      await expect(scanPromise).rejects.toBeInstanceOf(SessionChangedError);
      expect(sentRequests).toEqual([]);

      // 2) confirmQrLogin：本地捕获会话 B 后在请求发出前切换到会话 C -> 拦截器在发包前拒绝且零发包。
      const snapshotB = session.capture();
      const confirmPromise = confirmQrLogin(ticket, true, snapshotB);
      session.replace({ accessToken: 'token-user-c', userId: '1' });
      await expect(confirmPromise).rejects.toBeInstanceOf(SessionChangedError);
      expect(sentRequests).toEqual([]);

      // 3) 会话未切换时正常携带当前会话令牌发出请求并返回结果。
      const snapshotC = session.capture();
      const scanned = await scanQrLogin(ticket, snapshotC);
      expect(scanned.code).toBe('123456');
      await confirmQrLogin(ticket, true, snapshotC);
      expect(sentRequests).toEqual([
        { auth: 'Bearer token-user-c', url: '/system/auth/qr-login/scan' },
        { auth: 'Bearer token-user-c', url: '/system/auth/qr-login/confirm' },
      ]);
    } finally {
      session.dispose();
    }
  });
});
