import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";
import { isCurrentServerSession } from "@/core/server-session";
import {
  Badge,
  Button,
  Card,
  CardContent,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  EmptyState,
  FormField,
  Icon,
  Loading,
  PageHeader,
  Pagination,
  Textarea,
} from "@/kit";
import { formatDateTime } from "@/lib/datetime";
import {
  tradeOrderCancel,
  tradeOrderGet,
  tradeOrderPage,
  tradeOrderReceive,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { TradeOrder } from "@/lib/generated/TradeOrder";
import type { TradeOrderDetail } from "@/lib/generated/TradeOrderDetail";
import type { TradeOrderPage } from "@/lib/generated/TradeOrderPage";
import { OrderHistory } from "./order-history";
import { acknowledge, requestKey, useIntent } from "./pending";
import { money, Recovery, TradeError, useMember } from "./shared";

const PAGE_SIZE = 10;

export function OrdersPage() {
  const sessionId = useMember();
  return sessionId === null ? null : (
    <Orders key={sessionId} sessionId={sessionId} />
  );
}

function status(order: TradeOrder) {
  if (order.reviewRequired) return "trade.review";
  if (order.state === "WAIT_PAY") {
    if (order.payState === "PAID") return "trade.confirming";
    if (order.payState === "CLOSING" || order.payState === "CLOSED")
      return "trade.closing";
  }
  return `trade.state.${order.state}`;
}

function OrderSummary({ order }: { order: TradeOrder }) {
  const { t, i18n } = useTranslation();
  return (
    <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-4">
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={order.state === "COMPLETED" ? "success" : "info"}>
            {t(status(order))}
          </Badge>
          {order.refundState !== null && (
            <Badge>{t(`trade.refund.${order.refundState}`)}</Badge>
          )}
          <span className="text-sm text-muted-foreground">
            {formatDateTime(order.createTime, i18n.language)}
          </span>
        </div>
        <h2 className="break-words text-lg font-semibold">
          {order.productName}
        </h2>
        <p className="break-words text-sm">
          {order.specText !== null && `${order.specText} · `}
          {money(order.unitPriceFen)} × {order.quantity}
        </p>
        <p className="break-all text-xs text-muted-foreground">
          {t("trade.orderNo", { no: order.orderNo })}
        </p>
      </div>
      <strong className="text-xl tabular-nums">{money(order.amountFen)}</strong>
    </div>
  );
}

function Orders({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const state: unknown = useLocation().state;
  const selected =
    typeof state === "object" &&
    state !== null &&
    "sessionId" in state &&
    state.sessionId === sessionId &&
    "id" in state &&
    typeof state.id === "string"
      ? {
          id: state.id,
          checkout: "checkout" in state && state.checkout === true,
        }
      : null;
  const [page, setPage] = useState(1);
  const intent = useIntent(sessionId);
  const list = useQuery<TradeOrderPage, IpcError>({
    queryKey: ["trade", sessionId, "orders", page],
    gcTime: 0,
    enabled: selected === null,
    queryFn: async ({ signal }) => {
      const result = await tradeOrderPage({
        sessionId,
        page,
        pageSize: PAGE_SIZE,
        orderNo: null,
      });
      signal.throwIfAborted();
      return result;
    },
  });
  if (selected !== null)
    return (
      <Detail
        key={selected.id}
        sessionId={sessionId}
        id={selected.id}
        checkout={selected.checkout}
        intent={intent}
      />
    );
  const data = list.data;
  return (
    <section className="mx-auto max-w-5xl space-y-5 p-page">
      <PageHeader
        title={t("nav.orders")}
        actions={
          <Button
            variant="outline"
            disabled={list.isFetching}
            onClick={() => void list.refetch()}
          >
            {t("trade.refresh")}
          </Button>
        }
      />
      <Recovery intent={intent} />
      {intent.error !== null && <TradeError error={intent.error} />}
      {list.isPending && <Loading />}
      {list.isError && <TradeError error={list.error} />}
      {data !== undefined && !list.isError && (
        <>
          {data.total === 0 && <EmptyState title={t("trade.noOrders")} />}
          {data.items.map((order) => (
            <Card key={order.id}>
              <CardContent className="flex flex-wrap items-center gap-5">
                <OrderSummary order={order} />
                <Button
                  variant="outline"
                  onClick={() => {
                    intent.reset();
                    void navigate("/trade/orders", {
                      state: { sessionId, id: order.id },
                    });
                  }}
                >
                  {t("trade.detail")}
                </Button>
              </CardContent>
            </Card>
          ))}
          {data.total > PAGE_SIZE && (
            <Pagination
              page={page}
              total={data.total}
              pageSize={PAGE_SIZE}
              onPageChange={setPage}
              disabled={list.isFetching}
            />
          )}
        </>
      )}
    </section>
  );
}

type RefundIntent = ReturnType<typeof useIntent>;
function Detail({
  sessionId,
  id,
  checkout,
  intent,
}: {
  sessionId: string;
  id: string;
  checkout: boolean;
  intent: RefundIntent;
}) {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const client = useQueryClient();
  const key = ["trade", sessionId, "order", id];
  const detail = useQuery<TradeOrderDetail, IpcError>({
    queryKey: key,
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const result = await tradeOrderGet({ sessionId, id });
      signal.throwIfAborted();
      return result;
    },
    refetchInterval: (query) => {
      const order = query.state.data;
      if (
        order === undefined ||
        query.state.error !== null ||
        order.reviewRequired
      )
        return false;
      return order.state === "WAIT_PAY" || order.refundState === "APPROVED"
        ? 5000
        : false;
    },
  });
  const order = detail.data;
  const notified = intent.data?.notices.some((n) => n.id === id);
  const waiting =
    intent.data === undefined ||
    intent.data.items.some((item) => item.orderId === id);
  useEffect(() => {
    if (
      notified &&
      order !== undefined &&
      !detail.isError &&
      !detail.isFetching
    )
      acknowledge(client, sessionId, order.id);
  }, [client, sessionId, order, notified, detail.isError, detail.isFetching]);
  // 先把历史条目还原为普通详情，再进收银台。返回时只重读交易单。
  const auto = useRef(checkout);
  useLayoutEffect(() => {
    if (checkout)
      void navigate("/trade/orders", {
        replace: true,
        state: { sessionId, id },
      });
  }, [checkout, navigate, sessionId, id]);
  useEffect(() => {
    if (
      checkout ||
      order === undefined ||
      !auto.current ||
      detail.isFetching ||
      detail.isError
    )
      return;
    auto.current = false;
    if (order.canPay && isCurrentServerSession(client, sessionId))
      void navigate("/pay", {
        state: { sessionId, payOrderId: order.payOrderId },
      });
  }, [
    checkout,
    order,
    detail.isFetching,
    detail.isError,
    navigate,
    sessionId,
    client,
  ]);
  const [confirm, setConfirm] = useState<
    "cancel" | "receive" | "refund" | null
  >(null);
  const [reason, setReason] = useState("");
  const action = useMutation<
    TradeOrderDetail,
    IpcError,
    { action: "cancel" | "receive"; order: TradeOrderDetail }
  >({
    gcTime: 0,
    retry: false,
    mutationFn: ({ action, order }) =>
      action === "cancel"
        ? tradeOrderCancel({
            sessionId,
            id,
            version: order.version,
            payVersion: order.payVersion,
          })
        : tradeOrderReceive({ sessionId, id, version: order.version }),
    onSuccess: (data) => {
      if (
        isCurrentServerSession(client, sessionId) &&
        client.getQueryState(key) !== undefined
      )
        client.setQueryData(key, data);
    },
    onError: () => {
      if (isCurrentServerSession(client, sessionId)) void detail.refetch();
    },
  });
  const busy = action.isPending || intent.busy || detail.isFetching;
  function refresh() {
    action.reset();
    intent.reset();
    void detail.refetch();
  }
  function back() {
    intent.reset();
    void navigate("/trade/orders");
  }
  return (
    <section className="mx-auto max-w-5xl space-y-5 p-page">
      <PageHeader
        title={t("trade.detail")}
        leading={
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("nav.orders")}
            onClick={back}
          >
            <Icon iconId="back" />
          </Button>
        }
        actions={
          <Button variant="outline" disabled={busy} onClick={refresh}>
            {t("trade.refresh")}
          </Button>
        }
      />
      {detail.isPending && <Loading />}
      {detail.isError && <TradeError error={detail.error} />}
      {action.error !== null && <TradeError error={action.error} />}
      {intent.error !== null && <TradeError error={intent.error} />}
      <Recovery intent={intent} orderId={id} />
      {order !== undefined && !detail.isError && (
        <>
          <Card>
            <CardContent className="space-y-4">
              <OrderSummary order={order} />
              <div className="flex flex-wrap items-center justify-end gap-3 border-t pt-4">
                <div className="mr-auto text-sm text-muted-foreground">
                  {order.canPay
                    ? t("trade.expires", {
                        time: formatDateTime(order.expiresAt, i18n.language),
                      })
                    : t(`trade.mode.${order.fulfillmentType}`)}
                </div>
                {order.canCancel && (
                  <Button
                    variant="outline"
                    disabled={busy}
                    onClick={() => setConfirm("cancel")}
                  >
                    {t("trade.cancel")}
                  </Button>
                )}
                {order.canPay && (
                  <Button
                    disabled={busy}
                    onClick={() =>
                      void navigate("/pay", {
                        state: { sessionId, payOrderId: order.payOrderId },
                      })
                    }
                  >
                    {t("trade.pay")}
                  </Button>
                )}
                {order.canApplyRefund && (
                  <Button
                    variant="outline"
                    disabled={busy || waiting}
                    onClick={() => setConfirm("refund")}
                  >
                    {t("trade.apply")}
                  </Button>
                )}
                {order.canReceive && (
                  <Button disabled={busy} onClick={() => setConfirm("receive")}>
                    {t("trade.receive")}
                  </Button>
                )}
              </div>
            </CardContent>
          </Card>
          <OrderHistory order={order} />
          <ConfirmDialog
            open={confirm === "cancel" && order.canCancel}
            onOpenChange={(open) => {
              if (!open) setConfirm(null);
            }}
            tone="destructive"
            title={t("trade.cancelTitle")}
            description={`${order.productName} · ${money(order.amountFen)}`}
            confirmLabel={t("trade.cancel")}
            cancelLabel={t("trade.back")}
            pending={busy}
            onConfirm={() => {
              setConfirm(null);
              action.mutate({ action: "cancel", order });
            }}
          />
          <ConfirmDialog
            open={confirm === "receive" && order.canReceive}
            onOpenChange={(open) => {
              if (!open) setConfirm(null);
            }}
            title={t("trade.receiveTitle")}
            description={`${order.productName} · ${money(order.amountFen)}`}
            confirmLabel={t("trade.receive")}
            cancelLabel={t("trade.back")}
            pending={busy}
            onConfirm={() => {
              setConfirm(null);
              action.mutate({ action: "receive", order });
            }}
          />
          <Dialog
            open={confirm === "refund" && order.canApplyRefund}
            onOpenChange={(open) => {
              if (!open) setConfirm(null);
            }}
          >
            <DialogContent aria-describedby={undefined}>
              <DialogHeader>
                <DialogTitle>{t("trade.apply")}</DialogTitle>
              </DialogHeader>
              <p>{t("trade.fullRefund", { amount: money(order.amountFen) })}</p>
              <FormField label={t("trade.reason")} required>
                {(control) => (
                  <Textarea
                    {...control}
                    value={reason}
                    autoComplete="off"
                    maxLength={256}
                    onChange={(e) => setReason(e.target.value)}
                  />
                )}
              </FormField>
              <Button
                disabled={busy || reason.trim() === "" || waiting}
                onClick={() => {
                  setConfirm(null);
                  intent.run(
                    {
                      sessionId,
                      orderId: id,
                      version: order.version,
                      applyKey: requestKey(),
                      reason: reason.trim(),
                    },
                    order.productName,
                  );
                  setReason("");
                }}
              >
                {t("trade.send")}
              </Button>
            </DialogContent>
          </Dialog>
        </>
      )}
    </section>
  );
}
