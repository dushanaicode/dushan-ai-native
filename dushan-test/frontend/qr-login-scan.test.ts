import { createApp, nextTick } from 'vue';
import {
  createMemoryHistory,
  createRouter,
  createWebHashHistory,
  createWebHistory,
} from 'vue-router';

import { AxiosError } from '@vben/request';

import { afterEach, assert, beforeEach, expect, it, vi } from 'vitest';

import QrLoginScan from '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/qr-login-scan.vue';

const api = vi.hoisted(() => ({
  enabled: vi.fn(),
  scan: vi.fn(),
  confirm: vi.fn(),
  notify: vi.fn(),
  elMessageError: vi.fn(),
  session: { generation: 'first', token: 'access' as null | string },
  user: { userId: '501', realName: '管理员' },
}));

vi.mock('@vben/stores', () => ({
  useUserStore: () => ({ userInfo: api.user }),
}));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: () => ({ ...api.session }) }),
}));
vi.mock('#/api/core/qr-login', () => ({
  isQrLoginEnabled: api.enabled,
  scanQrLogin: api.scan,
  confirmQrLogin: api.confirm,
}));
vi.mock('#/api/error-feedback', async (importOriginal) => {
  const actual =
    await importOriginal<
      typeof import('../../dushan-frontend/apps/web-ele/src/api/error-feedback')
    >();
  return {
    ...actual,
    notifyError: api.notify,
  };
});
vi.mock('#/locales', () => ({
  $t: (key: string, params?: Record<string, string>) =>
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
    ElCard: control('section'),
    ElMessage: { error: api.elMessageError },
  };
});

const ticket = 'a'.repeat(43);
const cleanups: Array<() => void> = [];
beforeEach(() => {
  api.user.userId = '501';
  api.session = { generation: 'first', token: 'access' };
  api.enabled.mockResolvedValue(true);
  api.scan.mockResolvedValue({
    code: '123456',
    expiresAt: Date.now() + 180000,
    status: 'scanned',
    browser: 'Chrome',
    ip: '192.168.1.10',
  });
  api.confirm.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanups.splice(0).forEach((cleanup) => cleanup());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

async function mountScan(query = '') {
  vi.stubGlobal('isSecureContext', false);
  vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('iPhone');
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/auth/qr-scan', name: 'QrLoginScan', component: QrLoginScan },
    ],
  });
  const app = createApp(QrLoginScan);
  app.directive('loading', () => {});
  await router.push(`/auth/qr-scan${query}`);
  app.use(router);
  const element = document.createElement('div');
  app.mount(element);
  cleanups.push(() => app.unmount());
  await nextTick();
  return element;
}

it('通过 HTTP 主动扫码显示当前用户和限制原因，不提供相机按钮', async () => {
  const element = await mountScan();
  expect(element.querySelector('h1')?.textContent).toBe('qrLogin.scan');
  expect(element.textContent).toContain('qrLogin.signedInAs 管理员');
  expect(element.textContent).toContain('qrLogin.httpsRequired');
  expect(element.textContent).toContain('qrLogin.browserSessionHint');
  expect(
    [...element.querySelectorAll('button')].some(
      (button) => button.textContent?.trim() === 'qrLogin.scan',
    ),
  ).toBe(false);
  expect(api.scan).not.toHaveBeenCalled();
});

it.each([
  '?other=value',
  '?ticket=short',
  `?ticket=${ticket}&extra=1`,
  `?ticket=${ticket}&ticket=${ticket}`,
  `?ticket=${ticket}#fragment`,
])('直达链接参数非法时明确拒绝，不转入主动扫码 %s', async (query) => {
  const element = await mountScan(query);
  const alert = element.querySelector('[role="alert"]');
  assert(alert);
  expect(alert.textContent).toBe('qrLogin.invalidCode');
  expect(element.textContent).not.toContain('qrLogin.httpsRequired');
  expect(api.scan).not.toHaveBeenCalled();
});

