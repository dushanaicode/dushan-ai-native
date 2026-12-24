import { useTranslation } from "react-i18next";
import { Badge, Card, CardContent } from "@/kit";
import { formatDateTime } from "@/lib/datetime";
import type { TradeOrderDetail } from "@/lib/generated/TradeOrderDetail";
import type { TradeRefund } from "@/lib/generated/TradeRefund";
import { money } from "./shared";

function progress(refund: TradeRefund) {
  if (refund.state === "APPROVED" && refund.payRefundState !== null)
    return `trade.payout.${refund.payRefundState}`;
  return `trade.refund.${refund.state}`;
}

// 会员端只展示本人可见的时间节点，不读取员工操作日志。
function timeline(order: TradeOrderDetail) {
  const items: { at: string; label: string; key: string }[] = [];
  function add(at: string | null, label: string, id = "") {
    if (at !== null) items.push({ at, label, key: label + id });
  }
  add(order.createTime, "created");
  add(order.paidAt, "paid");
  add(order.shippedAt, "shipped");
  add(
    order.completedAt,
    order.fulfillmentType === "MANUAL" ? "activated" : "received",
  );
  add(order.cancelledAt, "cancelled");
  for (const refund of [...order.refunds].reverse()) {
    add(refund.createTime, "requested", refund.id);
    add(
      refund.reviewedAt,
      refund.state === "REJECTED" ? "rejected" : "approved",
      refund.id,
    );
    add(refund.refundedAt, "refunded", refund.id);
  }
  return items.sort((a, b) => a.at.localeCompare(b.at));
}

export function OrderHistory({ order }: { order: TradeOrderDetail }) {
  const { t, i18n } = useTranslation();
  const date = (value: string) => formatDateTime(value, i18n.language);
  const receiver = order.receiver;
  return (
    <div className="grid items-start gap-5 md:grid-cols-2">
      <div className="min-w-0 space-y-5">
        <Card>
          <CardContent className="space-y-2 break-words">
            <h3 className="font-semibold">
              {t(
                order.fulfillmentType === "MANUAL"
                  ? "trade.activation"
                  : "trade.shipping",
              )}
            </h3>
            {receiver !== null && (
              <>
                <p>
                  {receiver.name} · {receiver.mobile}
                </p>
                <p className="text-sm text-muted-foreground">
                  {receiver.fullAddress}
                </p>
              </>
            )}
            {order.deliveryTarget !== null && (
              <p>
                {t("trade.target")} · {order.deliveryTarget}
              </p>
            )}
            {order.deliveryNote !== null && <p>{order.deliveryNote}</p>}
            {order.trackingNo !== null && (
              <p className="border-t pt-3">
                {order.carrier} · {order.trackingNo}
              </p>
            )}
            {order.state === "SHIPPED" &&
              order.canReceive &&
              order.autoReceiveAt !== null && (
                <p className="text-sm text-muted-foreground">
                  {t("trade.auto", { time: date(order.autoReceiveAt) })}
                </p>
              )}
          </CardContent>
        </Card>
        {order.refunds.map((refund) => (
          <Card key={refund.id}>
            <CardContent className="space-y-2 break-words text-sm">
              <div className="flex items-center justify-between gap-2">
                <Badge tone={refund.state === "REJECTED" ? "warning" : "info"}>
                  {t(progress(refund))}
                </Badge>
                <strong>{money(refund.amountFen)}</strong>
              </div>
              <p className="break-all text-xs text-muted-foreground">
                {t("trade.refundNo", { no: refund.bizRefundNo })}
              </p>
              <p>
                {t("trade.reason")} · {refund.reason}
              </p>
              {refund.state === "REJECTED" && (
                <p className="text-warning">
                  {t("trade.rejection")} · {refund.reviewNote}
                </p>
              )}
            </CardContent>
          </Card>
        ))}
      </div>
      <Card>
        <CardContent className="space-y-4">
          <h3 className="font-semibold">{t("trade.timeline")}</h3>
          <ol className="ml-1 border-l pl-4">
            {timeline(order).map((item) => (
              <li
                className="relative flex flex-wrap items-center justify-between gap-2 pb-4 text-sm last:pb-0"
                key={item.key}
              >
                <span className="absolute -left-5 top-1.5 size-2 rounded-full bg-primary" />
                <span>{t(`trade.event.${item.label}`)}</span>
                <time className="tabular-nums text-muted-foreground">
                  {date(item.at)}
                </time>
              </li>
            ))}
          </ol>
        </CardContent>
      </Card>
    </div>
  );
}
