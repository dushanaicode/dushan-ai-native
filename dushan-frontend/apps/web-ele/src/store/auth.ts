import type { UserInfo } from '@vben/types';

import type { MenuNode } from '../router/menu-adapter';

import type { AuthApi } from '#/api/core/auth';

import { ref } from 'vue';
import { useRouter } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';
import { preferences } from '@vben/preferences';
import { useAccessStore, useTabbarStore, useUserStore } from '@vben/stores';

import { ElNotification } from 'element-plus';
import { defineStore } from 'pinia';

import {
  getPermissionInfoApi,
  loginApi,
  logoutApi,
  registerApi,
  smsLoginApi,
  socialLoginApi,
} from '#/api';
import { consumeQrLogin } from '#/api/core/qr-login';
import { isCancellationError } from '#/api/error-feedback';
import { $t } from '#/locales';

import { imPendingKey } from '../services/im/history';
import {
  SessionChangedError,
  type SessionSnapshot,
} from '../services/session/coordinator';
import { getSession } from '../services/session/runtime';

export const useAuthStore = defineStore('auth', () => {
  const accessStore = useAccessStore();
  const userStore = useUserStore();
  const tabbarStore = useTabbarStore();
  const router = useRouter();
  const loginLoading = ref(false);
  // 后端把菜单与身份放在同一响应；守卫在 userInfo 已存在时会跳过 fetchUserInfo，
  // 因此菜单在此按代次持有，由 clearSessionAccess 一并清除。
  const accessMenus = ref<MenuNode[] | undefined>();
  interface PendingLogout {
    clearedGeneration: string;
    controller?: AbortController;
    originGeneration: string;
    promise: Promise<void>;
    superseded: boolean;
  }

  let loginPromise: Promise<{ userInfo: UserInfo }> | undefined;
  const activeLogouts = new Set<PendingLogout>();
  const revokedGenerations = new Set<string>();

  function findActiveLogout(generation: string): PendingLogout | undefined {
    for (const item of activeLogouts) {
      if (
        !item.superseded &&
        (item.originGeneration === generation ||
          item.clearedGeneration === generation)
      ) {
        return item;
      }
    }
    return undefined;
  }

  function supersedeCookieLogouts(except?: PendingLogout) {
    for (const item of activeLogouts) {
      if (item === except) continue;
      item.superseded = true;
      item.controller?.abort();
    }
  }

  function clearSessionAccess() {
    sessionStorage.removeItem(imPendingKey);
    accessMenus.value = undefined;
    tabbarStore.$reset();
    tabbarStore.renderRouteView = false;
    userStore.$reset();
    accessStore.$patch({
      accessCodes: [],
      accessMenus: [],
      accessRoutes: [],
      isAccessChecked: false,
      isLockScreen: false,
      lockScreenPassword: undefined,
      refreshToken: null,
    });
  }

  function authLogin(
    params: AuthApi.LoginParams,
    onSuccess?: () => Promise<void> | void,
    expected?: SessionSnapshot,
  ) {
    return startLogin(() => loginApi(params), onSuccess, expected);
  }

  function authSmsLogin(
    params: AuthApi.SmsLoginParams,
    expected?: SessionSnapshot,
  ) {
    return startLogin(() => smsLoginApi(params), undefined, expected);
  }

  function authQrLogin(ticket: string, expected: SessionSnapshot) {
    return startLogin(() => consumeQrLogin(ticket), undefined, expected);
  }

  function authRegister(
    params: AuthApi.RegisterParams,
    expected?: SessionSnapshot,
  ) {
    return startLogin(() => registerApi(params), undefined, expected);
  }

  function authSocialLogin(
    params: AuthApi.SocialLoginParams,
    onSuccess?: () => Promise<void> | void,
    expected?: SessionSnapshot,
  ) {
    return startLogin(() => socialLoginApi(params), onSuccess, expected);
  }

  function startLogin(
    login: () => Promise<AuthApi.LoginResult>,
    onSuccess?: () => Promise<void> | void,
    expected?: SessionSnapshot,
  ) {
    const before = expected === undefined ? getSession().capture() : expected;
    loginPromise ??= runLogin(before, login, onSuccess).finally(() => {
      loginPromise = undefined;
    });
    return loginPromise;
  }

  async function runLogin(
    before: SessionSnapshot,
    login: () => Promise<AuthApi.LoginResult>,
    onSuccess?: () => Promise<void> | void,
  ) {
    const session = getSession();
    const wasExpired = accessStore.loginExpired;
    let scope = before;
    loginLoading.value = true;
    try {
      scope = await session.withCookieLock(async () => {
        session.assertCurrent(before);
        supersedeCookieLogouts();
        const cleared = await session.replace(null, before);
        session.assertCurrent(cleared);
        scope = cleared;
        const identity = await login();
        return session.replace(identity, cleared);
      });
      session.assertCurrent(scope);
      const userInfo = await fetchUserInfo();
      session.assertCurrent(scope);
      accessStore.setLoginExpired(false);
      if (wasExpired) {
        // URL 保持不变，但权限树已经撤销，需要重新判定当前页面是否可达。
        await router.replace(router.currentRoute.value.fullPath);
      } else {
        await (onSuccess ? onSuccess() : router.push(userInfo.homePath));
      }
      session.assertCurrent(scope);
      if (userStore.userRoles.includes('readonly'))
        ElNotification({
          message: $t('readonlyDemo.entered'),
          type: 'warning',
        });
      else if (!wasExpired && userInfo.realName)
        ElNotification({
          message: `${$t('authentication.loginSuccessDesc')}:${userInfo.realName}`,
          title: $t('authentication.loginSuccess'),
          type: 'success',
        });
      return { userInfo };
    } catch (error) {
      if (scope !== before) {
        if (session.capture().generation !== scope.generation) {
          if (scope.token === null) {
            throw error instanceof SessionChangedError
              ? error
              : new SessionChangedError();
          }
        } else if (scope.token !== null) {
          try {
            await session.replace(null, scope);
          } catch (replaceError) {
            if (!(replaceError instanceof SessionChangedError)) {
              throw replaceError;
            }
          }
        }
      }
      throw error;
    } finally {
      loginLoading.value = false;
    }
  }

  function logout(redirect = true, expected?: SessionSnapshot) {
    const session = getSession();
    // 重复确认可能在本地已清空后到达，仍归属同一次注销。
    const owner = expected === undefined ? session.capture() : expected;
    const existing = findActiveLogout(owner.generation);
    if (existing !== undefined) return existing.promise;
    const before = session.assertCurrent(owner);

    supersedeCookieLogouts();
    revokedGenerations.add(before.generation);
    const commit = session.replace(null, before);
    let scope = session.capture();

    const entry: PendingLogout = {
      clearedGeneration: scope.generation,
      originGeneration: before.generation,
      promise: Promise.resolve(),
      superseded: scope.token !== null,
    };

    entry.promise = (async () => {
      try {
        try {
          await commit;
        } catch (commitError) {
          if (!(commitError instanceof SessionChangedError)) {
            throw commitError;
          }
          entry.superseded = true;
        }

        await session.withCookieLock(async () => {
          if (
            entry.superseded ||
            session.capture().generation !== scope.generation
          ) {
            entry.superseded = true;
            if (before.token === null) throw new Error('远端注销结果未确认');
            await logoutApi(before.token, {
              includeRefreshCookie: false,
              signal: new AbortController().signal,
            });
          } else {
            entry.controller = new AbortController();
            await logoutApi(before.token, { signal: entry.controller.signal });
          }
        });
      } catch (error) {
        if (isCancellationError(error)) throw new Error('远端注销结果未确认');
        throw error;
      } finally {
        activeLogouts.delete(entry);
        if (!entry.superseded) {
          let current = session.capture();
          if (current.generation === before.generation) {
            try {
              scope = await session.replace(null, current);
            } catch (replaceError) {
              if (!(replaceError instanceof SessionChangedError)) {
                throw replaceError;
              }
            }
            current = session.capture();
          }
          if (current.generation === scope.generation) {
            accessStore.setLoginExpired(false);
            await redirectToLogin(redirect);
          }
        }
      }
    })();

    activeLogouts.add(entry);
    return entry.promise;
  }

  async function redirectToLogin(redirect = true) {
    await router.replace({
      path: LOGIN_PATH,
      query:
        redirect && router.currentRoute.value.path !== LOGIN_PATH
          ? { redirect: encodeURIComponent(router.currentRoute.value.fullPath) }
          : {},
    });
  }

  async function expireSession() {
    const modal =
      preferences.app.loginExpiredMode === 'modal' &&
      router.currentRoute.value.matched.some((route) => route.name === 'Root');
    accessStore.setLoginExpired(modal);
    if (!modal) await redirectToLogin();
  }

  async function syncExternalSession() {
    const session = getSession();
    let scope = session.capture();
    if (revokedGenerations.has(scope.generation)) {
      try {
        const cleared = await session.replace(null, scope);
        session.assertCurrent(cleared);
        accessStore.setLoginExpired(false);
        await redirectToLogin(false);
        return;
      } catch (error) {
        if (!(error instanceof SessionChangedError)) throw error;
        scope = session.capture();
      }
    }
    if (scope.token !== null) {
      supersedeCookieLogouts();
    }
    accessStore.setLoginExpired(false);
    await (scope.token === null
      ? redirectToLogin()
      : router.replace(router.currentRoute.value.fullPath));
  }

  async function refreshAccess() {
    const session = getSession();
    const current = session.capture();
    if (current.token === null || current.userId === null)
      throw new SessionChangedError();
    const updated = await session.replace(
      { accessToken: current.token, userId: current.userId },
      current,
    );
    session.assertCurrent(updated);
    await router.replace(router.currentRoute.value.fullPath);
  }

  async function fetchUserInfo() {
    const scope = getSession().capture();
    const info = await getPermissionInfoApi();
    getSession().assertCurrent(scope);
    if (info.user.userId !== scope.userId) {
      await getSession().expire(scope);
      throw new Error('权限用户编号与登录会话不一致');
    }
    accessMenus.value = info.menus;
    accessStore.setAccessCodes(info.permissions);
    userStore.setUserInfo(info.user);
    return info.user;
  }

  /** 供 generateAccess 取用本代次的授权菜单；缺失说明装配顺序被破坏，直接失败。 */
  function requireAccessMenus() {
    if (accessMenus.value === undefined)
      throw new Error('尚未获取授权菜单，无法生成路由');
    return accessMenus.value;
  }

  function $reset() {
    loginLoading.value = false;
    revokedGenerations.clear();
    supersedeCookieLogouts();
    activeLogouts.clear();
  }

  return {
    $reset,
    authLogin,
    authQrLogin,
    authRegister,
    authSocialLogin,
    authSmsLogin,
    clearSessionAccess,
    expireSession,
    fetchUserInfo,
    loginLoading,
    logout,
    refreshAccess,
    requireAccessMenus,
    syncExternalSession,
  };
});
