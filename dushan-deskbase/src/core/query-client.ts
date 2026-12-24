import {
  MutationCache,
  QueryCache,
  QueryClient,
  type QueryClientConfig,
} from "@tanstack/react-query";
import { authKey } from "@/core/auth";
import { serverLogoutKey, serverSessionKey } from "@/core/server-session";

const authErrors = new Set([
  "app.permission.denied",
  "account.auth.required",
  "account.session.locked",
  "account.session.expired",
  "account.auth.init_required",
  "account.auth.confirm_required",
]);

const serverSessionErrors = new Set([
  "backend.auth.session_expired",
  "backend.auth.origin_denied",
  "backend.auth.user_disabled",
]);

const shutdownSuspendedClients = new WeakSet<QueryClient>();

export function isQueriesSuspendedForShutdown(client: QueryClient): boolean {
  return shutdownSuspendedClients.has(client);
}

export function suspendQueriesForShutdown(client: QueryClient): () => void {
  shutdownSuspendedClients.add(client);
  return () => {
    shutdownSuspendedClients.delete(client);
  };
}

export function createQueryClient(options: QueryClientConfig = {}) {
  function onError(error: unknown, logout: boolean) {
    if (
      typeof error === "object" &&
      error !== null &&
      "code" in error &&
      typeof error.code === "string"
    ) {
      if (authErrors.has(error.code)) {
        void client.invalidateQueries({ queryKey: authKey });
      }
      if (!logout && serverSessionErrors.has(error.code)) {
        void client.invalidateQueries({ queryKey: serverSessionKey });
      }
    }
  }
  const client = new QueryClient({
    ...options,
    defaultOptions: {
      ...options.defaultOptions,
      queries: {
        retry: false,
        networkMode: "always",
        ...options.defaultOptions?.queries,
      },
      mutations: {
        networkMode: "always",
        ...options.defaultOptions?.mutations,
      },
    },
    queryCache: new QueryCache({ onError: (error) => onError(error, false) }),
    mutationCache: new MutationCache({
      // 退出按发起代次刷新，旧命令的失效错误不能刷新新会话。
      onError: (error, _variables, _context, mutation) =>
        onError(error, mutation.options.mutationKey === serverLogoutKey),
    }),
  });
  return client;
}
