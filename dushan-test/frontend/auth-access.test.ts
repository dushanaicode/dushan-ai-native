import type { Router, RouteRecordRaw } from 'vue-router';

import type { UserInfo } from '@vben/types';

import { createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { useAccessStore, useTabbarStore, useUserStore } from '@vben/stores';
import { cloneDeep } from '@vben/utils';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { createRouterGuard } from '../../dushan-frontend/apps/web-ele/src/router/guard';
import { installSessionAccess } from '../../dushan-frontend/apps/web-ele/src/router/session-access';
import {
  SessionChangedError,
  SessionCoordinator,
} from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import { useAuthStore } from '../../dushan-frontend/apps/web-ele/src/store/auth';

const stubs = vi.hoisted(() => ({
  login: vi.fn(),
  sms: vi.fn(),
  register: vi.fn(),
  social: vi.fn(),
  logout: vi.fn(),
  info: vi.fn(),
  notify: vi.fn(),
  generate: vi.fn(),
  session: undefined as unknown as SessionCoordinator,
}));
vi.mock('#/api', () => ({
  loginApi: stubs.login,
  smsLoginApi: stubs.sms,
  registerApi: stubs.register,
  socialLoginApi: stubs.social,
  logoutApi: stubs.logout,
  getPermissionInfoApi: stubs.info,
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => stubs.session,
}));
vi.mock('#/router/access', () => ({ generateAccess: stubs.generate }));
vi.mock('#/router/routes', () => ({
  accessRoutes: [],
  coreRouteNames: ['Root', 'Login', 'Home'],
}));
vi.mock('element-plus', () => ({ ElNotification: stubs.notify }));
vi.mock('@vben/preferences', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@vben/preferences')>();
  return {
    ...actual,
    preferences: {
      ...actual.preferences,
      app: {
        ...actual.preferences.app,
        loginExpiredMode: 'modal',
        defaultHomePath: '/home',
      },
      transition: { ...actual.preferences.transition, progress: false },
    },
  };
});

const Page = { render: () => null };
const user: UserInfo = {
  userId: '9223372036854775807',
  username: 'user',
  realName: '用户',
  avatar: '',
  roles: ['admin'],
  homePath: '/home',
  desc: '',
  token: '',
};
const cleanups: Array<() => void> = [];
/** 后端 /system/auth/get-permission-info 的一次响应：身份、权限码与授权菜单同源。 */
function permissionInfo(roles: string[] = ['admin']) {
  return {
    user: { ...user, roles },
    permissions: ['read'],
    menus: [],
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  stubs.login.mockResolvedValue({
    accessToken: 'new-token',
    userId: user.userId,
  });
  stubs.logout.mockResolvedValue(undefined);
  stubs.info.mockResolvedValue(permissionInfo());
  stubs.generate.mockImplementation(
    async ({ router, roles }: { roles: string[]; router: Router }) => {
      const name = roles.includes('admin') ? 'admin' : 'member';
      const route = {
        name,
        path: `/${name}`,
        component: Page,
        meta: { title: name },
      };
      router.addRoute('Root', route);
      return { accessibleMenus: [], accessibleRoutes: [route] };
    },
  );
});
afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

