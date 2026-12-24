import { locks as webLocks } from 'node:worker_threads';

import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { initStores, useAccessStore } from '@vben/stores';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { loginApi, logoutApi } from '#/api';
import { consumeQrLogin } from '#/api/core/qr-login';
import { requestClient } from '#/api/request';
import { createRouterGuard } from '#/router/guard';
import { installSessionAccess } from '#/router/session-access';
import { SessionChangedError } from '#/services/session/coordinator';
import { setupSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store/auth';

vi.mock('#/api/core/qr-login', () => ({ consumeQrLogin: vi.fn() }));
vi.mock('#/router/access', () => ({
  generateAccess: vi.fn(async () => ({
    accessibleMenus: [],
    accessibleRoutes: [],
  })),
}));
vi.mock('#/router/routes', () => ({
  accessRoutes: [],
  coreRouteNames: ['Root', 'Login', 'Home'],
}));
vi.mock('#/api', () => ({
  getPermissionInfoApi: vi.fn(async () => ({
    menus: [],
    permissions: ['read'],
    user: {
      avatar: '',
      desc: '',
      homePath: '/home',
      realName: '管理员',
      roles: ['admin'],
      token: '',
      userId: '1',
      username: 'admin',
    },
  })),
  loginApi: vi.fn(),
  logoutApi: vi.fn(),
  registerApi: vi.fn(),
  smsLoginApi: vi.fn(),
  socialLoginApi: vi.fn(),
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
      },
      transition: { ...actual.preferences.transition, progress: false },
    },
  };
});

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  requestClient.instance.defaults.adapter = undefined;
  vi.unstubAllGlobals();
  localStorage.clear();
  vi.clearAllMocks();
  vi.mocked(consumeQrLogin).mockReset();
});

function createNamedLockStub() {
  const tails = new Map<string, Promise<void>>();
  const requestedNames: string[] = [];
  const request = async <T>(
    name: string,
    operation: () => Promise<T> | T,
  ): Promise<T> => {
    requestedNames.push(name);
    const previous = tails.get(name) ?? Promise.resolve();
    let release!: () => void;
    const current = new Promise<void>((resolve) => {
      release = resolve;
    });
    tails.set(name, current);
    await previous;
    try {
      return await operation();
    } finally {
      release();
    }
  };
  return { request, requestedNames };
}

async function bootApp(
  namespace: string,
  refresh = async (): Promise<{ accessToken: string; userId: string }> => {
    throw new Error('unexpected refresh');
  },
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        children: [{ component: { render: () => null }, name: 'Home', path: 'home' }],
        component: { render: () => null },
        name: 'Root',
        path: '/',
        redirect: '/home',
      },
      { component: { render: () => null }, name: 'Login', path: '/auth/login' },
      { component: { render: () => null }, name: 'Work', path: '/work' },
    ],
  });
  const app = createApp({ render: () => null });
  await initStores(app, { namespace });
  const observedTokens: string[] = [];
  const stop = useAccessStore().$subscribe(
    (_mutation, state) => {
      if (state.accessToken !== null) observedTokens.push(state.accessToken);
    },
    { flush: 'sync' },
  );
  const session = setupSession({
    expire: async () => {},
    namespace,
    refresh,
  });
  app.use(router);
  createRouterGuard(router);
  const host = document.createElement('div');
  app.mount(host);
  await router.isReady();
  cleanups.push(() => {
    stop();
    session.dispose();
    app.unmount();
    router.options.history.destroy();
  });
  return {
    access: useAccessStore(),
    observedTokens,
    router,
    session,
  };
}

function readPersistedAccessToken(namespace: string): null | string | undefined {
  const raw = localStorage.getItem(`${namespace}-core-access`);
  if (raw === null) return undefined;
  return (JSON.parse(raw) as { accessToken?: null | string }).accessToken;
}

