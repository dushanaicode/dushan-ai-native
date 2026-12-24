import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";
import {
  Badge,
  Button,
  Card,
  CardContent,
  EmptyState,
  FormField,
  Icon,
  Input,
  Loading,
  PageHeader,
  Pagination,
  Textarea,
} from "@/kit";
import { tradeProductGet, tradeProductPage } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { TradeProduct } from "@/lib/generated/TradeProduct";
import type { TradeProductDetail } from "@/lib/generated/TradeProductDetail";
import type { TradeProductPage } from "@/lib/generated/TradeProductPage";
import type { TradeSku } from "@/lib/generated/TradeSku";
import { matchesSku, requestKey, useIntent } from "./pending";
import { money, Recovery, TradeError, useMember } from "./shared";

const PAGE_SIZE = 9;

export function ProductsPage() {
  const id = useMember();
  const location = useLocation();
  return id === null ? null : (
    <Catalog key={`${id}:${location.key}`} sessionId={id} />
  );
}

function ProductImage({ item }: { item: TradeProduct }) {
  const { t } = useTranslation();
  return (
    <div className="flex aspect-[5/3] items-center justify-center rounded-lg bg-muted text-sm text-muted-foreground">
      {item.image === null ? (
        <span>{t("trade.noImage")}</span>
      ) : (
        <img
          alt={item.name}
          className="size-full rounded-lg object-cover"
          src={item.image}
        />
      )}
    </div>
  );
}

