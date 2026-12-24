import { useQueryClient } from "@tanstack/react-query";
import { useLayoutEffect, useRef, useState } from "react";
import { authKey } from "@/core/auth";
import {
  isCurrentServerSession,
  serverSessionKey,
} from "@/core/server-session";
import type { ChatCurrent } from "@/lib/generated/ChatCurrent";
import type { ChatHint } from "@/lib/generated/ChatHint";
import type { ChatItem } from "@/lib/generated/ChatItem";
import type { ChatReceipt } from "@/lib/generated/ChatReceipt";
import type { ChatScope } from "@/lib/generated/ChatScope";
import type { ChatSendInput } from "@/lib/generated/ChatSendInput";
import {
  customerserviceCurrent,
  customerserviceHistory,
  customerserviceResult,
  customerserviceSend,
  customerserviceWatch,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import { subscribeStream } from "@/lib/ipc/stream";

type Delivery =
  | "idle"
  | "sending"
  | "unsent"
  | "authRejected"
  | "authRestored"
  | "unknown";
type Alert = "changed" | "conflict" | "unavailable" | "rejected";
type Actions = {
  send: (text: string) => void;
  refresh: (older: boolean) => void;
  reconnect: () => void;
};
type Snapshot = { current: ChatCurrent | null; items: ChatItem[] };

function rejected(error: IpcError): Alert | null {
  switch (error.params.serverCode) {
    case "1005003000":
      return "changed";
    case "1005002000":
      return "conflict";
    case "1005001001":
      return "unavailable";
    case "400":
    case "422":
    case "429":
      return "rejected";
  }
  if (
    [
      "backend.auth.permission_denied",
      "backend.server.rate_limited",
      "app.input.invalid",
    ].includes(error.code)
  )
    return "rejected";
  return null;
}

type Connection =
  | "connecting"
  | "connected"
  | "disconnected"
  | "connectionFailed";

// 自动核对只走 HTTP，停止重试后由用户手动刷新才重新订阅。
function autoRefresh(refresh: () => void, waiting: () => boolean) {
  const visible = () => {
    if (document.visibilityState === "visible") refresh();
  };
  // 队前人数变化没有逐人推送。等候中每 10 秒核对，其余状态每 30 秒核对。
  let tick = 0;
  const timer = window.setInterval(() => {
    tick = (tick + 1) % 3;
    if (tick === 0 || waiting()) visible();
  }, 10_000);
  document.addEventListener("visibilitychange", visible);
  window.addEventListener("focus", visible);
  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", visible);
    window.removeEventListener("focus", visible);
  };
}