describe('冷启动会话完整性校验与守卫联动', () => {
  it.each(['missing', 'invalid', 'unpaired'] as const)(
    '冷启动遇到%s状态时拒收孤立令牌、同步内存、清理持久态并被路由守卫与请求层拦截',
    async (mode) => {
      const namespace = `cold-start-${mode}`;
      if (mode === 'unpaired') {
        const seedApp = createApp({ render: () => null });
        await initStores(seedApp, { namespace });
        const initial = setupSession({
          expire: async () => {},
          namespace,
          refresh: async () => {
            throw new Error('unexpected refresh');
          },
        });
        await initial.replace({ accessToken: 'paired-token-a', userId: '1' });
        initial.dispose();
      } else if (mode === 'invalid') {
        localStorage.setItem(`${namespace}:session`, 'corrupt-marker-value');
      }

      // 模拟持久化存储中残留非空令牌（孤立/坏标记/与标记不配对）。
      localStorage.setItem(
        `${namespace}-core-access`,
        JSON.stringify({
          accessCodes: ['system:user:delete'],
          accessToken: 'unverified-leftover-token',
          isLockScreen: true,
          lockScreenPassword: 'hash',
          refreshToken: null,
        }),
      );

      const { access, observedTokens, router, session } =
        await bootApp(namespace);
      expect(observedTokens).toEqual([]);

      // 协调器与内存 Pinia 均立即同步为未登录状态。
      expect(session.capture().token).toBeNull();
      expect(access.accessToken).toBeNull();
      expect(access.accessCodes).toEqual([]);
      expect(access.isLockScreen).toBe(false);

      // 持久存储中的损坏标记与残留令牌被清理。
      expect(localStorage.getItem(`${namespace}:session`)).toBeNull();
      expect(readPersistedAccessToken(namespace)).toBeNull();

      // 路由守卫读取已验证快照，拦截受保护路由并跳回登录页。
      await router.push('/work');
      expect(router.currentRoute.value.path).toBe('/auth/login');

      // 请求层拒绝发包。
      const sent: string[] = [];
      requestClient.instance.defaults.adapter = async (config) => {
        sent.push(String(config.url));
        return {
          config,
          data: { code: 0, data: true, error: null, message: '' },
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      };
      await expect(
        requestClient.get('/system/auth/get-permission-info'),
      ).rejects.toBeInstanceOf(SessionChangedError);
      expect(sent).toEqual([]);
    },
  );

  it('正常首次启动（标记与令牌均为空）初始化为空会话，被守卫拦截且随后登录可用', async () => {
    const namespace = 'cold-start-fresh';
    const { access, router, session } = await bootApp(namespace);

    expect(session.capture().token).toBeNull();
    expect(access.accessToken).toBeNull();
    expect(localStorage.getItem(`${namespace}:session`)).not.toBeNull();

    await router.push('/work');
    expect(router.currentRoute.value.path).toBe('/auth/login');

    await session.replace({ accessToken: 'fresh-login-token', userId: '1' });
    expect(session.capture().token).toBe('fresh-login-token');
    expect(access.accessToken).toBe('fresh-login-token');
    expect(readPersistedAccessToken(namespace)).toBe('fresh-login-token');
  });

  it('真实 Web Locks 排队期间冷启不能提前改写孤立令牌', async () => {
    const namespace = 'cold-locked';
    const key = `${namespace}-core-access`;
    vi.stubGlobal('navigator', { locks: webLocks });
    const original = JSON.stringify({ accessToken: 'orphan' });
    localStorage.setItem(key, original);
    const release = Promise.withResolvers<void>();
    const entered = Promise.withResolvers<void>();
    const hold = webLocks.request(`${namespace}:session:commit`, async () => {
      entered.resolve();
      await release.promise;
    });
    await entered.promise;
    try {
      const { session, access } = await bootApp(namespace);
      expect(session.capture().token).toBeNull();
      expect(access.accessToken).toBeNull();
      await nextTick();
      expect(localStorage.getItem(key)).toBe(original);
      release.resolve();
      await session.ready;
      expect(readPersistedAccessToken(namespace)).toBeNull();
    } finally {
      release.resolve();
      await hold;
    }
  }, 8000);

  it('初始化锁拒绝时启动方收到错误，不能把失败当成已就绪', async () => {
    const failure = new Error('lock unavailable');
    vi.stubGlobal('navigator', {
      locks: { request: () => Promise.reject(failure) },
    });
    const app = createApp({ render: () => null });
    const namespace = 'cold-lock-rejected';
    await initStores(app, { namespace });
    const session = setupSession({
      namespace,
      expire: vi.fn(),
      refresh: vi.fn(),
    });
    cleanups.push(() => session.dispose());
    await expect(session.ready).rejects.toBe(failure);
    expect(localStorage.getItem(`${namespace}:session`)).toBeNull();
  }, 5000);

  it('真实 Web Locks 阻塞登录和注销提交时，Pinia 自动保存不提前改动凭据', async () => {
    const namespace = 'locked-commit';
    vi.stubGlobal('navigator', { locks: webLocks });
    const { session, router, access } = await bootApp(namespace);
    await session.ready;
    cleanups.push(
      installSessionAccess({
        clear: useAuthStore().clearSessionAccess,
        onExternalChange: vi.fn(),
        router,
        routes: [...router.options.routes],
        session,
      }),
    );
    const key = `${namespace}:session`;
    for (const next of ['signed-in', null]) {
      const before = session.capture();
      const marker = localStorage.getItem(key);
      const persisted = readPersistedAccessToken(namespace);
      const entered = Promise.withResolvers<void>();
      const release = Promise.withResolvers<void>();
      const hold = webLocks.request(`${key}:commit`, async () => {
        entered.resolve();
        await release.promise;
      });
      await entered.promise;
      const commit = session.replace(
        next === null ? null : { accessToken: next, userId: '1' },
        before,
      );
      try {
        access.setAccessCodes(['changed']);
        await nextTick();
        expect(session.capture().token).toBeNull();
        expect(readPersistedAccessToken(namespace)).toBe(persisted);
        expect(localStorage.getItem(key)).toBe(marker);
      } finally {
        release.resolve();
        await hold;
        await commit;
      }
      expect(readPersistedAccessToken(namespace)).toBe(next);
      expect(session.capture().token).toBe(next);
      expect(localStorage.getItem(key)).not.toBe(marker);
    }
  }, 8000);

  it('真实 Web Locks 下登录、权限清理和续期迟到均不能把旧代写回另一页', async () => {
    const namespace = 'real-locks';
    const key = `${namespace}-core-access`;
    vi.stubGlobal('navigator', { locks: webLocks });
    const start = Promise.withResolvers<void>();
    const reply = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    const first = await bootApp(namespace, async () => {
      start.resolve();
      return reply.promise;
    });
    await first.session.ready;
    const auth = useAuthStore();
    cleanups.push(
      installSessionAccess({
        clear: auth.clearSessionAccess,
        onExternalChange: vi.fn(),
        router: first.router,
        routes: [...first.router.options.routes],
        session: first.session,
      }),
    );
    vi.mocked(loginApi).mockResolvedValueOnce({
      accessToken: 'first',
      userId: '1',
    });
    await auth.authLogin({});
    const old = first.session.capture();
    const peer = await bootApp(namespace);
    const refresh = first.session.refresh(old);
    await start.promise;
    try {
      await peer.session.replace(null, old);
      const cleared = localStorage.getItem(key);
      first.access.setAccessCodes(['old-permission']);
      await nextTick();
      expect(localStorage.getItem(key)).toBe(cleared);
      const fresh = await bootApp(namespace);
      expect(fresh.access.accessCodes).toEqual([]);
      expect(readPersistedAccessToken(namespace)).toBeNull();
    } finally {
      reply.resolve({ accessToken: 'late', userId: '1' });
      await expect(refresh).rejects.toBeInstanceOf(SessionChangedError);
    }
    expect(first.session.capture()).toEqual(peer.session.capture());
    expect(first.access.accessToken).toBeNull();
  }, 8000);

  it('冷启动时主体被替换，令牌与代次未变也不放行', async () => {
    const namespace = 'identity-binding';
    const seed = await bootApp(namespace);
    await seed.session.ready;
    const issued = await seed.session.replace({
      accessToken: 'bound',
      userId: '41',
    });
    const key = namespace + ':session';
    const original = localStorage.getItem(key)!;
    const tampered = original.replace(':41:', ':42:');
    expect(tampered).not.toBe(original);
    localStorage.setItem(key, tampered);
    const peer = await bootApp(namespace);
    await peer.session.ready;
    expect(peer.observedTokens).toEqual([]);
    expect(peer.session.capture().userId).toBeNull();
    expect(peer.session.capture().generation).not.toBe(issued.generation);
    expect(readPersistedAccessToken(namespace)).toBeNull();
    await peer.router.push('/work');
    expect(peer.router.currentRoute.value.path).toBe('/auth/login');
  });

  it('没有 Web Locks 时不发送登录、扫码消费或 Cookie 注销', async () => {
    vi.stubGlobal('navigator', { locks: undefined });
    const first = await bootApp('without-locks');
    await first.session.ready;
    const auth = useAuthStore();
    await expect(auth.authLogin({})).rejects.toThrow('Web Locks');
    await expect(
      auth.authQrLogin('approved', first.session.capture()),
    ).rejects.toThrow('Web Locks');
    await first.session.replace({ accessToken: 'old', userId: '1' });
    const logout = auth.logout(false);
    expect(first.session.capture().token).toBeNull();
    await expect(logout).rejects.toThrow('Web Locks');
    expect(loginApi).not.toHaveBeenCalled();
    expect(consumeQrLogin).not.toHaveBeenCalled();
    expect(logoutApi).not.toHaveBeenCalled();
  });

  it('扫码票据等待批准期间同人另登，锁内拒绝消费旧票据', async () => {
    vi.stubGlobal('navigator', { locks: webLocks });
    const first = await bootApp('ticket-owner');
    await first.session.ready;
    const owner = first.session.capture();
    const current = await first.session.replace({
      accessToken: 'later',
      userId: '1',
    });
    await expect(
      useAuthStore().authQrLogin('approved', owner),
    ).rejects.toBeInstanceOf(SessionChangedError);
    expect(consumeQrLogin).not.toHaveBeenCalled();
    expect(first.session.capture()).toEqual(current);
  });

  it.each(['普通登录', '续期', '注销'])(
    '真实 Web Locks 跨页排队，%s 回包前扫码不能改写共享 Cookie',
    async (kind) => {
      vi.stubGlobal('navigator', { locks: webLocks });
      const namespace = 'shared-cookie';
      let cookie = '';
      const responses: string[] = [];
      const gate = Promise.withResolvers<void>();
      const started = vi.fn();
      async function lateResponse() {
        started();
        await gate.promise;
        responses.push(kind);
        cookie = kind === '注销' ? '' : 'first';
        return { accessToken: 'first', userId: '1' };
      }
      const first = await bootApp(namespace, lateResponse);
      await first.session.ready;
      const firstAuth = useAuthStore();
      vi.mocked(loginApi).mockResolvedValueOnce({
        accessToken: 'old',
        userId: '1',
      });
      await firstAuth.authLogin({});
      vi.mocked(consumeQrLogin).mockImplementationOnce(async () => {
        responses.push('扫码');
        cookie = 'second';
        return { accessToken: 'second', userId: '1' };
      });
      if (kind === '普通登录')
        vi.mocked(loginApi).mockImplementationOnce(lateResponse);
      if (kind === '注销') {
        vi.mocked(logoutApi).mockImplementationOnce(async () => {
          await lateResponse();
        });
      }
      const pending = Promise.allSettled([
        kind === '注销'
          ? firstAuth.logout(false)
          : kind === '续期'
            ? first.session.refresh()
            : firstAuth.authLogin({}),
      ]);
      await vi.waitFor(() => expect(started).toHaveBeenCalledOnce());
      if (kind === '注销') expect(first.session.capture().token).toBeNull();
      const peer = await bootApp(namespace);
      await peer.session.ready;
      const secondAuth = useAuthStore();
      const attempt = Promise.allSettled([
        secondAuth.authQrLogin('approved', peer.session.capture()),
      ]);
      await webLocks.request(namespace + ':session:commit', () => undefined);
      const premature = vi.mocked(consumeQrLogin).mock.calls.length;
      gate.resolve();
      const [oldResult] = await pending;
      const [nextResult] = await attempt;
      expect(premature).toBe(0);
      if (kind === '普通登录') {
        expect(nextResult).toMatchObject({
          status: 'rejected',
          reason: expect.any(SessionChangedError),
        });
        expect(responses).toEqual(['普通登录']);
        expect(consumeQrLogin).not.toHaveBeenCalled();
      } else {
        expect(nextResult.status).toBe('fulfilled');
        expect(responses).toEqual([kind, '扫码']);
        expect(consumeQrLogin).toHaveBeenCalledOnce();
      }
      expect(oldResult.status).toBe('fulfilled');
      expect(peer.session.capture().token).toBe(cookie);
      expect(peer.session.capture().userId).toBe('1');
      expect(first.session.capture()).toEqual(peer.session.capture());
    },
    8000,
  );

  it('空存储下使用 Web Locks 首次登录，配对会话可被新页面读取', async () => {
    const namespace = 'cold-start-login';
    const locks = createNamedLockStub();
    vi.stubGlobal('navigator', { locks });
    expect(localStorage.getItem(`${namespace}:session`)).toBeNull();
    expect(readPersistedAccessToken(namespace)).toBeUndefined();

    const { access, router, session } = await bootApp(namespace);
    await router.push('/auth/login');
    const auth = useAuthStore();
    cleanups.push(
      installSessionAccess({
        clear: auth.clearSessionAccess,
        onExternalChange: vi.fn(),
        router,
        routes: [...router.options.routes],
        session,
      }),
    );
    vi.mocked(loginApi).mockResolvedValueOnce({
      accessToken: 'first-login',
      userId: '1',
    });

    await auth.authLogin({});
    expect(locks.requestedNames).toContain(`${namespace}:session:commit`);
    expect(router.currentRoute.value.path).toBe('/home');
    expect(access.accessToken).toBe('first-login');
    expect(access.accessCodes).toEqual(['read']);
    expect(readPersistedAccessToken(namespace)).toBe('first-login');
    const loggedIn = session.capture();
    expect(loggedIn.token).toBe('first-login');
    const peer = await bootApp(namespace);
    expect(peer.session.capture()).toEqual(loggedIn);
  });

  it('首次初始化还在等锁时捕获的空会话可以提交登录', async () => {
    const namespace = 'cold-start-pending';
    vi.stubGlobal('navigator', { locks: createNamedLockStub() });
    const app = createApp({ render: () => null });
    await initStores(app, { namespace });
    const session = setupSession({
      expire: async () => {},
      namespace,
      refresh: vi.fn(),
    });
    cleanups.push(() => session.dispose());
    const anonymous = session.capture();
    expect(anonymous.token).toBeNull();
    expect(localStorage.getItem(`${namespace}:session`)).toBeNull();

    await session.replace(
      { accessToken: 'first-login', userId: '1' },
      anonymous,
    );
    expect(session.capture().token).toBe('first-login');
    expect(readPersistedAccessToken(namespace)).toBe('first-login');
    expect(() => session.assertCurrent(anonymous)).toThrow(SessionChangedError);
  });

  it('同页退出立即作废还在等提交锁的登录结果', async () => {
    const namespace = 'cold-start-cancel';
    vi.stubGlobal('navigator', { locks: createNamedLockStub() });
    const { session } = await bootApp(namespace);

    const login = session.replace(
      { accessToken: 'late-login', userId: '1' },
      session.capture(),
    );
    const logout = session.replace(null, session.capture());
    expect(session.capture().token).toBeNull();
    await Promise.all([
      expect(login).rejects.toBeInstanceOf(SessionChangedError),
      logout,
    ]);
    expect(session.capture().token).toBeNull();
    expect(readPersistedAccessToken(namespace)).toBeNull();
  });

  it.each([null, 'peer-login'])(
    '另一页先提交 %s 后，排队的旧登录不得覆盖新代',
    async (replacement) => {
      const namespace = 'cold-start-competing';
      const locks = createNamedLockStub();
      vi.stubGlobal('navigator', { locks });
      const first = await bootApp(namespace);
      await first.session.replace({
        accessToken: 'previous-login',
        userId: '1',
      });
      const peer = await bootApp(namespace);
      const previous = first.session.capture();
      const winner = peer.session.replace(
        replacement === null ? null : { accessToken: replacement, userId: '1' },
        peer.session.capture(),
      );
      // 在另一页写完、本页排队的登录尚未拿锁时，旧身份就应失效。
      const recheck = locks.request(`${namespace}:session:commit`, () => {
        expect(() => first.session.assertCurrent(previous)).toThrow(
          SessionChangedError,
        );
      });
      const stale = first.session.replace(
        { accessToken: 'late-login', userId: '1' },
        previous,
      );
      const pending = first.session.capture();

      await Promise.all([
        winner,
        recheck,
        expect(stale).rejects.toBeInstanceOf(SessionChangedError),
      ]);
      expect(pending.token).not.toBe('late-login');
      const current = peer.session.capture();
      expect(current.token).toBe(replacement);
      expect(current.generation).not.toBe(previous.generation);
      expect(first.session.capture()).toEqual(current);
      expect(readPersistedAccessToken(namespace)).toBe(replacement);
    },
  );

  it('正常已登录重载（合法配对标记与令牌）保留登录态并放行受保护路由', async () => {
    const namespace = 'cold-start-valid-reload';
    const seedApp = createApp({ render: () => null });
    await initStores(seedApp, { namespace });
    const seed = setupSession({
      expire: async () => {},
      namespace,
      refresh: async () => {
        throw new Error('unexpected refresh');
      },
    });
    await seed.replace({ accessToken: 'valid-reloaded-token', userId: '1' });
    const expectedGeneration = seed.capture().generation;
    seed.dispose();

    const { access, router, session } = await bootApp(namespace);
    expect(session.capture()).toEqual({
      generation: expectedGeneration,
      userId: '1',
      token: 'valid-reloaded-token',
    });
    expect(access.accessToken).toBe('valid-reloaded-token');

    await router.push('/work');
    expect(router.currentRoute.value.path).toBe('/work');
  });

  it('冷启动清理在提交锁内发现并发新代时保留该有效会话而不误清', async () => {
    const namespace = 'cold-start-concurrent-new-gen';
    const locks = createNamedLockStub();
    const holdBeforeCleanup = Promise.withResolvers<void>();
    const cleanupRequested = Promise.withResolvers<void>();
    let interceptedCleanup = false;

    // 预置坏标记与孤立令牌。
    localStorage.setItem(`${namespace}:session`, 'corrupt-marker');
    localStorage.setItem(
      `${namespace}-core-access`,
      JSON.stringify({
        accessCodes: [],
        accessToken: 'orphan-token',
        isLockScreen: false,
        refreshToken: null,
      }),
    );

    vi.stubGlobal('navigator', {
      locks: {
        request: async <T>(
          name: string,
          operation: () => Promise<T> | T,
        ): Promise<T> => {
          if (name === `${namespace}:session:commit` && !interceptedCleanup) {
            interceptedCleanup = true;
            cleanupRequested.resolve();
            await holdBeforeCleanup.promise;
          }
          return locks.request(name, operation);
        },
      },
    });

    // 当前页在坏标记状态下冷启动：立即同步未登录，并等待提交锁进入清理复核。
    const { access, session } = await bootApp(namespace);
    expect(session.capture().token).toBeNull();
    expect(access.accessToken).toBeNull();
    await cleanupRequested.promise;

    // 在当前页拿到提交锁之前，另一页完成合法登录并写入配对的新代会话。
    const peerApp = createApp({ render: () => null });
    await initStores(peerApp, { namespace });
    const peer = setupSession({
      expire: async () => {},
      namespace,
      refresh: async () => {
        throw new Error('unexpected refresh');
      },
    });
    cleanups.push(() => peer.dispose());
    await peer.replace({ accessToken: 'concurrent-valid-token', userId: '1' });
    const peerGeneration = peer.capture().generation;

    // 放开当前页冷启动清理，进入提交锁复核后应保留并发新代而不误清。
    holdBeforeCleanup.resolve();

    await vi.waitFor(() => {
      expect(session.capture()).toEqual({
        generation: peerGeneration,
        userId: '1',
        token: 'concurrent-valid-token',
      });
    });
    expect(access.accessToken).toBe('concurrent-valid-token');
    expect(readPersistedAccessToken(namespace)).toBe('concurrent-valid-token');
  });
});
