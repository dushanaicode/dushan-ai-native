import type { SessionCoordinator } from '#/services/session/coordinator';

import { locks as webLocks } from 'node:worker_threads';

import { createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { initStores } from '@vben/stores';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { refreshTokenApi } from '#/api/core/auth';
import { updateMemberUserPoint } from '#/api/member/user';
import {
  anonymousClient,
  authenticationClient,
  requestClient,
} from '#/api/request';
import { setupSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store/auth';

const holder = vi.hoisted(() => ({
  activeSession: undefined as unknown as SessionCoordinator,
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
        enableRefreshToken: true,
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
    getSession: () => holder.activeSession,
  };
});
vi.mock('element-plus', () => ({
  ElMessage: { error: vi.fn(), warning: vi.fn() },
  ElNotification: vi.fn(),
}));

function jsonResponse(config: any, code: number, data: unknown) {
  return {
    config,
    data: { code, data, error: null, message: code === 0 ? '' : '认证失败' },
    headers: { 'content-type': 'application/json' },
    status: 200,
    statusText: 'OK',
  };
}

const cleanups: Array<() => void> = [];
let sequence = 0;
function uniqueId(prefix: string) {
  sequence += 1;
  return `${prefix}-${sequence}`;
}

async function bootNamespace(namespace: string) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { render: () => null } },
      { path: '/home', component: { render: () => null } },
      { path: '/auth/login', name: 'Login', component: { render: () => null } },
    ],
  });
  await router.push('/');
  await router.isReady();
  const app = createApp({ render: () => null });
  app.use(router);
  await initStores(app, { namespace });
  const session = setupSession({
    expire: async () => {},
    namespace,
    refresh: refreshTokenApi,
  });
  await session.ready;
  holder.activeSession = session;
  const auth = app.runWithContext(() => useAuthStore());
  cleanups.push(() => {
    session.dispose();
    router.options.history.destroy();
  });
  return {
    auth,
    session,
    async run<T>(fn: () => Promise<T> | T): Promise<T> {
      const previous = holder.activeSession;
      holder.activeSession = session;
      try {
        return await fn();
      } finally {
        holder.activeSession = previous;
      }
    },
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  vi.stubGlobal('navigator', { locks: webLocks });
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0).reverse()) cleanup();
  anonymousClient.instance.defaults.adapter = undefined;
  authenticationClient.instance.defaults.adapter = undefined;
  requestClient.instance.defaults.adapter = undefined;
  vi.unstubAllGlobals();
});