// 每次打开独占一个流。消息、草稿及待核对请求只存在当前组件和本次 effect 中。
export function useChat(sessionId: string, close: () => void) {
  const client = useQueryClient();
  const actions = useRef<Actions | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [draft, setDraft] = useState("");
  const [connection, setConnection] = useState<Connection>("connecting");
  const [syncFailed, setSyncFailed] = useState(false);
  const [delivery, setDelivery] = useState<Delivery>("idle");
  const [alert, setAlert] = useState<Alert | null>(null);

  useLayoutEffect(() => {
    let disposed = false;
    const active = () => !disposed && isCurrentServerSession(client, sessionId);
    let scope: ChatScope | null = null;
    let syncing = false;
    let reconnectQueued = false;
    let queued = false;
    let earlier = false;
    let staleVersion = false;
    let loaded: Snapshot | null = null;
    let target: { conversationId: string; seq: bigint } | null = null;
    let pending: Omit<ChatSendInput, "scope"> | null = null;
    let phase: Delivery = "idle";
    function transition(next: Delivery) {
      phase = next;
      setDelivery(next);
    }
    let receipt: ChatReceipt | null = null;
    function terminate(code: string) {
      if (!active()) return;
      if (code.startsWith("account."))
        void client.invalidateQueries({ queryKey: authKey });
      if (code.startsWith("backend.auth."))
        void client.invalidateQueries({ queryKey: serverSessionKey });
      disposed = true;
      close();
    }
    function authError(error: IpcError) {
      if (
        error.code.startsWith("account.auth.") ||
        error.code.startsWith("account.session.") ||
        [
          "backend.auth.session_expired",
          "backend.auth.user_disabled",
          "backend.auth.origin_denied",
        ].includes(error.code)
      ) {
        terminate(error.code);
        return true;
      }
      return false;
    }
    function remember(conversationId: string, seq: string) {
      if (
        target === null ||
        (target.conversationId === conversationId && target.seq < BigInt(seq))
      ) {
        target = { conversationId, seq: BigInt(seq) };
      }
    }
    function confirmed(value: ChatReceipt) {
      remember(value.conversationId, value.seq);
      receipt = value;
      pending = null;
      setDraft("");
      transition("idle");
    }
    // 状态与时间线来自两次读取。撞上接手或结束时丢弃整页，只立即重读一次。
    function versionChanged() {
      if (staleVersion) setSyncFailed(true);
      else queued = true;
      staleVersion = true;
    }
    async function sync(bound: ChatScope, older: boolean) {
      // 只有在原写被拒之后启动的认证读取，才能证明这个窗口已恢复登录。
      const verifyLogin = phase === "authRejected";
      if (pending !== null && phase === "unknown") {
        const result = await customerserviceResult({
          scope: bound,
          requestId: pending.requestId,
          enter: pending.conversationId === null,
        });
        if (!active()) return;
        if (result !== null) confirmed(result);
      }
      const current = await customerserviceCurrent(bound);
      if (!active()) return;
      if (current === null) {
        if (target !== null || (loaded !== null && loaded.current !== null)) {
          setSyncFailed(true);
          return;
        }
        loaded = { current, items: [] };
      } else {
        const { conversationId, version } = current;
        const previous = loaded?.current;
        if (
          previous &&
          (previous.conversationId !== conversationId ||
            previous.version > version)
        ) {
          setSyncFailed(true);
          return;
        }
        let items = loaded === null ? [] : loaded.items;
        let high =
          items.length === 0 ? 0n : BigInt(items[items.length - 1].seq);
        remember(conversationId, current.lastSeq);
        const page = (beforeSeq: string | null, afterSeq: string | null) =>
          customerserviceHistory({
            scope: bound,
            conversationId,
            beforeSeq,
            afterSeq,
          });
        if (older && items.length > 0 && items[0].seq !== "1") {
          const prior = await page(items[0].seq, null);
          if (!active()) return;
          if (prior.version !== version) {
            versionChanged();
            return;
          }
          items = [...prior.items, ...items];
          remember(conversationId, prior.lastSeq);
        }
        // Rust 逐页校验区间。只追加 H 之后的项，重复提示和回执不会再插入消息。
        if (target === null || target.conversationId !== conversationId) {
          setSyncFailed(true);
          return;
        }
        while (high < target.seq) {
          const next = await page(null, high === 0n ? null : high.toString());
          if (!active()) return;
          if (next.version !== version) {
            versionChanged();
            return;
          }
          if (next.items.length === 0) {
            setSyncFailed(true);
            return;
          }
          items = [...items, ...next.items];
          high = BigInt(items[items.length - 1].seq);
          remember(conversationId, next.lastSeq);
        }
        if (receipt !== null && BigInt(receipt.seq) >= BigInt(items[0].seq)) {
          const { seq } = receipt;
          const match = items.find((item) => item.seq === seq);
          if (
            receipt.conversationId !== conversationId ||
            match === undefined ||
            match.id !== receipt.messageId
          ) {
            setSyncFailed(true);
            return;
          }
          receipt = null;
        }
        loaded = { current, items };
      }
      if (verifyLogin) transition("authRestored");
      setSnapshot(loaded);
      setSyncFailed(false);
    }
    async function refresh(older = false) {
      if (!active() || scope === null) return;
      if (older) earlier = true;
      if (syncing) {
        queued = true;
        return;
      }
      syncing = true;
      staleVersion = false;
      do {
        queued = false;
        const preceding = earlier;
        earlier = false;
        try {
          await sync(scope, preceding);
        } catch (error) {
          if (!active() || authError(error as IpcError)) return;
          setSyncFailed(true);
        }
      } while (queued && !reconnectQueued && active());
      syncing = false;
      if (reconnectQueued) reconnect();
    }
    async function send(text: string) {
      if (!active() || scope === null || loaded === null) return;
      if (pending === null) {
        const { current } = loaded;
        pending = {
          text,
          requestId: crypto.randomUUID(),
          expectedVersion: current === null ? 0 : current.version,
          conversationId:
            current === null || current.state === "ended"
              ? null
              : current.conversationId,
        };
      } else if (phase !== "unsent" && phase !== "authRestored") return;
      // 手动重试沿用原请求，不能从已更新的快照重建参数。
      transition("sending");
      setAlert(null);
      try {
        const result = await customerserviceSend({ ...pending, scope });
        if (!active()) return;
        confirmed(result);
      } catch (error) {
        if (!active() || authError(error as IpcError)) return;
        if ((error as IpcError).code === "customerservice.send.not_sent") {
          transition("unsent");
          return;
        }
        if ((error as IpcError).code === "customerservice.send.auth_rejected") {
          transition("authRejected");
          return;
        }
        const reason = rejected(error as IpcError);
        if (reason === null) transition("unknown");
        else {
          pending = null;
          transition("idle");
          setAlert(reason);
        }
      } finally {
        if (reconnectQueued) reconnect();
      }
      void refresh();
    }
    actions.current = { send, refresh, reconnect };
    const subscribe = () =>
      subscribeStream<ChatHint>(
        (channel) => customerserviceWatch({ sessionId }, channel),
        (event) => {
          if (!active()) return;
          if (event.type === "started") {
            scope = { sessionId, streamId: event.streamId };
            void refresh();
          } else if (event.type === "progress") {
            if (event.params.connection === "failed")
              setConnection("connectionFailed");
          } else if (event.type === "delta") {
            const hint = event.data;
            if (hint.type === "disconnected") {
              // 首次握手成功前，重试也会收到 disconnected 提示。
              setConnection((state) =>
                state === "connected" ? "disconnected" : state,
              );
              return;
            }
            if (hint.type === "connected") setConnection(hint.type);
            if (hint.type === "message")
              remember(hint.conversationId, hint.seq);
            void refresh();
          } else if (event.type === "failed") terminate(event.code);
          else terminate("");
        },
        (error) => {
          if (active() && !authError(error)) {
            setSyncFailed(true);
            setConnection("connectionFailed");
          }
        },
      );
    let subscription: ReturnType<typeof subscribe> | undefined;
    function reconnect() {
      // 同一轮挂载中已撤销的 effect 不启动 IPC，避免旧订阅替换当前窗口。
      if (!active()) return;
      // 换流会取消旧窗口的 HTTP 请求，先等在途读写结束。
      reconnectQueued = syncing || phase === "sending";
      if (reconnectQueued) return;
      subscription?.dispose();
      scope = null;
      setConnection("connecting");
      subscription = subscribe();
    }
    queueMicrotask(reconnect);
    const stopRefresh = autoRefresh(
      refresh,
      () => loaded?.current?.state === "waiting",
    );
    return () => {
      disposed = true;
      actions.current = null;
      stopRefresh();
      subscription?.dispose();
    };
  }, [client, sessionId, close]);
  return {
    actions,
    snapshot,
    draft,
    setDraft,
    connection,
    syncFailed,
    delivery,
    alert,
  };
}
