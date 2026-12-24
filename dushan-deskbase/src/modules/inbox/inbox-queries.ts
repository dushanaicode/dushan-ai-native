import {
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEnabledModules } from "@/core/enabled-modules";
import {
  activeServerSessionId,
  isCurrentServerSession,
  readSessionId,
  useServerSession,
} from "@/core/server-session";
import {
  inboxGet,
  inboxList,
  inboxMarkAllRead,
  inboxMarkRead,
  inboxUnreadCount,
} from "@/lib/generated/commands";
import type { InboxListInput } from "@/lib/generated/InboxListInput";
import type { InboxMarkAllReadInput } from "@/lib/generated/InboxMarkAllReadInput";
import type { InboxMessage } from "@/lib/generated/InboxMessage";
import type { InboxPage } from "@/lib/generated/InboxPage";
import type { InboxReadInput } from "@/lib/generated/InboxReadInput";
import type { IpcError } from "@/lib/generated/IpcError";

export const INBOX_POLL_INTERVAL_MS = 60_000;

export type InboxReadFilter = "all" | "unread" | "read";

export function useInboxScope() {
  const { enabled } = useEnabledModules();
  const inboxEnabled = Boolean(enabled?.has("inbox"));
  const serverSession = useServerSession(inboxEnabled);
  const session =
    serverSession.data?.state === "connected"
      ? serverSession.data.session
      : null;
  const sessionId = readSessionId(serverSession.data);
  const active = Boolean(inboxEnabled && session && sessionId !== null);
  const scopeKey =
    session && sessionId !== null
      ? `${session.serverUrl}\0${session.user.id}`
      : null;
  return {
    active,
    scopeKey,
    session,
    sessionId,
  };
}

export function useInboxUnreadCount() {
  const { active, scopeKey } = useInboxScope();
  return useQuery<number, IpcError>({
    queryKey: ["inbox", scopeKey, "unread"],
    queryFn: async ({ signal }) => {
      const count = await inboxUnreadCount();
      signal.throwIfAborted();
      return count;
    },
    enabled: active,
    refetchInterval: INBOX_POLL_INTERVAL_MS,
    refetchIntervalInBackground: true,
    refetchOnWindowFocus: "always",
  });
}

export function useInboxList(
  page: number,
  pageSize: number,
  filter: InboxReadFilter,
  title: string,
) {
  const { active, scopeKey } = useInboxScope();
  const trimmedTitle = title.trim();
  const readStatus =
    filter === "unread" ? false : filter === "read" ? true : undefined;
  return useQuery<InboxPage, IpcError>({
    queryKey: ["inbox", scopeKey, "list", page, pageSize, filter, trimmedTitle],
    queryFn: async ({ signal }) => {
      const input: InboxListInput = {
        page,
        pageSize,
        ...(readStatus !== undefined ? { readStatus } : {}),
        ...(trimmedTitle ? { noticeTitle: trimmedTitle } : {}),
      };
      const result = await inboxList(input);
      signal.throwIfAborted();
      return result;
    },
    enabled: active,
    refetchInterval: INBOX_POLL_INTERVAL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: "always",
  });
}

export function useInboxDetail(id: string | null) {
  const { active, scopeKey } = useInboxScope();
  return useQuery<InboxMessage, IpcError>({
    queryKey: ["inbox", scopeKey, "detail", id],
    queryFn:
      !active || id === null
        ? skipToken
        : async ({ signal }) => {
            const result = await inboxGet({ id });
            signal.throwIfAborted();
            return result;
          },
  });
}

type BoundInboxMarkRead = {
  input: InboxReadInput;
  scopeKey: string;
};

type BoundInboxMarkAllRead = {
  input: InboxMarkAllReadInput;
  scopeKey: string;
};

export function useInboxMarkRead() {
  const client = useQueryClient();
  const { active, scopeKey, sessionId } = useInboxScope();
  const mutation = useMutation<null, IpcError, BoundInboxMarkRead>({
    mutationFn: ({ input }) => inboxMarkRead(input),
    onSuccess: (_, { input, scopeKey: originScopeKey }) =>
      isCurrentServerSession(client, input.sessionId)
        ? client.invalidateQueries({ queryKey: ["inbox", originScopeKey] })
        : undefined,
    gcTime: 0,
  });

  function capture(ids: string[]): BoundInboxMarkRead | null {
    const startSessionId = activeServerSessionId(client);
    if (
      sessionId === null ||
      scopeKey === null ||
      startSessionId !== sessionId
    ) {
      return null;
    }
    return {
      input: { sessionId: startSessionId, ids },
      scopeKey,
    };
  }

  return {
    ...mutation,
    active,
    mutate: (
      ids: string[],
      options?: Parameters<typeof mutation.mutate>[1],
    ) => {
      const bound = capture(ids);
      if (bound === null) return;
      mutation.mutate(bound, options);
    },
    mutateAsync: (
      ids: string[],
      options?: Parameters<typeof mutation.mutateAsync>[1],
    ) => {
      const bound = capture(ids);
      if (bound === null) {
        return Promise.reject(
          new Error("Active server session changed before inbox mark-read"),
        );
      }
      return mutation.mutateAsync(bound, options);
    },
  };
}

export function useInboxMarkAllRead() {
  const client = useQueryClient();
  const { active, scopeKey, sessionId } = useInboxScope();
  const mutation = useMutation<null, IpcError, BoundInboxMarkAllRead>({
    mutationFn: ({ input }) => inboxMarkAllRead(input),
    onSuccess: (_, { input, scopeKey: originScopeKey }) =>
      isCurrentServerSession(client, input.sessionId)
        ? client.invalidateQueries({ queryKey: ["inbox", originScopeKey] })
        : undefined,
    gcTime: 0,
  });

  function capture(): BoundInboxMarkAllRead | null {
    const startSessionId = activeServerSessionId(client);
    if (
      sessionId === null ||
      scopeKey === null ||
      startSessionId !== sessionId
    ) {
      return null;
    }
    return {
      input: { sessionId: startSessionId },
      scopeKey,
    };
  }

  return {
    ...mutation,
    active,
    mutate: (options?: Parameters<typeof mutation.mutate>[1]) => {
      const bound = capture();
      if (bound === null) return;
      mutation.mutate(bound, options);
    },
    mutateAsync: (options?: Parameters<typeof mutation.mutateAsync>[1]) => {
      const bound = capture();
      if (bound === null) {
        return Promise.reject(
          new Error("Active server session changed before inbox mark-all-read"),
        );
      }
      return mutation.mutateAsync(bound, options);
    },
  };
}
