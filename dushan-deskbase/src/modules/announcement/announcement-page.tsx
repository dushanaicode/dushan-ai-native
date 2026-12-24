import { skipToken, useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  Badge,
  type BadgeProps,
  Button,
  DataTable,
  type DataTableColumn,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  EmptyState,
  ErrorView,
  Input,
  Loading,
  PageHeader,
  Pagination,
  RichText,
  ScrollArea,
} from "@/kit";
import { formatDateTime } from "@/lib/datetime";
import type { AnnouncementItem } from "@/lib/generated/AnnouncementItem";
import type { AnnouncementPageResult } from "@/lib/generated/AnnouncementPageResult";
import { announcementGet, announcementPage } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";

const PAGE_SIZE = 20;

type BadgeTone = NonNullable<BadgeProps["tone"]>;

function categoryMeta(category: number): { labelKey: string; tone: BadgeTone } {
  switch (category) {
    case 1:
      return { labelKey: "announcement.category.maintenance", tone: "warning" };
    case 2:
      return { labelKey: "announcement.category.release", tone: "info" };
    case 3:
      return { labelKey: "announcement.category.policy", tone: "primary" };
    default:
      return { labelKey: "announcement.category.unknown", tone: "neutral" };
  }
}

function statusMeta(status: number): { labelKey: string; tone: BadgeTone } {
  switch (status) {
    case 0:
      return { labelKey: "announcement.status.draft", tone: "neutral" };
    case 1:
      return { labelKey: "announcement.status.scheduled", tone: "info" };
    case 2:
      return { labelKey: "announcement.status.published", tone: "success" };
    case 3:
      return { labelKey: "announcement.status.expired", tone: "warning" };
    default:
      return { labelKey: "announcement.status.unknown", tone: "neutral" };
  }
}

function formatAnnouncementTime(
  value: string | null | undefined,
  language: string,
) {
  return formatDateTime(value, language, { fallback: "—" });
}

