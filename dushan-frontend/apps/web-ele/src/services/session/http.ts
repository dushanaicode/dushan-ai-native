import type { RequestClient, RequestClientConfig } from '@vben/request';

import type { NativeRequestConfig } from '../../api/response';
import type { SessionCoordinator, SessionSnapshot } from './coordinator';

import {
  isAuthenticationFailure,
  isExpiredCredentialFailure,
  nativeResponseInterceptor,
} from '../../api/response';
import { SessionChangedError } from './coordinator';

export function configureSessionRequests(
  client: RequestClient,
  getSession: () => SessionCoordinator,
  refreshEnabled: () => boolean,
) {
  const rawRequest = client.request;
  client.request = <T>(url: string, config: RequestClientConfig) => {
    const settings: NativeRequestConfig = { ...config };
    if (settings.__session === undefined) {
      try {
        settings.__session = getSession().capture();
      } catch (error) {
        return Promise.reject(error);
      }
    }
    return rawRequest<T>(url, settings);
  };

  client.addRequestInterceptor({
    fulfilled(config) {
      const session = getSession();
      const settings = config as NativeRequestConfig & typeof config;
      const pinned = settings.__session;
      if (pinned === undefined || pinned.token === null) {
        throw new SessionChangedError();
      }
      const current = session.assertCurrent(pinned);
      if (current.token === null) {
        throw new SessionChangedError();
      }
      settings.__session = current;
      config.headers.Authorization = `Bearer ${current.token}`;
      return config;
    },
  });

  const native = nativeResponseInterceptor();
  client.addResponseInterceptor({
    rejected(error) {
      const context = (error.config as NativeRequestConfig | undefined)
        ?.__session;
      if (context) getSession().assertCurrent(context);
      return native.rejected(error);
    },
    async fulfilled(response) {
      const context = (response.config as NativeRequestConfig).__session;
      if (context === undefined) throw new SessionChangedError();
      const session = getSession();
      session.assertCurrent(context);
      let value;
      try {
        value = await native.fulfilled(response);
      } catch (error) {
        session.assertCurrent(context);
        throw error;
      }
      session.assertCurrent(context);
      return value;
    },
  });
  client.addResponseInterceptor({
    async rejected(error) {
      const config = error.config as NativeRequestConfig | undefined;
      const session = getSession();
      if (config?.__session) session.assertCurrent(config.__session);
      if (!isAuthenticationFailure(error)) throw error;
      if (config === undefined || config.__session === undefined) {
        throw new SessionChangedError();
      }
      const settings = config as NativeRequestConfig & {
        __session: SessionSnapshot;
        url: string;
      };
      if (!refreshEnabled() || settings.__isRetryRequest) {
        await session.expire(settings.__session);
        throw error;
      }
      settings.__isRetryRequest = true;
      const token = await session.refresh(settings.__session);
      session.assertCurrent(settings.__session);
      const replay =
        settings.allowAuthReplay ??
        (isExpiredCredentialFailure(error) ||
          ['get', 'head', 'options'].includes(settings.method as string));
      if (!replay) throw error;
      settings.headers = {
        ...settings.headers,
        Authorization: `Bearer ${token}`,
      };
      return client.request(settings.url, settings);
    },
  });
}

const authEndpoints = new Set([
  '/system/auth/login',
  '/system/auth/logout',
  '/system/auth/refresh-token',
]);

function isStreamAuthenticationFailure(url: string, error: unknown): boolean {
  if (authEndpoints.has(url)) return false;
  if (isAuthenticationFailure(error)) return true;
  return (
    error instanceof Error && (error as { status?: unknown }).status === 401
  );
}

export function configureSessionStreaming(
  client: RequestClient,
  getSession: () => SessionCoordinator,
  refreshEnabled: () => boolean,
) {
  const request = client.requestSSE;
  client.requestSSE = async (url, data, options) => {
    const session = getSession();
    const explicitSession = (
      options?.requestConfig as Partial<NativeRequestConfig> | undefined
    )?.__session;
    const context =
      explicitSession === undefined ? session.capture() : explicitSession;
    if (context.token === null) {
      throw new SessionChangedError();
    }
    const controller = new AbortController();
    const unsubscribe = session.subscribe((next) => {
      if (next.generation !== context.generation) controller.abort();
    });
    const signal = AbortSignal.any([
      session.signal,
      controller.signal,
      ...(options?.signal ? [options.signal] : []),
    ]);
    let delivered = false;
    const attempt = () =>
      request(url, data, {
        ...options,
        requestConfig: {
          ...options?.requestConfig,
          __session: context,
        } as Partial<NativeRequestConfig>,
        signal,
        onEnd() {
          delivered = true;
          session.assertCurrent(context);
          options?.onEnd?.();
        },
        onMessage(chunk) {
          delivered = true;
          session.assertCurrent(context);
          options?.onMessage?.(chunk);
        },
        async onResponse(response) {
          delivered = true;
          session.assertCurrent(context);
          await options?.onResponse?.(response);
          session.assertCurrent(context);
        },
      });
    try {
      try {
        return await attempt();
      } catch (error) {
        // 仅允许在进入交付前且错误源自认证拒绝时刷新一次；
        // 已开始交付（onResponse/onMessage/onEnd）或非认证来源一律原样上抛，禁止二次执行。
        if (
          delivered ||
          !refreshEnabled() ||
          !isStreamAuthenticationFailure(url, error)
        ) {
          throw error;
        }
        session.assertCurrent(context);
        await session.refresh(context);
        session.assertCurrent(context);
        const method = (
          options && typeof options.method === 'string' ? options.method : 'GET'
        ).toLowerCase();
        const explicitReplay =
          options === undefined
            ? undefined
            : (options as { allowAuthReplay?: boolean }).allowAuthReplay;
        const replay =
          explicitReplay !== undefined
            ? explicitReplay
            : isExpiredCredentialFailure(error) ||
              ['get', 'head', 'options'].includes(method);
        if (!replay) throw error;
        return await attempt();
      }
    } finally {
      unsubscribe();
    }
  };
}
