import { useIsMutating } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  readSessionId,
  serverLogoutKey,
  useServerSession,
} from "@/core/server-session";
import { Alert, Button, ConfirmDialog } from "@/kit";
import type { IpcError } from "@/lib/generated/IpcError";
import { matchesSku, type Pending, useIntent } from "./pending";

export function useMember() {
  const id = readSessionId(useServerSession().data);
  const exiting = useIsMutating({
    mutationKey: serverLogoutKey,
    predicate: (m) => m.state.context === id,
  });
  return exiting > 0 ? null : id;
}

export function money(fen: number) {
  return `¥${(fen / 100).toFixed(2)}`;
}

export function TradeError({ error }: { error: IpcError | DOMException }) {
  const { t, i18n } = useTranslation();
  if (error instanceof DOMException)
    return <Alert tone="danger">{t("trade.storageFailed")}</Alert>;
  const code = error.params.serverCode;
  const translation = `trade.error.${code}`;
  return (
    <IpcErrorMessage
      error={error}
      message={
        code !== undefined && i18n.exists(translation)
          ? t(translation)
          : undefined
      }
    />
  );
}

type Intent = ReturnType<typeof useIntent>;

export function TradeReminder() {
  const id = useMember();
  return id === null ? null : <Reminder key={id} sessionId={id} />;
}

// 随已登录会员装配，即使先进入首页，也会核对上次留下的编号。
function Reminder({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const location = useLocation();
  const { data, storageFailed } = useIntent(sessionId);
  if (location.pathname.startsWith("/trade")) return null;
  const notice = data?.notices[0];
  const item = data?.items[0];
  if (!notice && !item && !storageFailed) return null;
  return (
    <Button
      variant="ghost"
      onClick={() =>
        void navigate("/trade/orders", {
          state: notice ? { sessionId, id: notice.id } : null,
        })
      }
    >
      {storageFailed
        ? t("trade.storageFailed")
        : notice
          ? t(`trade.${notice.kind}`)
          : item?.phase === "empty"
            ? t("trade.missing")
            : t("trade.pending")}
    </Button>
  );
}

export function Recovery({
  intent,
  skuId,
  orderId,
}: {
  intent: Intent;
  skuId?: string;
  orderId?: string;
}) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [folded, setFolded] = useState<string[]>([]);
  const [clearing, setClearing] = useState<Pending | null>(null);
  const { sessionId, data, execute } = intent;
  const view = (id: string) =>
    void navigate("/trade/orders", { state: { sessionId, id } });
  if (intent.storageFailed)
    return <Alert tone="danger">{t("trade.storageFailed")}</Alert>;
  if (!data) return null;
  return (
    <>
      {orderId === undefined &&
        data.notices.map(({ id, kind }) => (
          <Alert key={id} tone="success">
            {t(`trade.${kind}`)}
            <Button variant="link" onClick={() => view(id)}>
              {t("trade.viewOriginal")}
            </Button>
          </Alert>
        ))}
      {data.items.map((item) => {
        if (orderId !== undefined && item.orderId !== orderId) return null;
        if (skuId !== undefined && !matchesSku(item, skuId)) return null;
        const { key, original, phase } = item;
        const refundId = item.orderId;
        const input = original?.input;
        const empty = phase === "empty" || phase === "changed";
        const busy =
          phase === "sending" || phase === "checking" || phase === "restored";
        return (
          <Alert key={key} tone="warning">
            <div className="space-y-2">
              <div className="font-medium">
                {refundId !== null
                  ? t("trade.pendingRefund", { id: refundId })
                  : skuId !== undefined && original
                    ? t("trade.sameSku")
                    : t("trade.pendingOrder")}
              </div>
              {original && (
                <p>
                  {original.label}
                  {input &&
                    "skuId" in input &&
                    ` · ${money(input.expectedUnitPriceFen * input.quantity)}`}
                </p>
              )}
              {refundId !== null && refundId !== orderId ? (
                <Button variant="link" onClick={() => view(refundId)}>
                  {t("trade.related")}
                </Button>
              ) : folded.includes(key) ? (
                <Button
                  variant="link"
                  onClick={() => setFolded(folded.filter((k) => k !== key))}
                >
                  {t("trade.resume")}
                </Button>
              ) : (
                <>
                  <p className="break-all text-sm">
                    {t(refundId === null ? "trade.orderNo" : "trade.refundNo", {
                      no: key,
                    })}
                  </p>
                  {busy ? (
                    <p>
                      {t(
                        phase === "sending"
                          ? "trade.submitting"
                          : "trade.checking",
                      )}
                    </p>
                  ) : (
                    <>
                      <p>{t(empty ? "trade.missing" : "trade.uncertain")}</p>
                      {!original && <p>{t("trade.noOriginal")}</p>}
                      <div className="flex flex-wrap gap-2">
                        <Button
                          variant="outline"
                          onClick={() => execute(item, "check")}
                        >
                          {t("trade.verify")}
                        </Button>
                        {phase === "empty" && original && (
                          <Button onClick={() => execute(item, "resend")}>
                            {t("trade.resend")}
                          </Button>
                        )}
                        {empty && (
                          <Button
                            variant="ghost"
                            onClick={() => setClearing(item)}
                          >
                            {t("trade.clear")}
                          </Button>
                        )}
                        <Button
                          variant="ghost"
                          onClick={() => setFolded([...folded, key])}
                        >
                          {t("trade.later")}
                        </Button>
                      </div>
                    </>
                  )}
                </>
              )}
            </div>
          </Alert>
        );
      })}
      {clearing && (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) setClearing(null);
          }}
          title={t("trade.clearTitle")}
          description={t("trade.clearHint")}
          tone="destructive"
          confirmLabel={t("trade.clearConfirm")}
          cancelLabel={t("trade.back")}
          onConfirm={() => {
            execute(clearing, "clear");
            setClearing(null);
          }}
        />
      )}
    </>
  );
}
