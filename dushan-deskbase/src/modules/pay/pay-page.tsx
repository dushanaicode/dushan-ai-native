import { useIsMutating, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";
import { renderSVG } from "uqr";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  readSessionId,
  serverLogoutKey,
  useServerSession,
} from "@/core/server-session";
import {
  Alert,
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
  Loading,
  PageHeader,
  Pagination,
  ScrollArea,
} from "@/kit";
import { formatDateTime, requireServerDateTime } from "@/lib/datetime";
import { payOrderPage } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { PayOrder } from "@/lib/generated/PayOrder";
import type { PayPageResult } from "@/lib/generated/PayPageResult";
import { inProgress, useCashier } from "./use-cashier";

const PAGE_SIZE = 10;

function amount(fen: number) {
  const digits = String(fen).padStart(3, "0");
  return `¥${digits.slice(0, -2)}.${digits.slice(-2)}`;
}

function expired(order: PayOrder) {
  return requireServerDateTime(order.expiresAt).getTime() <= Date.now();
}

function status(order: PayOrder, confirming = false) {
  if (order.reviewRequired) return "pay.review";
  if (order.state !== "OPEN") return `pay.state.${order.state}`;
  if (confirming || inProgress(order)) return "pay.confirming";
  if (expired(order)) return "pay.expired";
  return "pay.state.OPEN";
}

export function PayPage() {
  const sessionId = readSessionId(useServerSession().data);
  const exiting = useIsMutating({
    mutationKey: serverLogoutKey,
    predicate: (mutation) => mutation.state.context === sessionId,
  });
  if (sessionId === null || exiting > 0) return null;
  return <PayEntry key={sessionId} sessionId={sessionId} />;
}

