import {
  type QueryClient,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect } from "react";
import {
  isCurrentServerSession,
  serverSessionKey,
} from "@/core/server-session";
import {
  tradeOrderCreate,
  tradeOrderGet,
  tradeOrderPage,
  tradeRefundApply,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import type { TradeCreateInput } from "@/lib/generated/TradeCreateInput";
import type { TradeRefundInput } from "@/lib/generated/TradeRefundInput";

type Input = TradeCreateInput | TradeRefundInput;
export type Pending = {
  key: string;
  orderId: string | null;
  original: { input: Input; label: string } | null;
  phase: "restored" | "checking" | "sending" | "unknown" | "empty" | "changed";
};
type Notice = { id: string; kind: "placed" | "found" | "refundFound" };
type State = { prefix: string; items: Pending[]; notices: Notice[] };
type Action = { item: Pending; mode: "submit" | "check" | "resend" | "clear" };

export function requestKey() {
  return crypto.randomUUID().replaceAll("-", "").toUpperCase();
}

// 502 是响应体里的配置错误。HTTP 502 没有 serverCode，网关业务码是 903。
const rejected = new Set([
  "400",
  "403",
  "413",
  "422",
  "429",
  "502",
  "1004005",
  "1004007",
  "1004008",
  "1008021",
  "1006001000",
  "1006001002",
  "1006002000",
  "1006002001",
  "1006005003",
  "1006006000",
  "1008001000",
  "1008001001",
  "1008001002",
  "1008002000",
  "1008002001",
  "1008002003",
  "1008003000",
  "1008003001",
  "1008004000",
  "1008004001",
]);
function refused(error: IpcError) {
  return (
    rejected.has(error.params.serverCode) ||
    [
      "app.input.invalid",
      "app.permission.denied",
      "backend.auth.permission_denied",
      "backend.auth.user_disabled",
      "backend.auth.origin_denied",
      "backend.server.rate_limited",
    ].includes(error.code)
  );
}

// WebView 本机存储只含服务器分区、会员 ID 和编号。原文及商品说明仅随会话留在内存中。
async function restore(client: QueryClient, sessionId: string): Promise<State> {
  const session =
    client.getQueryData<ServerSessionStatus>(serverSessionKey)?.session;
  if (!session || session.sessionId !== sessionId)
    throw new DOMException("Session changed");
  const digest = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(session.serverUrl),
  );
  const server = Array.from(new Uint8Array(digest), (byte) =>
    byte.toString(16).padStart(2, "0"),
  ).join("");
  const prefix = `deskbase.trade:${server}:${encodeURIComponent(session.user.id)}:`;
  const items: Pending[] = [];
  for (let i = 0; i < localStorage.length; i++) {
    const name = localStorage.key(i);
    if (!name?.startsWith(prefix)) continue;
    const key = name.slice(prefix.length);
    const value = localStorage.getItem(name);
    if (
      !/^[0-9A-F]{32}$/.test(key) ||
      value === null ||
      (value !== "" && !/^[1-9][0-9]{0,18}$/.test(value))
    )
      throw new DOMException("Invalid trade reference");
    items.push({
      key,
      orderId: value === "" ? null : value,
      original: null,
      phase: "restored",
    });
  }
  return { prefix, items, notices: [] };
}

export function matchesSku(item: Pending, skuId: string) {
  // 重登后没有 SKU 信息，此时不能凭空判断为另一规格。
  return (
    item.orderId === null &&
    (item.original === null ||
      ("skuId" in item.original.input && item.original.input.skuId === skuId))
  );
}

async function lookup(sessionId: string, item: Pending) {
  if (item.orderId !== null) {
    const order = await tradeOrderGet({ sessionId, id: item.orderId });
    return order.refunds.some((r) => r.bizRefundNo === item.key)
      ? item.orderId
      : null;
  }
  const page = await tradeOrderPage({
    sessionId,
    page: 1,
    pageSize: 1,
    orderNo: item.key,
  });
  if (page.total === 0 && page.items.length === 0) return null;
  if (
    page.total !== 1 ||
    page.items.length !== 1 ||
    page.items[0].orderNo !== item.key
  )
    throw {
      code: "backend.protocol.invalid",
      params: {},
      traceId: crypto.randomUUID(),
    } satisfies IpcError;
  return page.items[0].id;
}

const pendingKey = (sessionId: string) =>
  ["trade", sessionId, "pending"] as const;