export function AnnouncementPage() {
  const { t, i18n } = useTranslation();
  const [page, setPage] = useState(1);
  const [keyword, setKeyword] = useState("");
  const [submittedTitle, setSubmittedTitle] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const list = useQuery<AnnouncementPageResult, IpcError>({
    queryKey: ["announcement", "page", page, PAGE_SIZE, submittedTitle],
    queryFn: async ({ signal }) => {
      const result = await announcementPage({
        page,
        pageSize: PAGE_SIZE,
        title: submittedTitle || undefined,
      });
      signal.throwIfAborted();
      return result;
    },
  });

  const detail = useQuery<AnnouncementItem, IpcError>({
    queryKey: ["announcement", "detail", selectedId],
    queryFn:
      selectedId === null
        ? skipToken
        : async ({ signal }) => {
            const result = await announcementGet({ id: selectedId });
            signal.throwIfAborted();
            return result;
          },
  });

  const columns = useMemo<DataTableColumn<AnnouncementItem>[]>(
    () => [
      {
        id: "title",
        header: t("announcement.column.title"),
        rowHeader: true,
        className: "max-w-72",
        cell: (row) => (
          <div className="flex items-center gap-2">
            {row.isTop && (
              <Badge tone="primary" className="shrink-0">
                {t("announcement.pinned")}
              </Badge>
            )}
            <button
              type="button"
              className="truncate text-left font-medium hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => setSelectedId(row.id)}
            >
              {row.title}
            </button>
          </div>
        ),
      },
      {
        id: "category",
        header: t("announcement.column.category"),
        className: "whitespace-nowrap",
        cell: (row) => {
          const meta = categoryMeta(row.category);
          return (
            <Badge tone={meta.tone} className="whitespace-nowrap">
              {t(meta.labelKey)}
            </Badge>
          );
        },
      },
      {
        id: "status",
        header: t("announcement.column.status"),
        cell: (row) => {
          const meta = statusMeta(row.status);
          return <Badge tone={meta.tone}>{t(meta.labelKey)}</Badge>;
        },
      },
      {
        id: "publisher",
        header: t("announcement.column.publisher"),
        cell: (row) => row.publisher,
      },
      {
        id: "publishTime",
        header: t("announcement.column.publishTime"),
        className: "whitespace-nowrap",
        cell: (row) => formatAnnouncementTime(row.publishTime, i18n.language),
      },
      {
        id: "actions",
        header: t("announcement.column.actions"),
        align: "end",
        cell: (row) => (
          <Button
            type="button"
            variant="ghost"
            onClick={() => setSelectedId(row.id)}
          >
            {t("announcement.viewDetail")}
          </Button>
        ),
      },
    ],
    [i18n.language, t],
  );

  const detailCategory = detail.data
    ? categoryMeta(detail.data.category)
    : null;
  const detailStatus = detail.data ? statusMeta(detail.data.status) : null;

  return (
    <section className="mx-auto max-w-6xl space-y-6 p-page">
      <PageHeader
        title={t("announcement.title")}
        description={t("announcement.description")}
      />

      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          setPage(1);
          setSubmittedTitle(keyword.trim());
        }}
      >
        <Input
          className="max-w-sm"
          value={keyword}
          onChange={(event) => setKeyword(event.target.value)}
          aria-label={t("announcement.searchLabel")}
          placeholder={t("announcement.searchPlaceholder")}
        />
        <Button type="submit" disabled={list.isFetching}>
          {t("announcement.search")}
        </Button>
        {(keyword !== "" || submittedTitle !== "") && (
          <Button
            type="button"
            variant="outline"
            disabled={list.isFetching}
            onClick={() => {
              setKeyword("");
              setSubmittedTitle("");
              setPage(1);
            }}
          >
            {t("announcement.reset")}
          </Button>
        )}
      </form>

      <DataTable
        caption={t("announcement.title")}
        columns={columns}
        rows={list.data?.items}
        getRowId={(row) => row.id}
        refreshing={list.isFetching}
        filtered={submittedTitle !== ""}
        emptyView={<EmptyState title={t("announcement.empty")} />}
        noMatchView={<EmptyState title={t("announcement.noMatch")} />}
        errorView={
          list.isError ? (
            <ErrorView
              message={t(`errors.${list.error.code}`, list.error.params)}
              detail={t("error.traceId", { traceId: list.error.traceId })}
              onRetry={() => void list.refetch()}
              retrying={list.isFetching}
            />
          ) : undefined
        }
      />

      {list.data && (
        <div className="flex justify-end">
          <Pagination
            page={page}
            pageSize={PAGE_SIZE}
            total={list.data.total}
            disabled={list.isFetching}
            onPageChange={setPage}
          />
        </div>
      )}

      <Dialog
        open={selectedId !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedId(null);
        }}
      >
        <DialogContent
          aria-describedby={undefined}
          className="flex max-h-[85vh] flex-col sm:max-w-2xl"
        >
          <DialogHeader>
            <DialogTitle>
              {detail.data?.title ?? t("announcement.detailTitle")}
            </DialogTitle>
          </DialogHeader>
          <ScrollArea className="min-h-0 flex-1">
            {detail.isPending ? (
              <Loading label={t("announcement.detailLoading")} />
            ) : detail.isError ? (
              <IpcErrorMessage error={detail.error} />
            ) : detail.data ? (
              <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                  {detail.data.isTop && (
                    <Badge tone="primary">{t("announcement.pinned")}</Badge>
                  )}
                  {detailCategory && (
                    <Badge tone={detailCategory.tone}>
                      {t(detailCategory.labelKey)}
                    </Badge>
                  )}
                  {detailStatus && (
                    <Badge tone={detailStatus.tone}>
                      {t(detailStatus.labelKey)}
                    </Badge>
                  )}
                  <span>
                    {t("announcement.detailPublisher", {
                      name: detail.data.publisher,
                    })}
                  </span>
                  {detail.data.publishTime && (
                    <span>
                      {t("announcement.detailPublishTime", {
                        time: formatAnnouncementTime(
                          detail.data.publishTime,
                          i18n.language,
                        ),
                      })}
                    </span>
                  )}
                  {detail.data.expireTime && (
                    <span>
                      {t("announcement.detailExpireTime", {
                        time: formatAnnouncementTime(
                          detail.data.expireTime,
                          i18n.language,
                        ),
                      })}
                    </span>
                  )}
                </div>
                <RichText content={detail.data.content} />
              </div>
            ) : null}
          </ScrollArea>
        </DialogContent>
      </Dialog>
    </section>
  );
}