describe('跨命名空间共用刷新 Cookie 的会话族隔离', () => {
  it.each(['shared', 'secondLogin', 'differentUser', 'sameSession'] as const)(
    '积分写请求在 %s 模式下严格按原会话族判定续期与重放',
    async (mode) => {
      const firstNs = uniqueId(`ns-a-${mode}`);
      const secondNs = mode === 'shared' ? firstNs : uniqueId(`ns-b-${mode}`);
      const secondUserId = mode === 'differentUser' ? '8' : '7';

      // 模拟同源单 Cookie 罐与按会话族核对的管理端刷新后端。
      let sharedCookieFamily = '';
      let sharedCookieSecret = '';
      const accessByToken = new Map<
        string,
        { familyId: string; userId: string }
      >();
      const refreshState = new Map<
        string,
        { consumed: boolean; familyId: string; revoked: boolean; userId: string }
      >();
      const refreshHeaders: Array<string | undefined> = [];
      const pointPuts: Array<{ auth: string; bizId: string; rawData: string }> =
        [];

      anonymousClient.instance.defaults.adapter = async (config) => {
        if (config.url === '/system/auth/login') {
          const payload = JSON.parse(String(config.data)) as {
            username: string;
          };
          const userId = payload.username === 'peer' ? secondUserId : '7';
          const familyId = uniqueId('fam');
          const accessToken = uniqueId('at');
          const refreshToken = uniqueId('rt');
          accessByToken.set(accessToken, { familyId, userId });
          refreshState.set(refreshToken, {
            consumed: false,
            familyId,
            revoked: false,
            userId,
          });
          sharedCookieFamily = familyId;
          sharedCookieSecret = refreshToken;
          return jsonResponse(config, 0, { accessToken, userId });
        }
        throw new Error(`unexpected anonymous ${config.url}`);
      };

      authenticationClient.instance.defaults.adapter = async (config) => {
        if (config.url === '/system/auth/refresh-token') {
          const authHeader = config.headers.Authorization as string | undefined;
          refreshHeaders.push(authHeader);
          if (!authHeader || !authHeader.startsWith('Bearer ')) {
            return jsonResponse(config, 1_004_001, '缺少访问凭据');
          }
          const rawAccess = authHeader.slice('Bearer '.length);
          const accessRecord = accessByToken.get(rawAccess);
          const refreshRecord = refreshState.get(sharedCookieSecret);
          if (
            !accessRecord ||
            !refreshRecord ||
            accessRecord.familyId !== refreshRecord.familyId ||
            accessRecord.userId !== refreshRecord.userId
          ) {
            return jsonResponse(config, 1_004_002, '访问会话与刷新 Cookie 不属于同一会话族');
          }
          if (refreshRecord.consumed || refreshRecord.revoked) {
            refreshRecord.revoked = true;
            return jsonResponse(config, 1_004_004, '登录态已撤销');
          }
          refreshRecord.consumed = true;
          const rotatedAccess = uniqueId('rotated-at');
          const rotatedRefresh = uniqueId('rotated-rt');
          accessByToken.set(rotatedAccess, {
            familyId: refreshRecord.familyId,
            userId: refreshRecord.userId,
          });
          refreshState.set(rotatedRefresh, {
            consumed: false,
            familyId: refreshRecord.familyId,
            revoked: false,
            userId: refreshRecord.userId,
          });
          sharedCookieFamily = refreshRecord.familyId;
          sharedCookieSecret = rotatedRefresh;
          return jsonResponse(config, 0, {
            accessToken: rotatedAccess,
            userId: refreshRecord.userId,
          });
        }
        throw new Error(`unexpected auth ${config.url}`);
      };

      requestClient.instance.defaults.adapter = async (config) => {
        if (config.url === '/system/auth/get-permission-info') {
          const id = holder.activeSession.capture().userId;
          return jsonResponse(config, 0, {
            menus: [],
            permissions: ['read'],
            roles: ['admin'],
            user: { avatar: '', id, nickname: `用户${id}`, username: `u${id}` },
          });
        }
        if (config.url === '/member/user/update-point') {
          const rawData = String(config.data);
          const parsed = JSON.parse(rawData) as { bizId: string };
          pointPuts.push({
            auth: String(config.headers.Authorization),
            bizId: parsed.bizId,
            rawData,
          });
          return jsonResponse(
            config,
            pointPuts.length === 1 ? 1_004_003 : 0,
            pointPuts.length === 1 ? null : true,
          );
        }
        throw new Error(`unexpected protected ${config.url}`);
      };

      const original = await bootNamespace(firstNs);
      const peer = await bootNamespace(secondNs);

      await original.run(() =>
        original.auth.authLogin({ username: 'first', password: 'Password123!' }),
      );
      const owner = original.session.capture();
      const firstCookieBeforePeer = sharedCookieSecret;

      if (mode !== 'sameSession') {
        await peer.run(() =>
          peer.auth.authLogin({ username: 'peer', password: 'Password123!' }),
        );
      }
      const peerSnapshot = peer.session.capture();
      const peerCookieBeforeWrite = sharedCookieSecret;
      const peerFamilyBeforeWrite = sharedCookieFamily;

      const bizId = uniqueId('adj');
      const [outcome] = await original.run(() =>
        Promise.allSettled([
          updateMemberUserPoint(
            { bizId, id: '29', changePoint: 1 },
            { __session: owner },
          ),
        ]),
      );

      if (mode === 'shared') {
        expect(outcome.status).toBe('rejected');
        expect(pointPuts).toHaveLength(0);
        expect(refreshHeaders).toHaveLength(0);
        expect(peer.session.capture()).toEqual(peerSnapshot);
        return;
      }

      if (mode === 'sameSession') {
        expect(outcome).toEqual({ status: 'fulfilled', value: true });
        expect(pointPuts).toHaveLength(2);
        expect(pointPuts[1]!.rawData).toBe(pointPuts[0]!.rawData);
        expect(pointPuts[0]!.bizId).toBe(bizId);
        expect(refreshHeaders).toEqual([`Bearer ${owner.token}`]);
        expect(pointPuts[1]!.auth).toBe(
          `Bearer ${original.session.capture().token}`,
        );
        expect(original.session.capture().generation).toBe(owner.generation);
        expect(sharedCookieSecret).not.toBe(firstCookieBeforePeer);
        return;
      }

      // secondLogin（同人异命名空间）与 differentUser（异人异命名空间）：
      // 刷新必须携带原访问令牌并被后端同族校验拒绝，绝不重放旧写请求，
      // 原命名空间失效，且另一命名空间的刷新 Cookie 与会话完全不受影响。
      expect(outcome.status).toBe('rejected');
      expect(pointPuts).toHaveLength(1);
      expect(refreshHeaders).toEqual([`Bearer ${owner.token}`]);
      expect(original.session.capture().token).toBeNull();
      expect(original.session.capture().generation).not.toBe(owner.generation);
      expect(sharedCookieSecret).toBe(peerCookieBeforeWrite);
      expect(sharedCookieFamily).toBe(peerFamilyBeforeWrite);
      expect(refreshState.get(peerCookieBeforeWrite)).toMatchObject({
        consumed: false,
        revoked: false,
      });

      // 验证另一命名空间的新会话仍可正常续期
      const rotatedPeerToken = await peer.run(() =>
        peer.session.refresh(peerSnapshot),
      );
      expect(rotatedPeerToken).not.toBe(peerSnapshot.token);
      expect(peer.session.capture().token).toBe(rotatedPeerToken);
    },
  );
});
