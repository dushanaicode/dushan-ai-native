import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { toast } from "@/kit";
import { serverLogout, serverSessionStatus } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ServerLogoutInput } from "@/lib/generated/ServerLogoutInput";
import type { ServerLogoutResult } from "@/lib/generated/ServerLogoutResult";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";

export const serverSessionKey = ["server", "session"] as const;
export const serverLogoutKey = ["server", "logout"] as const;

const AVATAR_DATA_URL_PATTERN =
  /^data:image\/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$/i;

export function safeAvatarDataUrl(
  value: string | null | undefined,
): string | null {
  if (!value) return null;
  const trimmed = value.trim();
  return AVATAR_DATA_URL_PATTERN.test(trimmed) ? trimmed : null;
}

const sessionGenerations = new WeakMap<QueryClient, number>();

function getSessionGeneration(client: QueryClient): number {
  const current = sessionGenerations.get(client);
  return current === undefined ? 0 : current;
}

function bumpSessionGeneration(client: QueryClient): number {
  const next = getSessionGeneration(client) + 1;
  sessionGenerations.set(client, next);
  return next;
}

export function readSessionId(
  status: ServerSessionStatus | undefined,
): string | null {
  if (status === undefined) return null;
  if (status.state !== "connected" || status.session === null) {
    return null;
  }
  const sessionId = status.session.sessionId.trim();
  return sessionId ? sessionId : null;
}

function cachedSessionId(client: QueryClient): string | null {
  return readSessionId(
    client.getQueryData<ServerSessionStatus>(serverSessionKey),
  );
}

export function activeServerSessionId(client: QueryClient): string | null {
  const sessionId = cachedSessionId(client);
  const exiting = client.isMutating({
    mutationKey: serverLogoutKey,
    predicate: (mutation) => mutation.state.context === sessionId,
  });
  return exiting > 0 ? null : sessionId;
}

export function isCurrentServerSession(
  client: QueryClient,
  sessionId: string,
): boolean {
  return activeServerSessionId(client) === sessionId;
}

export function useServerSession(enabled = true) {
  const client = useQueryClient();
  return useQuery<ServerSessionStatus, IpcError>({
    queryKey: serverSessionKey,
    queryFn: async ({ signal }) => {
      for (;;) {
        const generation = getSessionGeneration(client);
        const status = await serverSessionStatus();
        if (signal.aborted || getSessionGeneration(client) === generation) {
          return status;
        }
      }
    },
    enabled,
    networkMode: "always",
    retry: false,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
  });
}

export async function refreshServerSession(client: QueryClient) {
  bumpSessionGeneration(client);
  await client.cancelQueries({ queryKey: serverSessionKey });
  await client.invalidateQueries({ queryKey: serverSessionKey });
}

export function useServerLogout() {
  const client = useQueryClient();
  return useMutation<
    ServerLogoutResult,
    IpcError,
    ServerLogoutInput,
    string | null
  >({
    mutationKey: serverLogoutKey,
    onMutate: ({ sessionId }) => {
      const current = cachedSessionId(client);
      const target = sessionId === undefined ? current : sessionId;
      if (target === current) {
        void client.cancelQueries({
          predicate: ({ queryKey: [scope, item] }) =>
            scope === "inbox" ||
            scope === "announcement" ||
            scope === "profile" ||
            (scope === "server" && item === "session"),
        });
      }
      return target;
    },
    mutationFn: (input) => serverLogout(input),
    networkMode: "always",
    onSettled: (_, error, _input, target) => {
      if (error !== null && error.code === "backend.auth.session_expired")
        return;
      if (cachedSessionId(client) === target)
        return refreshServerSession(client);
    },
    gcTime: 0,
  });
}

export function notifyServerLogoutResult(
  result: ServerLogoutResult,
  t: (key: string) => string,
) {
  if (result === "remoteConfirmed") {
    toast.success(t("server.logout.confirmed"));
    return;
  }
  if (result === "remoteUnconfirmed") {
    toast.warning(t("server.logout.unconfirmed"));
    return;
  }
  throw new Error(`Unexpected server logout result: ${String(result)}`);
}