export function useIntent(sessionId: string, checkout?: (id: string) => void) {
  const client = useQueryClient();
  const key = pendingKey(sessionId);
  const state = useQuery({
    queryKey: key,
    queryFn: () => restore(client, sessionId),
    staleTime: "static",
    gcTime: Infinity,
    retry: false,
  });
  const active = () => isCurrentServerSession(client, sessionId);
  function update(change: (current: State) => State) {
    if (active())
      client.setQueryData<State>(key, (current) => current && change(current));
  }
  function phase(item: Pending, next: Pending["phase"]) {
    update((s) => ({
      ...s,
      items: s.items.map((p) =>
        p.key === item.key ? { ...p, phase: next } : p,
      ),
    }));
  }
  const mutation = useMutation<string | null, IpcError | DOMException, Action>({
    mutationKey: key,
    gcTime: 0,
    retry: false,
    mutationFn: async ({ item, mode }) => {
      const current = client.getQueryData<State>(key);
      if (!current || !active()) return null;
      const { original, orderId } = item;
      const storageKey = current.prefix + item.key;
      function finish(notice?: Notice) {
        if (!active()) return;
        localStorage.removeItem(storageKey);
        update((s) => ({
          ...s,
          items: s.items.filter((p) => p.key !== item.key),
          notices: notice
            ? [...s.notices.filter((n) => n.id !== notice.id), notice]
            : s.notices,
        }));
        if (orderId !== null && mode !== "clear")
          void client.invalidateQueries({
            queryKey: ["trade", sessionId, "order", orderId],
          });
      }
      if (mode === "submit") {
        if (!original) return null;
        const { input } = original;
        if (
          current.items.some((p) =>
            "skuId" in input
              ? matchesSku(p, input.skuId)
              : p.orderId === input.orderId,
          )
        )
          return null;
        localStorage.setItem(storageKey, orderId === null ? "" : orderId);
        update((s) => ({ ...s, items: [...s.items, item] }));
      } else {
        // 从当前缓存认领这一步。另一视图已经核对或正在提交时，旧按钮不再有效。
        if (
          !current.items.includes(item) ||
          item.phase === "sending" ||
          item.phase === "checking"
        )
          return null;
        if (mode === "clear") {
          if (item.phase === "empty" || item.phase === "changed") finish();
          return null;
        }
        if (mode === "resend" && (item.phase !== "empty" || !original))
          return null;
        phase(item, "checking");
        const found = await lookup(sessionId, item);
        if (found !== null) {
          finish({
            id: found,
            kind: orderId === null ? "found" : "refundFound",
          });
          return null;
        }
        if (mode === "check") {
          phase(item, item.phase === "changed" ? "changed" : "empty");
          return null;
        }
        if (!active()) return null;
        phase(item, "sending");
      }
      if (!original) return null;
      const { input } = original;
      let id: string;
      try {
        if ("requestKey" in input) id = (await tradeOrderCreate(input)).id;
        else {
          await tradeRefundApply(input);
          id = input.orderId;
        }
      } catch (reason) {
        const error = reason as IpcError;
        if (!active()) throw error;
        if (mode === "submit" && refused(error)) {
          finish();
          throw error;
        }
        // 重发被拒不能证明首次未写入。业务变更后仍可核对，但不再重放旧价。
        phase(item, "checking");
        const found = await lookup(sessionId, item);
        if (found === null) {
          phase(
            item,
            error.params.serverCode === "1008002001" ? "changed" : "unknown",
          );
          throw error;
        }
        id = found;
      }
      finish({ id, kind: orderId === null ? "placed" : "refundFound" });
      return id;
    },
    onError: (_error, { item }) => {
      update((s) => ({
        ...s,
        items: s.items.map((p) =>
          p.key === item.key &&
          (p.phase === "sending" || p.phase === "checking")
            ? { ...p, phase: item.phase === "changed" ? "changed" : "unknown" }
            : p,
        ),
      }));
    },
  });
  const { mutate } = mutation;
  useEffect(() => {
    if (!state.data) return;
    for (const item of state.data.items)
      if (item.phase === "restored") mutate({ mode: "check", item });
  }, [state.data, mutate]);

  function execute(item: Pending, mode: Action["mode"]) {
    mutate(
      { item, mode },
      {
        onSuccess: (id) => {
          if (id !== null && item.orderId === null && active()) checkout?.(id);
        },
      },
    );
  }
  function run(input: Input, label: string) {
    const ref =
      "requestKey" in input
        ? { key: input.requestKey, orderId: null }
        : { key: input.applyKey, orderId: input.orderId };
    execute({ ...ref, original: { input, label }, phase: "sending" }, "submit");
  }
  return {
    sessionId,
    data: state.data,
    run,
    execute,
    busy: mutation.isPending && mutation.variables.mode === "submit",
    error: mutation.error,
    storageFailed: state.isError,
    reset: mutation.reset,
    changed:
      mutation.isError &&
      mutation.variables.mode === "submit" &&
      !(mutation.error instanceof DOMException) &&
      mutation.error.params.serverCode === "1008002001",
  };
}

export function acknowledge(
  client: QueryClient,
  sessionId: string,
  id: string,
) {
  client.setQueryData<State>(pendingKey(sessionId), (s) =>
    s?.notices.some((n) => n.id === id)
      ? { ...s, notices: s.notices.filter((n) => n.id !== id) }
      : undefined,
  );
}