async function fixture(options?: {
  commitLock?: ConstructorParameters<
    typeof SessionCoordinator
  >[0]['commitLock'];
  initialToken?: null | string;
  refresh?: (
    signal: AbortSignal,
  ) => Promise<{ accessToken: string; userId: string }>;
}) {
  const pinia = createPinia();
  setActivePinia(pinia);
  const access = useAccessStore();
  const users = useUserStore();
  const tabs = useTabbarStore();
  const routes: RouteRecordRaw[] = [
    {
      name: 'Root',
      path: '/',
      component: Page,
      redirect: '/home',
      children: [{ name: 'Home', path: 'home', component: Page }],
    },
    { name: 'Login', path: '/auth/login', component: Page },
    { name: 'not-found', path: '/:path(.*)*', component: Page },
  ];
  const router = createRouter({
    history: createMemoryHistory(),
    routes: cloneDeep(routes),
  });
  const app = createApp(Page);
  app.use(pinia);
  app.use(router);
  app.mount(document.createElement('div'));
  await router.isReady();
  const initialToken =
    options && 'initialToken' in options ? options.initialToken : 'old-token';
  let shared = {
    generation: 'first',
    userId: initialToken === null ? null : user.userId,
    token: initialToken as null | string,
  };
  access.setAccessToken(shared.token);
  const session = new SessionCoordinator({
    commitLock: options?.commitLock,
    read: () => shared,
    write: (value) => {
      shared = { ...value };
      access.setAccessToken(value.token);
    },
    expire: async () => {},
    refresh:
      options?.refresh ??
      (async () => ({ accessToken: 'refreshed', userId: user.userId })),
    lock: (operation) => operation(),
    subscribe: () => () => {},
  });
  stubs.session = session;
  session.subscribe((next) => access.setAccessToken(next.token));
  const auth = app.runWithContext(() => useAuthStore());
  const external = vi.fn();
  const release = installSessionAccess({
    session,
    router,
    routes,
    clear: auth.clearSessionAccess,
    onExternalChange: external,
  });
  cleanups.push(() => {
    release();
    session.dispose();
    app.unmount();
  });
  return {
    access,
    auth,
    router,
    session,
    tabs,
    users,
    external,
    changeExternal: () => {
      shared = {
        generation: 'external',
        token: 'external-token',
        userId: user.userId,
      };
    },
    writeExternal: (next: { generation: string; token: null | string }) => {
      shared = { ...next, userId: next.token === null ? null : user.userId };
    },
  };
}

describe('IM 待核对原文的会话归属', () => {
  const key = 'dushan:im:pending';
  const snapshot = {
    account: user.userId,
    generation: 'first',
    chats: [
      {
        summary: {
          conversationId: '11',
          peerId: '2',
          peerNickname: '乙',
          lastSeq: '1',
        },
        requests: [{ requestId: crypto.randomUUID(), text: '甲的待发原文' }],
      },
    ],
  };
  const pending = JSON.stringify(snapshot);

  afterEach(() => {
    sessionStorage.removeItem(key);
    sessionStorage.removeItem('unrelated');
  });

  it('甲在首页退出，乙登录后未打开 IM 也无法读取原文和请求键', async () => {
    sessionStorage.setItem(key, pending);
    sessionStorage.setItem('unrelated', 'keep');
    const { auth, router, session } = await fixture();
    expect(router.currentRoute.value.path).toBe('/home');
    expect(sessionStorage.getItem(key)).toBe(pending);
    await auth.logout(false);
    expect.soft(sessionStorage.getItem(key)).toBeNull();
    stubs.login.mockResolvedValue({ accessToken: 'second-token', userId: '2' });
    stubs.info.mockResolvedValue({
      ...permissionInfo(),
      user: { ...user, userId: '2' },
      permissions: [],
    });
    await auth.authLogin({});
    expect(session.capture().userId).toBe('2');
    expect(router.currentRoute.value.path).toBe('/home');
    expect(sessionStorage.getItem(key)).toBeNull();
    expect(sessionStorage.getItem('unrelated')).toBe('keep');
  });

  it('同账号同代次启动和续期保留待核对键，其他标签页换代立即清除', async () => {
    sessionStorage.setItem(key, pending);
    const { changeExternal, session } = await fixture();
    await session.refresh();
    expect(sessionStorage.getItem(key)).toBe(pending);
    changeExternal();
    expect(session.capture().generation).toBe('external');
    expect(sessionStorage.getItem(key)).toBeNull();
  });

  it.each([
    ['其他员工', JSON.stringify({ ...snapshot, account: '3' })],
    ['旧代次', JSON.stringify({ ...snapshot, generation: 'previous' })],
    ['归属损坏', '{'],
  ])('启动时清除%s的待核对键', async (_, value) => {
    sessionStorage.setItem(key, value);
    await fixture();
    expect(sessionStorage.getItem(key)).toBeNull();
  });

  it('未登录启动不保留上一位员工的待核对键', async () => {
    sessionStorage.setItem(key, pending);
    await fixture({ initialToken: null });
    expect(sessionStorage.getItem(key)).toBeNull();
  });
});

