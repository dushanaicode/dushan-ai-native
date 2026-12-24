import { useQueryClient } from "@tanstack/react-query";
import { useLayoutEffect, useRef, useState } from "react";
import {
  isCurrentServerSession,
  refreshServerSession,
} from "@/core/server-session";
import { requireServerDateTime } from "@/lib/datetime";
import {
  payOrderClose,
  payOrderGet,
  payOrderSubmit,
  payOrderSync,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { PayOrder } from "@/lib/generated/PayOrder";
import type { PayProduct } from "@/lib/generated/PayProduct";
import type { PaySubmitResult } from "@/lib/generated/PaySubmitResult";

export function inProgress(order: PayOrder) {
  if (order.state === "CLOSING") return true;
  if (order.state !== "OPEN" || order.attemptState === null) return false;
  return ["PREPARED", "SENDING", "WAITING", "CLOSING", "UNKNOWN"].includes(
    order.attemptState,
  );
}

type Operation = "get" | "sync" | "close" | PayProduct;
type Voucher = Exclude<PaySubmitResult, { action: "NONE" }>;
type View = {
  order: PayOrder | null;
  voucher: Voucher | null;
  pending: boolean;
  confirming: boolean;
  error: IpcError | null;
};

export function useCashier(
  sessionId: string,
  id: string,
  finish: (order: PayOrder) => void,
) {
  const client = useQueryClient();
  const dispatch = useRef<((operation: Operation) => Promise<void>) | null>(
    null,
  );
  const [view, setView] = useState<View>({
    order: null,
    voucher: null,
    pending: true,
    confirming: false,
    error: null,
  });

  // 订单、凭据与定时器只属于本次打开的收银台，付款动作不进入查询缓存。
  useLayoutEffect(() => {
    let disposed = false;
    let busy = false;
    let order: PayOrder | null = null;
    let voucher: Voucher | null = null;
    let error: IpcError | null = null;
    let uncertain = false;
    let readRequired = false;
    let poll: number | undefined;
    let expiry: number | undefined;
    const active = () => !disposed && isCurrentServerSession(client, sessionId);
    async function readOrder() {
      readRequired = true;
      order = await payOrderGet({ sessionId, id });
      readRequired = false;
    }

    function publish() {
      if (!active()) return;
      const confirming = uncertain || (order !== null && inProgress(order));
      setView({ order, voucher, pending: busy, confirming, error });
    }

    function schedule() {
      if (order === null) return;
      if (
        !order.reviewRequired &&
        (order.state === "PAID" || order.state === "CLOSED")
      ) {
        finish(order);
        return;
      }
      if (
        voucher !== null &&
        (voucher.attemptId !== order.attemptId ||
          order.state !== "OPEN" ||
          order.attemptState !== "WAITING" ||
          order.reviewRequired)
      ) {
        voucher = null;
      }
      window.clearTimeout(expiry);
      const orderDeadline = requireServerDateTime(order.expiresAt).getTime();
      const deadline =
        voucher === null
          ? orderDeadline
          : Math.min(
              orderDeadline,
              requireServerDateTime(voucher.expiresAt).getTime(),
            );
      const remaining = deadline - Date.now();
      if (remaining <= 0) {
        voucher = null;
      } else if (voucher !== null || order.canSubmit) {
        expiry = window.setTimeout(() => {
          voucher = null;
          publish();
        }, remaining);
      }
      if (uncertain || inProgress(order)) {
        poll = window.setTimeout(() => void run("sync"), 5000);
      }
    }

    async function request(operation: Operation) {
      if (operation === "get" || readRequired) {
        await readOrder();
        return;
      }
      if (order === null) return;
      const version = order.version;
      if (operation === "close" || operation === "sync") {
        const write = operation === "close" ? payOrderClose : payOrderSync;
        order = await write({ sessionId, id, version });
        return;
      }
      const result = await payOrderSubmit({
        sessionId,
        orderId: id,
        product: operation,
        version,
      });
      if (!active()) return;
      if (result.action === "NONE") {
        await readOrder();
        return;
      }
      voucher = result;
      order = {
        ...order,
        version: result.version,
        attemptId: result.attemptId,
        attemptState: "WAITING",
        product: operation,
        canSubmit: false,
        products: [],
      };
    }

    async function run(operation: Operation) {
      if (!active() || busy) return;
      busy = true;
      window.clearTimeout(poll);
      if (operation === "close") voucher = null;
      publish();
      try {
        await request(operation);
        uncertain = false;
        if (
          operation !== "sync" ||
          error === null ||
          !error.code.startsWith("pay.gateway.")
        )
          error = null;
      } catch (reason) {
        if (!active()) return;
        error = reason as IpcError;
        uncertain = order !== null;
        // 版本冲突先读原单。其他写入失败也不重发，按原号恢复状态。
        if (
          error.params.serverCode === "1006001001" ||
          error.code.startsWith("pay.gateway.")
        ) {
          try {
            await readOrder();
            uncertain = false;
            if (error.params.serverCode === "1006001001") error = null;
          } catch (readError) {
            error = readError as IpcError;
          }
        }
        if (
          active() &&
          error !== null &&
          [
            "backend.auth.session_expired",
            "backend.auth.user_disabled",
            "backend.auth.origin_denied",
          ].includes(error.code)
        ) {
          void refreshServerSession(client);
        }
      } finally {
        busy = false;
        if (active()) {
          schedule();
          publish();
        }
      }
    }
    dispatch.current = run;
    void run("get");
    return () => {
      disposed = true;
      window.clearTimeout(poll);
      window.clearTimeout(expiry);
      dispatch.current = null;
      voucher = null;
      order = null;
    };
  }, [client, finish, id, sessionId]);

  return {
    ...view,
    run: (operation: Operation) => {
      if (dispatch.current !== null) return dispatch.current(operation);
    },
  };
}
