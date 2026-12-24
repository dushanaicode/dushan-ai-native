import type { Router, RouteRecordRaw } from 'vue-router';

import type {
  SessionCoordinator,
  SessionSnapshot,
} from '../services/session/coordinator';

import { $t } from '@vben/locales';
import { cloneDeep } from '@vben/utils';

import { ElMessageBox } from 'element-plus';

import {
  isCancellationError,
  notifyError,
  readErrorMessage,
} from '../api/error-feedback';
import { imPendingKey, ownsPendingMessages } from '../services/im/history';
import { SessionChangedError } from '../services/session/coordinator';

export function reportNavigationFailure() {
  // 路由错误可能携带请求凭据；不把原错误写入控制台。
  console.error('页面导航失败，请检查界面中的请求提示');
}

export interface ExternalSessionSyncFailureOptions {
  error: unknown;
  isStale: () => boolean;
  onRelogin: () => Promise<unknown> | void;
  onRetry: () => Promise<unknown> | void;
}

let externalSyncDialogOpen = false;
let queuedExternalSyncFailure: ExternalSessionSyncFailureOptions | undefined;

/** 外部标签页切换会话后同步路由/权限失败时，在导航边界提供重试或重新登录入口。 */
export async function handleExternalSessionSyncFailure(
  options: ExternalSessionSyncFailureOptions,
): Promise<void> {
  if (
    options.error instanceof SessionChangedError ||
    isCancellationError(options.error) ||
    options.isStale()
  ) {
    return;
  }
  reportNavigationFailure();
  if (externalSyncDialogOpen) {
    queuedExternalSyncFailure = options;
    return;
  }
  let current: ExternalSessionSyncFailureOptions | undefined = options;
  while (current) {
    const active = current;
    current = undefined;
    if (active.isStale()) {
      const queued = queuedExternalSyncFailure;
      queuedExternalSyncFailure = undefined;
      if (queued && !queued.isStale()) {
        current = queued;
      }
      continue;
    }
    externalSyncDialogOpen = true;
    const message = readErrorMessage(
      active.error,
      $t('authentication.loginAgainSubTitle'),
    );
    let action: 'relogin' | 'retry';
    try {
      await ElMessageBox.confirm(
        message,
        $t('authentication.loginAgainTitle'),
        {
          cancelButtonText: $t('authentication.loginAgainTitle'),
          confirmButtonText: $t('qrLogin.retry'),
          distinguishCancelAndClose: true,
          type: 'error',
        },
      );
      action = 'retry';
    } catch (dialogError) {
      if (dialogError !== 'cancel' && dialogError !== 'close') {
        queuedExternalSyncFailure = undefined;
        throw dialogError;
      }
      action = 'relogin';
    } finally {
      externalSyncDialogOpen = false;
    }
    const queued = queuedExternalSyncFailure;
    queuedExternalSyncFailure = undefined;
    if (active.isStale()) {
      if (queued && !queued.isStale()) {
        current = queued;
      }
      continue;
    }
    if (action === 'retry') {
      await active.onRetry();
      return;
    }
    try {
      await active.onRelogin();
    } catch (error) {
      if (error instanceof SessionChangedError) return;
      reportNavigationFailure();
      notifyError(error, $t('authentication.loginAgainSubTitle'));
    }
    return;
  }
}

/** 构造外部会话变化同步处理器，保证失败弹窗过时失效，且重新登录先清会话再跳登录页。 */
export function createExternalSessionSyncHandler(options: {
  loginPath: string;
  router: Router;
  session: SessionCoordinator;
  sync: () => Promise<unknown>;
}) {
  let syncVersion = 0;
  let syncPending = false;

  return (snapshot: SessionSnapshot) => {
    const version = ++syncVersion;
    syncPending = true;
    const expectedGeneration = snapshot.generation;
    const isStale = () =>
      !syncPending ||
      version !== syncVersion ||
      options.session.capture().generation !== expectedGeneration;

    const runSync = async (): Promise<void> => {
      if (isStale()) return;
      try {
        await options.sync();
        if (
          version === syncVersion &&
          options.session.capture().generation === expectedGeneration
        ) {
          syncPending = false;
        }
      } catch (error: unknown) {
        await handleExternalSessionSyncFailure({
          error,
          isStale,
          onRelogin: async () => {
            const cleared = await options.session.replace(null, snapshot);
            options.session.assertCurrent(cleared);
            await options.router.replace(options.loginPath);
          },
          onRetry: runSync,
        });
      }
    };

    return runSync().catch((error: unknown) => {
      notifyError(error, $t('authentication.loginAgainSubTitle'));
    });
  };
}

/** 计算动态页标题；Vue Router 保证路由对象携带 meta，缺失时立即报路由结构错误。 */
export function resolveDynamicPageTitle(
  route: { meta: unknown },
  translate: (key: string) => string,
  appName: string,
): string {
  if (
    typeof route.meta !== 'object' ||
    route.meta === null ||
    Array.isArray(route.meta)
  ) {
    throw new TypeError('路由元信息缺失');
  }
  const { title } = route.meta as { title?: unknown };
  if (title !== undefined && typeof title !== 'string') {
    throw new TypeError('路由标题元信息必须是字符串');
  }
  return (title ? `${translate(title)} - ` : '') + appName;
}

export function restoreBaseRoutes(router: Router, routes: RouteRecordRaw[]) {
  router.clearRoutes();
  for (const route of cloneDeep(routes)) router.addRoute(route);
}

export function scopedRouter(
  router: Router,
  assertCurrent: () => void,
): Router {
  return {
    ...router,
    getRoutes() {
      assertCurrent();
      return router.getRoutes();
    },
  };
}

export function installSessionAccess(options: {
  clear: () => void;
  onExternalChange: (snapshot: SessionSnapshot) => void;
  router: Router;
  routes: RouteRecordRaw[];
  session: SessionCoordinator;
}) {
  // 首页也可能接收整页导航，不能等到再次打开 IM 才清理前一会话的原文。
  const pending = sessionStorage.getItem(imPendingKey);
  if (
    pending !== null &&
    !ownsPendingMessages(pending, options.session.capture())
  )
    sessionStorage.removeItem(imPendingKey);

  return options.session.subscribe((next, previous, source) => {
    if (next.generation === previous.generation) return;
    restoreBaseRoutes(options.router, options.routes);
    options.clear();
    if (source === 'external') options.onExternalChange(next);
  });
}

export function readRedirect(value: unknown, defaultPath: string) {
  if (value === undefined || value === null) return defaultPath;
  if (typeof value !== 'string') throw new TypeError('跳转地址必须是字符串');
  const path = decodeURIComponent(value);
  if (!path.startsWith('/') || path.startsWith('//') || path.includes('\\'))
    throw new TypeError('只允许应用内跳转');
  return path;
}