describe('实际认证 store 与路由边界', () => {
  it('登录清空在排队时遇到另一页接管，不发起登录也不覆盖新代', async () => {
    const gate = Promise.withResolvers<void>();
    const f = await fixture({ commitLock: (op) => gate.promise.then(op) });
    const login = f.auth.authLogin({});
    f.changeExternal();
    gate.resolve();
    await expect(login).rejects.toBeInstanceOf(SessionChangedError);
    expect(stubs.login).not.toHaveBeenCalled();
    expect(f.session.capture().generation).toBe('external');
  }, 5000);

  it.each(['previous', null])(
    '注销发包前遇到新登录时隔离旧凭据 %s',
    async (initialToken) => {
      const gate = Promise.withResolvers<void>();
      const f = await fixture({
        commitLock: (op) => gate.promise.then(op),
        initialToken,
      });
      const { logoutApi } = await import('#/api/core/auth');
      const { authenticationClient } = await import('#/api/request');
      const sent: unknown[] = [];
      stubs.logout.mockImplementation(logoutApi);
      const requests = authenticationClient.instance.interceptors.request;
      const interceptor = requests.use((settings) => {
        const adapter = settings.adapter;
        settings.adapter = async (config) => {
          if (config.signal?.aborted)
            throw new Error('request already aborted');
          sent.push({
            adapter,
            authorization: config.headers.Authorization,
            cookie: config.withCredentials,
            url: config.url,
          });
          return {
            config,
            data: { code: 0, data: true, error: null, message: '' },
            headers: { 'content-type': 'application/json' },
            status: 200,
            statusText: 'OK',
          };
        };
        return settings;
      });
      cleanups.push(() => requests.eject(interceptor));
      const logout = f.auth.logout(false);
      f.changeExternal();
      const stop = f.session.subscribe((_next, _previous, source) => {
        if (source === 'external') void f.auth.syncExternalSession();
      });
      cleanups.push(stop);
      gate.resolve();
      if (initialToken === null) {
        await expect(logout).rejects.toThrow('未确认');
        expect(sent).toEqual([]);
      } else {
        await logout;
        expect(sent).toEqual([
          {
            adapter: 'fetch',
            authorization: `Bearer ${initialToken}`,
            cookie: false,
            url: '/system/auth/logout',
          },
        ]);
      }
      expect(f.session.capture().generation).toBe('external');
      expect(f.router.currentRoute.value.path).not.toBe('/auth/login');
    },
    5000,
  );

  it('提交锁同步发现接管时也不能把新代当作本次注销代', async () => {
    let takeover: () => void;
    const f = await fixture({
      commitLock: (op) => {
        takeover();
        return op();
      },
    });
    takeover = f.changeExternal;
    await f.auth.logout(false);
    expect(stubs.logout).toHaveBeenCalledExactlyOnceWith('old-token', {
      includeRefreshCookie: false,
      signal: expect.objectContaining({ aborted: false }),
    });
    expect(f.session.capture().generation).toBe('external');
    expect(f.router.currentRoute.value.path).toBe('/home');
  }, 5000);

  it('同页新登录抢在注销发包之前时只撤销旧令牌', async () => {
    const gate = Promise.withResolvers<void>();
    const f = await fixture({ commitLock: (op) => gate.promise.then(op) });
    const revoke = f.auth.logout(false);
    const login = f.auth.authLogin({});
    gate.resolve();
    await Promise.all([revoke, login]);
    expect(stubs.logout).toHaveBeenCalledExactlyOnceWith('old-token', {
      includeRefreshCookie: false,
      signal: expect.objectContaining({ aborted: false }),
    });
    expect(f.session.capture().token).toBe('new-token');
  }, 5000);

  it('登录提交后另一页接管，旧回调不能读取或清除新身份', async () => {
    let commits = 0;
    const f = await fixture({
      commitLock: async (op) => {
        const result = await op();
        if (++commits === 2) f.changeExternal();
        return result;
      },
    });
    await expect(f.auth.authLogin({})).rejects.toBeInstanceOf(
      SessionChangedError,
    );
    expect(stubs.info).not.toHaveBeenCalled();
    expect(f.session.capture().generation).toBe('external');
  }, 5000);

  it('已发往服务器的 Cookie 注销被中止时不重复撤销', async () => {
    const f = await fixture();
    const sent = vi.fn();
    stubs.logout.mockImplementation((_token, { signal }) => {
      signal.throwIfAborted();
      sent();
      return new Promise((_, reject) => {
        signal.addEventListener('abort', () => reject(signal.reason), {
          once: true,
        });
      });
    });
    const logout = f.auth.logout(false);
    await vi.waitFor(() => expect(sent).toHaveBeenCalledTimes(1));
    const unknown = expect(logout).rejects.toThrow('远端注销结果未确认');
    f.changeExternal();
    await f.auth.syncExternalSession();
    await unknown;
    expect(stubs.logout).toHaveBeenCalledTimes(1);
    expect(f.session.capture().generation).toBe('external');
  }, 5000);

  it('权限主体与登录结果不同则拒绝装配、清除本次登录且不跳转', async () => {
    const f = await fixture();
    const success = vi.fn();
    stubs.login.mockResolvedValueOnce({ accessToken: 'issued', userId: '7' });
    await expect(f.auth.authLogin({}, success)).rejects.toThrow('用户编号');
    expect(stubs.info).toHaveBeenCalledOnce();
    expect(f.session.capture().token).toBeNull();
    expect(f.access.accessCodes).toEqual([]);
    expect(success).not.toHaveBeenCalled();
  });

  it('社交登录复用会话装配和成功回调', async () => {
    const { auth, session } = await fixture();
    stubs.social.mockResolvedValue({
      accessToken: 'social-token',
      userId: user.userId,
    });
    const params = { type: 20, code: 'vendor-code', state: 'state' };
    const success = vi.fn();
    await auth.authSocialLogin(params, success);
    expect(stubs.social).toHaveBeenCalledWith(params);
    expect(success).toHaveBeenCalledOnce();
    expect(session.capture().token).toBe('social-token');
  });
  it('注册用签发的令牌装配用户和权限', async () => {
    const { access, auth, session, users } = await fixture();
    stubs.register.mockResolvedValue({
      accessToken: 'registered-token',
      userId: user.userId,
    });
    const params = {
      username: 'newuser',
      nickname: 'New',
      password: 'Password123',
    };
    await auth.authRegister(params);
    expect(stubs.register).toHaveBeenCalledWith(params);
    expect(stubs.login).not.toHaveBeenCalled();
    expect(session.capture().token).toBe('registered-token');
    expect(users.userInfo).toEqual(user);
    expect(access.accessCodes).toEqual(['read']);
  });
  it('手机号登录使用同一套会话、用户与权限装配流程', async () => {
    const { access, auth, session, users } = await fixture();
    stubs.sms.mockResolvedValue({
      accessToken: 'sms-token',
      userId: user.userId,
    });
    const params = { mobile: '13800001001', code: '8888' };
    await auth.authSmsLogin(params);
    expect(stubs.sms).toHaveBeenCalledWith(params);
    expect(stubs.login).not.toHaveBeenCalled();
    expect(session.capture().token).toBe('sms-token');
    expect(users.userInfo).toEqual(user);
    expect(access.accessCodes).toEqual(['read']);
  });

  it('跨标签页更换会话时清除当前用户和权限，不能沿用旧菜单', async () => {
    const { access, auth, changeExternal, session, users } = await fixture();
    await auth.fetchUserInfo();
    expect(users.userInfo).toEqual(user);
    expect(access.accessCodes).toEqual(['read']);
    expect(auth.requireAccessMenus()).toEqual([]);

    changeExternal();
    expect(session.capture().token).toBe('external-token');
    expect(users.userInfo).toBeNull();
    expect(access.accessCodes).toEqual([]);
    expect(() => auth.requireAccessMenus()).toThrow('尚未获取授权菜单');
  });

  it('会话清理卸载内容，新的权限导航完成后才允许重新挂载', async () => {
    const { router, session, tabs } = await fixture();
    createRouterGuard(router);
    await router.push('/admin');
    expect(tabs.renderRouteView).toBe(true);
    session.replace({ accessToken: 'other-user', userId: user.userId });
    expect(tabs.renderRouteView).toBe(false);
    const pending = Promise.withResolvers<ReturnType<typeof permissionInfo>>();
    stubs.info.mockReturnValue(pending.promise);
    const navigation = router.push('/member');
    await Promise.resolve();
    expect(tabs.renderRouteView).toBe(false);
    pending.resolve(permissionInfo(['member']));
    await navigation;
    expect(tabs.renderRouteView).toBe(true);
    expect(router.hasRoute('admin')).toBe(false);
  });

  it('登录跳转或成功回调期间切换身份，不再显示旧用户欢迎提示', async () => {
    const { auth, session } = await fixture();
    const pending = Promise.withResolvers<void>();
    const onSuccess = vi.fn(() => pending.promise);
    const result = Promise.allSettled([
      auth.authLogin({ username: 'u', password: 'p' }, onSuccess),
    ]);
    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
    session.replace({ accessToken: 'another-user', userId: user.userId });
    pending.resolve();
    expect((await result)[0]).toMatchObject({
      status: 'rejected',
      reason: expect.any(SessionChangedError),
    });
    expect(stubs.notify).not.toHaveBeenCalled();
  });

  it('内存无令牌时退出仍调用退出接口（传 null）并跳转登录页', async () => {
    const { access, auth, router, session } = await fixture({
      initialToken: null,
    });
    const generation = session.capture().generation;
    await auth.logout(false);
    expect(stubs.logout).toHaveBeenCalledExactlyOnceWith(null, {
      signal: expect.any(AbortSignal),
    });
    expect(session.capture().generation).not.toBe(generation);
    expect(session.capture().token).toBeNull();
    expect(access.accessToken).toBeNull();
    expect(router.currentRoute.value.path).toBe('/auth/login');
  });

  it('有令牌时退出携带原令牌调用接口、推进代次清理本地并跳转登录页', async () => {
    const { access, auth, router, session, users } = await fixture({
      initialToken: 'active-token',
    });
    users.setUserInfo(user);
    access.setAccessCodes(['admin']);
    const generation = session.capture().generation;
    await auth.logout(false);
    expect(stubs.logout).toHaveBeenCalledExactlyOnceWith('active-token', {
      signal: expect.any(AbortSignal),
    });
    expect(session.capture().generation).not.toBe(generation);
    expect(session.capture().token).toBeNull();
    expect(users.userInfo).toBeNull();
    expect(access.accessCodes).toEqual([]);
    expect(router.currentRoute.value.path).toBe('/auth/login');
  });

  it('退出开始前发起的续期与旧代次回写在退出后才返回时被丢弃，会话保持为空且停在登录页；退出后新登录合法保留', async () => {
    // 1. 同标签页在途 refresh 在退出完成后才返回：信号取消、结果丢弃、停在登录页
    const pendingRefresh = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    let capturedSignal: AbortSignal | undefined;
    const f1 = await fixture({
      initialToken: 'before-logout-token',
      refresh: (signal) => {
        capturedSignal = signal;
        return pendingRefresh.promise;
      },
    });
    const inFlightRefresh = Promise.allSettled([f1.session.refresh()]);
    await vi.waitFor(() => expect(capturedSignal).toBeDefined());
    await f1.auth.logout(false);
    expect(capturedSignal!.aborted).toBe(true);
    expect(f1.router.currentRoute.value.path).toBe('/auth/login');
    pendingRefresh.resolve({
      accessToken: 'late-refreshed-token',
      userId: user.userId,
    });
    expect((await inFlightRefresh)[0]).toMatchObject({
      status: 'rejected',
      reason: expect.any(SessionChangedError),
    });
    expect(f1.session.capture().token).toBeNull();
    expect(f1.access.accessToken).toBeNull();
    expect(f1.router.currentRoute.value.path).toBe('/auth/login');

    // 2. 退出请求在途期间，外部过期续期把退出前旧代次写回存储：退出优先丢弃旧代次并跳回登录页
    const pendingLogout = Promise.withResolvers<void>();
    stubs.logout.mockReturnValueOnce(pendingLogout.promise);
    const f2 = await fixture({ initialToken: null });
    const beforeGen = f2.session.capture().generation;
    const logoutOp = f2.auth.logout(false);
    await vi.waitFor(() =>
      expect(stubs.logout).toHaveBeenCalledWith(null, {
        signal: expect.any(AbortSignal),
      }),
    );
    f2.writeExternal({
      generation: beforeGen,
      token: 'stale-recovered-token',
    });
    pendingLogout.resolve();
    await logoutOp;
    expect(f2.session.capture().token).toBeNull();
    expect(f2.session.capture().generation).not.toBe(beforeGen);
    expect(f2.router.currentRoute.value.path).toBe('/auth/login');

    // 3. 退出完成后，若外部同步收到退出前旧代次，同样丢弃且不恢复旧会话
    f2.writeExternal({
      generation: beforeGen,
      token: 'stale-after-logout-token',
    });
    await f2.auth.syncExternalSession();
    expect(f2.session.capture().token).toBeNull();
    expect(f2.session.capture().generation).not.toBe(beforeGen);
    expect(f2.router.currentRoute.value.path).toBe('/auth/login');

    // 4. 退出开始之后用户重新登录产生的新代次会话合法保留，不被迟到退出覆盖或踢回登录页
    const slowLogout = Promise.withResolvers<void>();
    stubs.logout.mockReturnValueOnce(slowLogout.promise);
    const f3 = await fixture({ initialToken: 'old-user-token' });
    const slowOp = f3.auth.logout(false);
    await vi.waitFor(() =>
      expect(stubs.logout).toHaveBeenCalledWith('old-user-token', {
        signal: expect.any(AbortSignal),
      }),
    );
    f3.writeExternal({
      generation: 'post-logout-new-login',
      token: 'fresh-login-token',
    });
    slowLogout.resolve();
    await slowOp;
    expect(f3.session.capture()).toEqual({
      userId: user.userId,
      generation: 'post-logout-new-login',
      token: 'fresh-login-token',
    });
    expect(f3.router.currentRoute.value.path).toBe('/home');
  });

  it('退出并发单飞调用一次接口，失败仍清除本地并跳转登录页且不吞错；无令牌再退仍通知后端', async () => {
    const { access, auth, router, session, tabs, users } = await fixture();
    router.addRoute('Root', {
      name: 'secret',
      path: '/secret',
      component: Page,
    });
    users.setUserInfo(user);
    access.setAccessCodes(['admin']);
    access.setIsAccessChecked(true);
    tabs.cachedTabs.add('secret');
    tabs.cachedRoutes.set('secret', {} as never);
    const failure = new Error('退出接口失败');
    stubs.logout.mockRejectedValueOnce(failure);
    const generation = session.capture().generation;
    const operation = auth.logout(false);
    const results = await Promise.allSettled([operation, auth.logout(false)]);
    expect(results).toEqual([
      { status: 'rejected', reason: failure },
      { status: 'rejected', reason: failure },
    ]);
    expect(stubs.logout).toHaveBeenCalledExactlyOnceWith('old-token', {
      signal: expect.any(AbortSignal),
    });
    expect(session.capture().generation).not.toBe(generation);
    expect(access.accessToken).toBeNull();
    expect(access.accessCodes).toEqual([]);
    expect(access.isAccessChecked).toBe(false);
    expect(users.userInfo).toBeNull();
    expect(tabs.cachedTabs.size + tabs.cachedRoutes.size).toBe(0);
    expect(router.hasRoute('secret')).toBe(false);
    expect(router.currentRoute.value.path).toBe('/auth/login');
    await auth.logout(false);
    expect(stubs.logout).toHaveBeenCalledTimes(2);
    expect(stubs.logout).toHaveBeenLastCalledWith(null, {
      signal: expect.any(AbortSignal),
    });
  });

  it('过期重登录保持当前 URL，不执行普通成功回调或欢迎提示', async () => {
    const { access, auth, router, users } = await fixture();
    access.setLoginExpired(true);
    const onSuccess = vi.fn();
    const push = vi.spyOn(router, 'push');
    await auth.authLogin(
      { username: 'u', password: 'p', verification: 'verified' },
      onSuccess,
    );
    expect(stubs.login).toHaveBeenCalledExactlyOnceWith({
      username: 'u',
      password: 'p',
      verification: 'verified',
    });
    expect(access.loginExpired).toBe(false);
    expect(router.currentRoute.value.path).toBe('/home');
    expect(push).not.toHaveBeenCalled();
    expect(onSuccess).not.toHaveBeenCalled();
    expect(stubs.notify).not.toHaveBeenCalled();
    expect(users.userInfo?.userId).toBe('9223372036854775807');
    await auth.authLogin({ username: 'u', password: 'p' }, onSuccess);
    expect(onSuccess).toHaveBeenCalledOnce();
    expect(stubs.notify).toHaveBeenCalledOnce();
  });

  it('登录开始就撤销旧权限，建立令牌后用户资料失败不会留下半登录状态', async () => {
    const { access, auth, router } = await fixture();
    router.addRoute('Root', {
      name: 'secret',
      path: '/secret',
      component: Page,
    });
    const pending = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    stubs.login.mockReturnValue(pending.promise);
    const failure = new Error('用户资料失败');
    stubs.info.mockRejectedValue(failure);
    const operation = auth.authLogin({ username: 'u', password: 'p' });
    const result = Promise.allSettled([operation]);
    expect(router.hasRoute('secret')).toBe(false);
    pending.resolve({ accessToken: 'new', userId: user.userId });
    expect((await result)[0]).toEqual({ status: 'rejected', reason: failure });
    expect(access.accessToken).toBeNull();
    expect(auth.loginLoading).toBe(false);
    expect(stubs.logout).not.toHaveBeenCalled();
  });

  it('守卫在未收到事件但持久代次已经变化时重建权限，不沿用已检查标记', async () => {
    const { access, router, changeExternal, external } = await fixture();
    createRouterGuard(router);
    await router.push('/admin');
    expect(stubs.generate).toHaveBeenCalledOnce();
    expect(access.isAccessChecked).toBe(true);
    stubs.info.mockResolvedValue(permissionInfo(['member']));
    changeExternal();
    await router.push('/member');
    expect(stubs.generate).toHaveBeenCalledTimes(2);
    expect(external).toHaveBeenCalledOnce();
    expect(router.hasRoute('admin')).toBe(false);
    expect(router.resolve('/admin').name).toBe('not-found');
    expect(access.isAccessChecked).toBe(true);
  });

  it('旧代注销未结束时新登录再次注销不会被合并：立即清本地、按代发起第二次撤销并中止旧代 Cookie 请求', async () => {
    const firstPending = Promise.withResolvers<void>();
    const secondPending = Promise.withResolvers<void>();
    stubs.logout
      .mockReturnValueOnce(firstPending.promise)
      .mockReturnValueOnce(secondPending.promise);

    const f = await fixture({ initialToken: 'token-gen-a' });
    const owner = f.session.capture();
    const firstLogout = f.auth.logout(false, owner);
    // 同代重复点击合并为一次。
    const duplicateFirst = f.auth.logout(false, owner);
    await vi.waitFor(() => expect(stubs.logout).toHaveBeenCalledTimes(1));

    // 新代登录后再点击注销：必须是新的一次注销，立即清本地且并发发起自己的撤销。
    f.writeExternal({ generation: 'gen-b', token: 'token-gen-b' });
    await f.auth.syncExternalSession();
    expect(f.session.capture().token).toBe('token-gen-b');

    const secondLogout = f.auth.logout(false);
    // 即使旧注销和本次注销均未返回，本地会话也已立即清空。
    expect(f.session.capture().token).toBeNull();
    expect(f.access.accessToken).toBeNull();
    // 新代重复点击同样合并为这一次，不会发第三次。
    const duplicateSecond = f.auth.logout(false);

    await vi.waitFor(() => expect(stubs.logout).toHaveBeenCalledTimes(2));
    const firstOptions = stubs.logout.mock.calls[0]?.[1] as
      | undefined
      | { signal?: AbortSignal };
    const secondOptions = stubs.logout.mock.calls[1]?.[1] as
      | undefined
      | { signal?: AbortSignal };
    expect(firstOptions?.signal?.aborted).toBe(true);
    expect(secondOptions?.signal?.aborted).toBe(false);

    // 旧注销先完成只能释放旧代自身状态，不影响新代正在进行的注销。
    firstPending.resolve();
    await Promise.all([firstLogout, duplicateFirst]);
    const duplicateSecondAfterFirst = f.auth.logout(false);
    expect(stubs.logout).toHaveBeenCalledTimes(2);

    secondPending.resolve();
    await Promise.all([
      secondLogout,
      duplicateSecond,
      duplicateSecondAfterFirst,
    ]);
    expect(f.session.capture().token).toBeNull();
    expect(stubs.logout).toHaveBeenCalledTimes(2);
    expect(f.router.currentRoute.value.path).toBe('/auth/login');
  });

  it('旧代注销在途期间新登录到达且用户未主动退出时，旧注销完成只释放旧代状态而不影响新登录', async () => {
    const firstPending = Promise.withResolvers<void>();
    stubs.logout.mockReturnValueOnce(firstPending.promise);

    const f = await fixture({ initialToken: 'token-gen-a' });
    const firstLogout = f.auth.logout(false);
    await vi.waitFor(() => expect(stubs.logout).toHaveBeenCalledTimes(1));

    f.writeExternal({ generation: 'gen-b', token: 'token-gen-b' });
    await f.auth.syncExternalSession();

    const firstOptions = stubs.logout.mock.calls[0]?.[1] as
      | undefined
      | { signal?: AbortSignal };
    expect(firstOptions?.signal?.aborted).toBe(true);

    firstPending.resolve();
    await firstLogout;

    expect(f.session.capture()).toEqual({
      userId: user.userId,
      generation: 'gen-b',
      token: 'token-gen-b',
    });
    expect(f.access.accessToken).toBe('token-gen-b');
    expect(f.router.currentRoute.value.path).toBe('/home');

    // 之后主动退出新登录仍可正常发起第二次注销。
    await f.auth.logout(false);
    expect(stubs.logout).toHaveBeenCalledTimes(2);
    expect(f.session.capture().token).toBeNull();
  });
});