function Catalog({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [page, setPage] = useState(1);
  const [selected, select] = useState<string | null>(null);
  const intent = useIntent(
    sessionId,
    (id) =>
      void navigate("/trade/orders", {
        state: { sessionId, id, checkout: true },
      }),
  );
  const list = useQuery<TradeProductPage, IpcError>({
    queryKey: ["trade", sessionId, "products", page],
    gcTime: 0,
    enabled: selected === null,
    queryFn: async ({ signal }) => {
      const result = await tradeProductPage({
        sessionId,
        page,
        pageSize: PAGE_SIZE,
      });
      signal.throwIfAborted();
      return result;
    },
  });
  function back() {
    select(null);
    intent.reset();
  }
  if (selected !== null)
    return (
      <Product
        key={selected}
        sessionId={sessionId}
        id={selected}
        back={back}
        intent={intent}
      />
    );
  const data = list.data;
  return (
    <section className="mx-auto max-w-6xl space-y-5 p-page">
      <PageHeader
        title={t("nav.trade")}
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
      {intent.error !== null && <TradeError error={intent.error} />}
      <Recovery intent={intent} />
      {list.isPending && <Loading />}
      {list.isError && <TradeError error={list.error} />}
      {data !== undefined && !list.isError && (
        <>
          {data.items.length === 0 && (
            <EmptyState title={t("trade.noProducts")} />
          )}
          <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
            {data.items.map((item) => (
              <Card key={item.id} className="relative">
                <CardContent className="flex h-full flex-col gap-3">
                  <ProductImage item={item} />
                  <div className="flex items-center justify-between gap-2 text-sm text-muted-foreground">
                    <span className="truncate">{item.categoryName}</span>
                    <Badge
                      className="shrink-0"
                      tone={item.inStock ? "success" : "neutral"}
                    >
                      {t(item.inStock ? "trade.stock" : "trade.soldOut")}
                    </Badge>
                  </div>
                  <h2 className="break-words text-lg font-semibold">
                    {item.name}
                  </h2>
                  <div className="mt-auto flex flex-wrap items-center justify-between gap-2">
                    <span className="text-lg font-semibold tabular-nums">
                      {money(item.minPriceFen)}
                      {item.maxPriceFen !== item.minPriceFen &&
                        ` – ${money(item.maxPriceFen)}`}
                    </span>
                    <Button
                      variant="outline"
                      className="after:absolute after:inset-0"
                      onClick={() => {
                        intent.reset();
                        select(item.id);
                      }}
                    >
                      {t("trade.view")}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
          {(page > 1 || data.total > PAGE_SIZE) && (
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

type Purchase = ReturnType<typeof useIntent>;
function Product({
  sessionId,
  id,
  back,
  intent,
}: {
  sessionId: string;
  id: string;
  back: () => void;
  intent: Purchase;
}) {
  const { t } = useTranslation();
  const detail = useQuery<TradeProductDetail, IpcError>({
    queryKey: ["trade", sessionId, "product", id],
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const result = await tradeProductGet({ sessionId, id });
      signal.throwIfAborted();
      return result;
    },
  });
  return (
    <section className="mx-auto max-w-5xl space-y-5 p-page">
      <PageHeader
        title={t("trade.product")}
        leading={
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("nav.trade")}
            onClick={back}
          >
            <Icon iconId="back" />
          </Button>
        }
        actions={
          <Button
            variant="outline"
            disabled={detail.isFetching || intent.busy}
            onClick={() => {
              intent.reset();
              void detail.refetch();
            }}
          >
            {t("trade.refresh")}
          </Button>
        }
      />
      {detail.isPending && <Loading />}
      {detail.isError && <TradeError error={detail.error} />}
      {intent.error !== null && <TradeError error={intent.error} />}
      {detail.data !== undefined && !detail.isError && (
        <PurchaseForm
          key={detail.data.spuVersion}
          item={detail.data}
          sessionId={sessionId}
          intent={intent}
          refreshing={detail.isFetching}
        />
      )}
    </section>
  );
}

function PurchaseForm({
  item,
  sessionId,
  intent,
  refreshing,
}: {
  item: TradeProductDetail;
  sessionId: string;
  intent: Purchase;
  refreshing: boolean;
}) {
  const { t } = useTranslation();
  const [sku, choose] = useState(() => item.skus.find((s) => s.inStock));
  const [draft, setDraft] = useState("1");
  const quantity = /^[1-9][0-9]?$/.test(draft) ? Number(draft) : null;
  const [name, setName] = useState("");
  const [mobile, setMobile] = useState("");
  const [address, setAddress] = useState("");
  const [target, setTarget] = useState("");
  const manual = item.fulfillmentType === "MANUAL";
  const amount =
    sku !== undefined && quantity !== null ? sku.priceFen * quantity : null;
  const valid =
    amount !== null &&
    amount <= 9999999999 &&
    item.inStock &&
    sku?.inStock === true &&
    (manual
      ? target.trim() !== ""
      : name.trim() !== "" && mobile.trim() !== "" && address.trim() !== "");
  const locked = intent.busy || refreshing || intent.changed;
  const waiting =
    intent.data === undefined ||
    (sku !== undefined && intent.data.items.some((p) => matchesSku(p, sku.id)));
  function label(s: TradeSku) {
    return s.specs.length === 0
      ? t("trade.standard")
      : s.specs.map((p) => `${p.propertyName} · ${p.valueName}`).join(" / ");
  }
  function confirm() {
    if (!valid || locked || waiting || sku === undefined || quantity === null)
      return;
    intent.run(
      {
        sessionId,
        requestKey: requestKey(),
        spuId: item.id,
        skuId: sku.id,
        spuVersion: item.spuVersion,
        quantity,
        expectedUnitPriceFen: sku.priceFen,
        fulfillmentType: item.fulfillmentType,
        deliveryTarget: manual ? target.trim() : null,
        receiver: manual
          ? null
          : {
              name: name.trim(),
              mobile: mobile.trim(),
              fullAddress: address.trim(),
            },
      },
      `${item.name} · ${label(sku)} × ${quantity}`,
    );
  }
  return (
    <div className="grid items-start gap-6 md:grid-cols-2">
      <div className="min-w-0 space-y-4">
        <ProductImage item={item} />
        <div className="flex items-center gap-2">
          <Badge tone="info">{t(`trade.mode.${item.fulfillmentType}`)}</Badge>
          <span className="text-sm text-muted-foreground">
            {item.categoryName}
          </span>
        </div>
        <h2 className="break-words text-2xl font-semibold">{item.name}</h2>
        {item.description !== null && (
          <p className="whitespace-pre-wrap break-words leading-relaxed text-muted-foreground">
            {item.description}
          </p>
        )}
        <Recovery intent={intent} skuId={sku?.id} />
      </div>
      <Card>
        <CardContent className="space-y-5">
          <div className="space-y-2">
            <h3 className="font-semibold">{t("trade.spec")}</h3>
            {item.skus.map((s) => (
              <Button
                key={s.id}
                variant={s === sku ? "secondary" : "outline"}
                aria-pressed={s === sku}
                className="h-auto w-full justify-between gap-3 whitespace-normal py-3 aria-pressed:border-primary"
                disabled={!s.inStock || locked}
                onClick={() => {
                  intent.reset();
                  choose(s);
                }}
              >
                <span className="flex-1 break-words text-left">{label(s)}</span>
                <span>{money(s.priceFen)}</span>
                <span className="shrink-0 text-xs">
                  {t(s.inStock ? "trade.stock" : "trade.soldOut")}
                </span>
              </Button>
            ))}
          </div>
          <FormField
            label={t("trade.quantity")}
            orientation="horizontal"
            error={quantity === null ? t("trade.invalidQuantity") : undefined}
          >
            {(control) => (
              <Input
                {...control}
                className="w-28"
                inputMode="numeric"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                disabled={manual || locked}
              />
            )}
          </FormField>
          <div className="space-y-4 border-t pt-4">
            <h3 className="font-semibold">
              {t(manual ? "trade.activation" : "trade.shipping")}
            </h3>
            {manual ? (
              <FormField
                required
                label={t("trade.target")}
                description={t("trade.targetHint")}
              >
                {(control) => (
                  <Input
                    {...control}
                    autoComplete="off"
                    maxLength={128}
                    disabled={locked}
                    value={target}
                    onChange={(e) => setTarget(e.target.value)}
                  />
                )}
              </FormField>
            ) : (
              <>
                <div className="grid gap-4 sm:grid-cols-2">
                  <FormField required label={t("trade.name")}>
                    {(control) => (
                      <Input
                        {...control}
                        autoComplete="off"
                        maxLength={32}
                        disabled={locked}
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                      />
                    )}
                  </FormField>
                  <FormField required label={t("trade.mobile")}>
                    {(control) => (
                      <Input
                        {...control}
                        autoComplete="off"
                        type="tel"
                        maxLength={32}
                        disabled={locked}
                        value={mobile}
                        onChange={(e) => setMobile(e.target.value)}
                      />
                    )}
                  </FormField>
                </div>
                <FormField required label={t("trade.address")}>
                  {(control) => (
                    <Textarea
                      {...control}
                      autoComplete="off"
                      maxLength={512}
                      rows={2}
                      placeholder={t("trade.addressHint")}
                      disabled={locked}
                      value={address}
                      onChange={(e) => setAddress(e.target.value)}
                    />
                  )}
                </FormField>
              </>
            )}
          </div>
          <div className="flex items-center justify-between border-t pt-4">
            <span>{t("trade.total")}</span>
            <strong className="text-2xl tabular-nums">
              {amount === null ? "—" : money(amount)}
            </strong>
          </div>
          {amount !== null && amount > 9999999999 && (
            <p role="alert">{t("trade.limit")}</p>
          )}
          <Button
            className="w-full"
            disabled={!valid || locked || waiting}
            onClick={confirm}
          >
            {t("trade.confirm")}
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