it.each(['会话', '用户标识'])('缺少%s时不发起扫描', async (missing) => {
  if (missing === '会话') api.session.token = null;
  else api.user.userId = '';
  await mountScan(`?ticket=${ticket}`);
  await vi.waitFor(() =>
    expect(api.notify).toHaveBeenCalledExactlyOnceWith(
      new Error('authentication.loginAgainSubTitle'),
    ),
  );
  expect(api.scan).not.toHaveBeenCalled();
});

async function openConfirmation(action: string) {
  const element = await mountScan(`?ticket=${ticket}`);
  await vi.waitFor(() => expect(element.textContent).toContain('123456'));
  expect(api.scan).toHaveBeenCalledExactlyOnceWith(ticket, {
    generation: 'first',
    token: 'access',
  });
  const heading = element.querySelector('h1');
  assert(heading);
  expect(heading.textContent).toBe('qrLogin.scanTitle');
  expect(element.textContent).toContain('Chrome');
  expect(element.textContent).toContain('192.168.1.10');
  expect(element.textContent).not.toContain('qrLogin.httpsRequired');
  const button = [...element.querySelectorAll('button')].find(
    (entry) => entry.textContent.trim() === `qrLogin.${action}`,
  );
  assert(button);
  return { button, element };
}

it.each([
  ['confirm', true, 'approved'],
  ['cancel', false, 'cancelled'],
] as const)(
  '系统相机打开 HTTP 链接，同一会话刷新令牌后可执行 %s',
  async (action, approve, result) => {
    const { button, element } = await openConfirmation(action);
    api.session.token = 'refreshed';
    button.click();
    await vi.waitFor(() =>
      expect(element.textContent).toContain(`qrLogin.result.${result}`),
    );
    expect(api.confirm).toHaveBeenCalledExactlyOnceWith(ticket, approve, {
      generation: 'first',
      token: 'refreshed',
    });
    expect(api.notify).not.toHaveBeenCalled();
  },
);

it.each([
  ['confirm', '换代'],
  ['cancel', '换人'],
  ['confirm', '退出'],
])('扫描后%s前发生%s时拒绝操作', async (action, change) => {
  const { button, element } = await openConfirmation(action);
  if (change === '换代') api.session.generation = 'next';
  if (change === '换人') api.user.userId = '502';
  if (change === '退出') api.session.token = null;
  button.click();
  await nextTick();
  expect(api.notify).toHaveBeenCalledExactlyOnceWith(
    new Error('authentication.loginAgainSubTitle'),
  );
  expect(api.confirm).not.toHaveBeenCalled();
  expect(element.textContent).not.toContain('123456');
});

it('能力查询失败时显示失败与重试按钮而不显示未开启，重试恢复后进入确认页', async () => {
  api.enabled
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce(true);
  const element = await mountScan(`?ticket=${ticket}`);

  await vi.waitFor(() => {
    const alert = element.querySelector('[role="alert"]');
    assert(alert);
    expect(alert.textContent).toContain('ui.actionMessage.operationFailed');
  });
  expect(element.textContent).not.toContain('qrLogin.disabled');

  const retryButton = [...element.querySelectorAll('button')].find(
    (entry) => entry.textContent?.trim() === 'qrLogin.retry',
  );
  assert(retryButton);
  retryButton.click();

  await vi.waitFor(() => expect(element.textContent).toContain('123456'));
  expect(api.enabled).toHaveBeenCalledTimes(2);
  expect(api.scan).toHaveBeenCalledExactlyOnceWith(ticket, {
    generation: 'first',
    token: 'access',
  });
});

it('能力查询收到取消错误时进入失败重试态而不是停留在检查中或误显相机卡片', async () => {
  api.enabled
    .mockRejectedValueOnce(new AxiosError('canceled', 'ERR_CANCELED'))
    .mockResolvedValueOnce(true);
  const element = await mountScan(`?ticket=${ticket}`);

  await vi.waitFor(() => {
    const alert = element.querySelector('[role="alert"]');
    assert(alert);
    expect(alert.textContent).toContain('ui.actionMessage.operationFailed');
  });
  expect(element.textContent).not.toContain('qrLogin.httpsRequired');
  expect(element.textContent).not.toContain('qrLogin.disabled');

  const retryButton = [...element.querySelectorAll('button')].find(
    (entry) => entry.textContent?.trim() === 'qrLogin.retry',
  );
  assert(retryButton);
  retryButton.click();

  await vi.waitFor(() => expect(element.textContent).toContain('123456'));
  expect(api.enabled).toHaveBeenCalledTimes(2);
});

