import type { SessionSnapshot } from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';

import { RequestClient } from '@vben/request';

import { nativeResponseInterceptor } from '../../dushan-frontend/apps/web-ele/src/api/response';
import { SessionCoordinator } from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import { configureSessionRequests } from '../../dushan-frontend/apps/web-ele/src/services/session/http';
import { decodeLoginResult } from '../../dushan-frontend/apps/web-ele/src/services/session/identity';

export { decodeLoginResult };

export function createClient(login: unknown) {
  const { accessToken: token, userId } = decodeLoginResult(login, '登录');
  const client = new RequestClient({
    baseURL: '/admin-api',
    responseReturn: 'data',
  });
  const auth = new RequestClient({
    baseURL: '/admin-api',
    responseReturn: 'data',
  });
  auth.addResponseInterceptor(nativeResponseInterceptor());
  let current: SessionSnapshot = { generation: 'page', token, userId };
  const session = new SessionCoordinator({
    expire: async () => {},
    lock: (run) => run(),
    read: () => current,
    refresh: async (signal, accessToken) => {
      const result = await auth.post<unknown>(
        '/system/auth/refresh-token',
        null,
        {
          headers: { Authorization: `Bearer ${accessToken}` },
          signal,
        },
      );
      return decodeLoginResult(result, '刷新');
    },
    subscribe: () => () => {},
    write: (snapshot) => {
      current = snapshot;
    },
  });
  configureSessionRequests(
    client,
    () => session,
    () => true,
  );
  return client;
}