// 指定支付单只在本次进入时有效，清除历史状态以免前进时再次打开。
function PayEntry({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  const [target] = useState<unknown>(location.state);
  useEffect(() => {
    if (location.state !== null)
      void navigate("/pay", { replace: true, state: null });
  }, [location.state, navigate]);
  const finish = useCallback(() => {
    void navigate(-1);
  }, [navigate]);
  if (target === null) return <Orders sessionId={sessionId} />;
  if (
    typeof target !== "object" ||
    !("sessionId" in target) ||
    target.sessionId !== sessionId ||
    !("payOrderId" in target) ||
    typeof target.payOrderId !== "string" ||
    !/^[1-9][0-9]{0,18}$/.test(target.payOrderId) ||
    BigInt(target.payOrderId) > 9223372036854775807n
  ) {
    return <Alert tone="danger">{t("pay.invalidTarget")}</Alert>;
  }
  return (
    <section className="mx-auto max-w-4xl p-page">
      <PageHeader title={t("pay.title")} />
      <Cashier sessionId={sessionId} id={target.payOrderId} finish={finish} />
    </section>
  );
}

function Orders({ sessionId }: { sessionId: string }) {
  const { t, i18n } = useTranslation();
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);
  const [result, setResult] = useState<PayOrder | null>(null);
  const list = useQuery<PayPageResult, IpcError>({
    queryKey: ["pay", sessionId, page],
    gcTime: 0,
    queryFn: async ({ signal }) => {
      const data = await payOrderPage({ sessionId, page, pageSize: PAGE_SIZE });
      signal.throwIfAborted();
      return data;
    },
  });
  const finish = useCallback(
    (order: PayOrder | null) => {
      setSelected(null);
      setResult(order);
      void client.invalidateQueries({ queryKey: ["pay", sessionId] });
    },
    [client, sessionId],
  );
  const data = list.data;
  useEffect(() => {
    if (data !== undefined && data.items.length === 0 && page > 1) {
      setPage(Math.max(1, Math.ceil(data.total / PAGE_SIZE)));
    }
  }, [data, page]);
  return (
    <section className="mx-auto max-w-4xl space-y-5 p-page">
      <PageHeader
        title={t("pay.title")}
        actions={
          <Button
            variant="outline"
            disabled={list.isFetching}
            onClick={() => void list.refetch()}
          >
            {t(list.isError ? "pay.retry" : "pay.refresh")}
          </Button>
        }
      />
      {result !== null && (
        <Alert
          tone={result.state === "PAID" ? "success" : "info"}
          onDismiss={() => setResult(null)}
        >
          {t("pay.result", {
            subject: result.subject,
            amount: amount(result.amountFen),
            status: t(status(result)),
          })}
          {result.state === "CLOSING" && (
            <Button
              variant="outline"
              className="ml-3"
              onClick={() => setSelected(result.id)}
            >
              {t("pay.details")}
            </Button>
          )}
        </Alert>
      )}
      {list.isPending && <Loading />}
      {list.isError && <IpcErrorMessage error={list.error} />}
      {data !== undefined && !list.isError && (
        <>
          {data.total === 0 && <EmptyState title={t("pay.empty")} />}
          {data.items.map((order) => {
            const payable = order.canSubmit && !expired(order);
            return (
              <Card key={order.id}>
                <CardContent className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0 space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="break-all font-semibold">
                        {order.subject}
                      </h2>
                      <Badge tone={payable ? "info" : "neutral"}>
                        {t(status(order))}
                      </Badge>
                    </div>
                    <p className="break-all text-sm text-muted-foreground">
                      {t("pay.id", { id: order.id })}
                    </p>
                    <p className="text-sm text-muted-foreground">
                      {t("pay.deadline", {
                        time: formatDateTime(order.expiresAt, i18n.language),
                      })}
                    </p>
                  </div>
                  <div className="ml-auto flex flex-wrap items-center gap-5">
                    <span className="text-xl font-semibold tabular-nums">
                      {amount(order.amountFen)}
                    </span>
                    <Button
                      variant={payable ? "default" : "outline"}
                      onClick={() => {
                        setResult(null);
                        setSelected(order.id);
                      }}
                    >
                      {t(payable ? "pay.start" : "pay.details")}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
          {data.total > PAGE_SIZE && (
            <Pagination
              page={page}
              pageSize={PAGE_SIZE}
              total={data.total}
              onPageChange={setPage}
              disabled={list.isFetching}
            />
          )}
        </>
      )}
      {selected !== null && (
        <Cashier id={selected} sessionId={sessionId} finish={finish} />
      )}
    </section>
  );
}

function CodeImage({ payload, label }: { payload: string; label: string }) {
  const { t } = useTranslation();
  const src = useMemo(() => {
    try {
      return (
        "data:image/svg+xml," +
        encodeURIComponent(renderSVG(payload, { border: 4 }))
      );
    } catch (error) {
      if (error instanceof RangeError) return null;
      throw error;
    }
  }, [payload]);
  if (src === null) return <Alert tone="warning">{t("pay.codeFailed")}</Alert>;
  return (
    <img
      src={src}
      className="mx-auto size-48 rounded-control bg-white"
      alt={label}
    />
  );
}

function Cashier({
  sessionId,
  id,
  finish,
}: {
  sessionId: string;
  id: string;
  finish: (result: PayOrder | null) => void;
}) {
  const { t, i18n } = useTranslation();
  const [confirm, setConfirm] = useState(false);
  const { order, voucher, error, confirming, pending, run } = useCashier(
    sessionId,
    id,
    finish,
  );
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open)
          finish(order !== null && order.state === "CLOSING" ? order : null);
      }}
    >
      <DialogContent
        aria-describedby={undefined}
        className="flex max-h-[90vh] flex-col"
      >
        <DialogHeader>
          <DialogTitle>{t("pay.cashier")}</DialogTitle>
        </DialogHeader>
        <ScrollArea className="min-h-0 flex-1">
          <div className="space-y-4">
            {error !== null && <IpcErrorMessage error={error} />}
            {order === null ? (
              pending ? (
                <Loading />
              ) : (
                <Button onClick={() => void run("get")}>
                  {t("pay.retry")}
                </Button>
              )
            ) : (
              <>
                <div className="space-y-1 text-center">
                  <p className="break-all font-medium">{order.subject}</p>
                  <p className="text-3xl font-semibold tabular-nums">
                    {amount(order.amountFen)}
                  </p>
                  <p className="text-sm text-muted-foreground">
                    {t("pay.deadline", {
                      time: formatDateTime(order.expiresAt, i18n.language),
                    })}
                  </p>
                </div>
                {order.canSubmit && !expired(order) && !confirming ? (
                  <div className="space-y-2">
                    <h3 className="text-sm text-muted-foreground">
                      {t("pay.choose")}
                    </h3>
                    {order.products.map((product) => (
                      <Button
                        className="w-full"
                        variant="outline"
                        key={product}
                        disabled={pending}
                        onClick={() => void run(product)}
                      >
                        {t(`pay.product.${product}`)}
                      </Button>
                    ))}
                  </div>
                ) : (
                  <>
                    {voucher !== null &&
                      (voucher.action === "QR" ||
                        voucher.action === "MOCK") && (
                        <div className="space-y-2 text-center">
                          <CodeImage
                            payload={voucher.payload}
                            label={t(`pay.product.${order.product}`)}
                          />
                          <p className="text-sm">
                            {t(
                              voucher.action === "MOCK"
                                ? "pay.mockHint"
                                : "pay.scan",
                            )}
                          </p>
                        </div>
                      )}
                    {voucher !== null && voucher.action === "URL" && (
                      <Alert>{t("pay.opened")}</Alert>
                    )}
                    <div className="space-y-1 text-center" role="status">
                      <Badge tone={order.reviewRequired ? "warning" : "info"}>
                        {t(status(order, confirming))}
                      </Badge>
                      {order.reviewRequired &&
                        (order.state === "REFUNDING" ||
                          order.state === "REFUNDED") && (
                          <p>{t(`pay.state.${order.state}`)}</p>
                        )}
                      {confirming && (
                        <p className="text-sm text-muted-foreground">
                          {t("pay.poll")}
                        </p>
                      )}
                      {!confirming &&
                        order.state === "OPEN" &&
                        !order.reviewRequired &&
                        !expired(order) && <p>{t("pay.unavailable")}</p>}
                    </div>
                  </>
                )}
                <div className="flex flex-wrap items-center justify-end gap-2">
                  {order.canClose && (
                    <Button
                      className="mr-auto"
                      variant="ghost"
                      disabled={pending}
                      onClick={() => setConfirm(true)}
                    >
                      {t("pay.cancel")}
                    </Button>
                  )}
                  {confirming && (
                    <Button disabled={pending} onClick={() => void run("sync")}>
                      {t(
                        order.state === "CLOSING" ? "pay.refresh" : "pay.paid",
                      )}
                    </Button>
                  )}
                </div>
                <ConfirmDialog
                  open={confirm && order.canClose}
                  onOpenChange={setConfirm}
                  tone="destructive"
                  title={t("pay.cancelTitle")}
                  description={t("pay.cancelHint", {
                    subject: order.subject,
                    amount: amount(order.amountFen),
                  })}
                  confirmLabel={t("pay.confirmCancel")}
                  cancelLabel={t("pay.keep")}
                  pending={pending}
                  onConfirm={() => {
                    setConfirm(false);
                    return run("close");
                  }}
                />
              </>
            )}
          </div>
        </ScrollArea>
      </DialogContent>
    </Dialog>
  );
}