it('能力接口明确关闭时显示已关闭且不提供重试按钮', async () => {
  api.enabled.mockResolvedValueOnce(false);
  const element = await mountScan(`?ticket=${ticket}`);

  await vi.waitFor(() =>
    expect(element.textContent).toContain('qrLogin.disabled'),
  );
  expect(
    [...element.querySelectorAll('button')].some(
      (entry) => entry.textContent?.trim() === 'qrLogin.retry',
    ),
  ).toBe(false);
  expect(api.scan).not.toHaveBeenCalled();
});

it('扫描请求在途期间发生跨标签切换会话时拒绝展示旧代次详情', async () => {
  const pending = Promise.withResolvers<any>();
  api.scan.mockReturnValueOnce(pending.promise);
  const element = await mountScan(`?ticket=${ticket}`);
  await vi.waitFor(() => expect(api.scan).toHaveBeenCalledOnce());

  api.session = { generation: 'switched', token: 'other-token' };
  api.user.userId = '502';
  pending.resolve({
    code: '123456',
    expiresAt: Date.now() + 180_000,
    status: 'scanned',
    browser: 'Chrome',
    ip: '192.168.1.10',
  });

  await vi.waitFor(() =>
    expect(api.notify).toHaveBeenCalledExactlyOnceWith(
      new Error('authentication.loginAgainSubTitle'),
    ),
  );
  expect(element.textContent).not.toContain('123456');
});

it.each([
  ['hash', '/console/', '/console/#/auth/qr-scan'],
  ['history', '/console/', '/console/auth/qr-scan'],
] as const)(
  '相机解析在真实 %s 子路径 %s 下接受同基路径二维码并拒绝根路径或错来源',
  async (mode, base, expectedPath) => {
    vi.stubGlobal('isSecureContext', false);
    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('iPhone');
    const originalHref = location.href;
    const originalState = history.state;
    const startUrl =
      mode === 'hash' ? `${base}#/auth/qr-scan` : `${base}auth/qr-scan`;
    history.replaceState(null, '', startUrl);
    const router = createRouter({
      history:
        mode === 'hash' ? createWebHashHistory(base) : createWebHistory(base),
      routes: [
        { path: '/auth/qr-scan', name: 'QrLoginScan', component: QrLoginScan },
      ],
    });
    await router.push('/auth/qr-scan');
    await router.isReady();
    const app = createApp(QrLoginScan);
    app.directive('loading', () => {});
    app.use(router);
    const element = document.createElement('div');
    const instance = app.mount(element);
    cleanups.push(() => {
      app.unmount();
      router.options.history.destroy();
      history.replaceState(originalState, '', originalHref);
    });
    await nextTick();

    const state = (
      instance.$ as unknown as {
        setupState: { openCode: (text: string) => Promise<void> };
      }
    ).setupState;

    const rootOnlyUrl =
      mode === 'hash'
        ? `${window.location.origin}/#/auth/qr-scan?ticket=${ticket}`
        : `${window.location.origin}/auth/qr-scan?ticket=${ticket}`;
    await state.openCode(rootOnlyUrl);
    expect(api.elMessageError).toHaveBeenCalledWith('qrLogin.invalidCode');
    expect(router.currentRoute.value.query).toEqual({});

    api.elMessageError.mockClear();
    await state.openCode(
      `https://evil.example${expectedPath}?ticket=${ticket}`,
    );
    expect(api.elMessageError).toHaveBeenCalledWith('qrLogin.invalidCode');
    expect(router.currentRoute.value.query).toEqual({});

    api.elMessageError.mockClear();
    await state.openCode(
      `${window.location.origin}${expectedPath}?ticket=${ticket}`,
    );
    expect(api.elMessageError).not.toHaveBeenCalled();
    expect(router.currentRoute.value.query).toEqual({ ticket });
  },
);
