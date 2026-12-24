import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  activeServerSessionId,
  isCurrentServerSession,
} from "@/core/server-session";
import {
  Badge,
  type BadgeProps,
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  EmptyState,
  ErrorView,
  ICONS,
  Input,
  type KeyValueItem,
  KeyValueList,
  Loading,
  PageHeader,
  Pagination,
  RichText,
  ScrollArea,
  ToggleGroup,
  ToggleGroupItem,
} from "@/kit";
import { formatDateTime, requireServerDateTime } from "@/lib/datetime";
import type { InboxMessage } from "@/lib/generated/InboxMessage";
import { cn } from "@/lib/utils";
import {
  type InboxReadFilter,
  useInboxDetail,
  useInboxList,
  useInboxMarkAllRead,
  useInboxMarkRead,
  useInboxScope,
  useInboxUnreadCount,
} from "./inbox-queries";

const PAGE_SIZE = 20;

type NoticeTypeMeta = {
  labelKey: string;
  tone: NonNullable<BadgeProps["tone"]>;
};

function noticeTypeMeta(noticeType: number): NoticeTypeMeta {
  switch (noticeType) {
    case 1:
      return { labelKey: "inbox.type.system", tone: "info" };
    case 2:
      return { labelKey: "inbox.type.user", tone: "neutral" };
    case 3:
      return { labelKey: "inbox.type.task", tone: "primary" };
    case 4:
      return { labelKey: "inbox.type.message", tone: "success" };
    case 5:
      return { labelKey: "inbox.type.warning", tone: "warning" };
    default:
      return { labelKey: "inbox.type.other", tone: "neutral" };
  }
}

function publisherName(message: InboxMessage, fallback: string): string {
  const nickname = message.publisherInfo?.nickname?.trim();
  return nickname || fallback;
}

function InboxMessageRow({
  message,
  markPending,
  onOpen,
  onMarkRead,
}: {
  message: InboxMessage;
  markPending: boolean;
  onOpen: (message: InboxMessage) => void;
  onMarkRead: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const typeMeta = noticeTypeMeta(message.noticeType);
  const sender = publisherName(message, t("inbox.publisher.system"));

  return (
    <li
      className={cn(
        "flex flex-wrap items-center gap-3 p-4 transition-colors",
        !message.readStatus && "bg-accent/40",
      )}
    >
      <button
        type="button"
        className="min-w-0 flex-1 space-y-2 rounded text-left hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onClick={() => onOpen(message)}
      >
        <div className="flex flex-wrap items-center gap-2">
          {!message.readStatus && (
            <span
              aria-hidden="true"
              className="size-2 shrink-0 rounded-full bg-primary"
            />
          )}
          <span
            className={cn(
              "min-w-0 break-words text-body",
              message.readStatus ? "font-normal" : "font-semibold",
            )}
          >
            {message.noticeTitle}
          </span>
          <Badge tone={typeMeta.tone}>{t(typeMeta.labelKey)}</Badge>
          <Badge tone={message.readStatus ? "neutral" : "primary"}>
            {message.readStatus
              ? t("inbox.status.read")
              : t("inbox.status.unread")}
          </Badge>
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span>{sender}</span>
          <time
            dateTime={requireServerDateTime(message.createTime).toISOString()}
          >
            {formatDateTime(message.createTime, i18n.language)}
          </time>
        </div>
      </button>
      <div className="flex shrink-0 items-center gap-2">
        <Button type="button" variant="ghost" onClick={() => onOpen(message)}>
          {t("inbox.action.view")}
        </Button>
        {!message.readStatus && (
          <Button
            type="button"
            variant="outline"
            disabled={markPending}
            onClick={() => onMarkRead(message.id)}
          >
            {t("inbox.action.markRead")}
          </Button>
        )}
      </div>
    </li>
  );
}

function InboxDetailDialog({
  messageId,
  markPending,
  onClose,
  onMarkRead,
}: {
  messageId: string | null;
  markPending: boolean;
  onClose: () => void;
  onMarkRead: (id: string) => void;
}) {
  const { t, i18n } = useTranslation();
  const detail = useInboxDetail(messageId);
  const message = detail.data ?? null;
  const typeMeta = message ? noticeTypeMeta(message.noticeType) : null;

  const metadata: KeyValueItem[] = message
    ? [
        {
          key: "type",
          label: t("inbox.detail.type"),
          value: typeMeta ? (
            <Badge tone={typeMeta.tone}>{t(typeMeta.labelKey)}</Badge>
          ) : null,
        },
        {
          key: "status",
          label: t("inbox.detail.status"),
          value: (
            <Badge tone={message.readStatus ? "neutral" : "primary"}>
              {message.readStatus
                ? t("inbox.status.read")
                : t("inbox.status.unread")}
            </Badge>
          ),
        },
        {
          key: "publisher",
          label: t("inbox.detail.publisher"),
          value: publisherName(message, t("inbox.publisher.system")),
        },
        {
          key: "createTime",
          label: t("inbox.detail.createTime"),
          value: formatDateTime(message.createTime, i18n.language),
        },
        {
          key: "readTime",
          label: t("inbox.detail.readTime"),
          value: message.readTime
            ? formatDateTime(message.readTime, i18n.language)
            : t("inbox.detail.unreadYet"),
        },
      ]
    : [];

  return (
    <Dialog
      open={messageId !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogContent className="max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {message?.noticeTitle ?? t("inbox.detail.title")}
          </DialogTitle>
          <DialogDescription>
            {typeMeta ? t(typeMeta.labelKey) : t("inbox.detail.description")}
          </DialogDescription>
        </DialogHeader>
        <ScrollArea className="max-h-[55vh]">
          <div className="space-y-4 pr-2">
            {detail.isPending && <Loading label={t("inbox.detail.loading")} />}
            {detail.isError && <IpcErrorMessage error={detail.error} />}
            {message && (
              <>
                <KeyValueList items={metadata} />
                {message.noticeContent?.trim() ? (
                  <RichText
                    content={message.noticeContent}
                    className="rounded-md border border-border bg-muted/30 p-4"
                  />
                ) : (
                  <p className="text-body text-muted-foreground">
                    {t("inbox.detail.emptyContent")}
                  </p>
                )}
              </>
            )}
          </div>
        </ScrollArea>
        <DialogFooter>
          {message && !message.readStatus && (
            <Button
              type="button"
              disabled={markPending}
              onClick={() => onMarkRead(message.id)}
            >
              {t("inbox.action.markRead")}
            </Button>
          )}
          <Button type="button" variant="outline" onClick={onClose}>
            {t("inbox.detail.close")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function InboxPage() {
  const { active, scopeKey, sessionId } = useInboxScope();
  if (!active || scopeKey === null || sessionId === null) return null;
  return (
    <ActiveInboxPage key={`${sessionId}\0${scopeKey}`} sessionId={sessionId} />
  );
}

function ActiveInboxPage({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [filter, setFilter] = useState<InboxReadFilter>("all");
  const [searchDraft, setSearchDraft] = useState("");
  const [searchTitle, setSearchTitle] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [confirmAllRead, setConfirmAllRead] = useState(false);

  const unread = useInboxUnreadCount();
  const list = useInboxList(page, PAGE_SIZE, filter, searchTitle);
  const markRead = useInboxMarkRead();
  const markAllRead = useInboxMarkAllRead();

  const hasActiveFilter = filter !== "all" || searchTitle.trim().length > 0;
  const actionPending = markRead.isPending || markAllRead.isPending;
  const unreadSummary = unread.isPending
    ? t("inbox.unreadLoading")
    : unread.isError
      ? unread.data !== undefined
        ? t("inbox.unreadFailedStale", { count: unread.data })
        : t("inbox.unreadFailed")
      : unread.data > 0
        ? t("inbox.unreadSummary", { count: unread.data })
        : t("inbox.allReadSummary");
  const canMarkAllRead = unread.isSuccess && unread.data > 0;

  function handleOpenMessage(message: InboxMessage) {
    setSelectedId(message.id);
    if (!message.readStatus && !markRead.isPending) {
      markRead.mutate([message.id]);
    }
  }

  return (
    <section className="mx-auto max-w-4xl space-y-6 p-page">
      <PageHeader
        title={t("inbox.title")}
        description={unreadSummary}
        actions={
          <Button
            type="button"
            variant="outline"
            disabled={!canMarkAllRead || markAllRead.isPending}
            onClick={() => setConfirmAllRead(true)}
          >
            {t("inbox.markAllRead")}
          </Button>
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <ToggleGroup
          type="single"
          aria-label={t("inbox.filter.statusLabel")}
          value={filter}
          onValueChange={(value) => {
            if (value === "all" || value === "unread" || value === "read") {
              setFilter(value);
              setPage(1);
            }
          }}
        >
          <ToggleGroupItem value="all">{t("inbox.filter.all")}</ToggleGroupItem>
          <ToggleGroupItem value="unread">
            {t("inbox.filter.unread")}
          </ToggleGroupItem>
          <ToggleGroupItem value="read">
            {t("inbox.filter.read")}
          </ToggleGroupItem>
        </ToggleGroup>

        <form
          noValidate
          className="flex flex-wrap items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setSearchTitle(searchDraft.trim());
            setPage(1);
          }}
        >
          <Input
            type="search"
            className="w-60"
            aria-label={t("inbox.filter.searchLabel")}
            placeholder={t("inbox.filter.searchPlaceholder")}
            value={searchDraft}
            onChange={(event) => setSearchDraft(event.target.value)}
          />
          <Button type="submit" variant="secondary">
            {t("inbox.filter.search")}
          </Button>
          {(searchDraft.length > 0 || searchTitle.length > 0) && (
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setSearchDraft("");
                setSearchTitle("");
                setPage(1);
              }}
            >
              {t("inbox.filter.clear")}
            </Button>
          )}
        </form>
      </div>

      {list.isError && (
        <ErrorView
          message={t(`errors.${list.error.code}`, list.error.params)}
          detail={t("error.traceId", { traceId: list.error.traceId })}
          onRetry={() => {
            void list.refetch();
            void unread.refetch();
          }}
          retrying={list.isFetching}
        />
      )}
      {markRead.error && <IpcErrorMessage error={markRead.error} />}
      {markAllRead.error && <IpcErrorMessage error={markAllRead.error} />}

      {list.isPending && <Loading label={t("inbox.loading")} />}

      {list.data && (!list.isError || list.data.items.length > 0) && (
        <>
          {list.data.items.length === 0 ? (
            <div className="rounded-lg border border-border">
              <EmptyState
                icon={ICONS.inbox}
                title={
                  hasActiveFilter ? t("inbox.emptyFiltered") : t("inbox.empty")
                }
              />
            </div>
          ) : (
            <div className="overflow-hidden rounded-lg border border-border">
              <ul className="divide-y divide-border">
                {list.data.items.map((message) => (
                  <InboxMessageRow
                    key={message.id}
                    message={message}
                    markPending={actionPending}
                    onOpen={handleOpenMessage}
                    onMarkRead={(id) => markRead.mutate([id])}
                  />
                ))}
              </ul>
            </div>
          )}

          <Pagination
            className="justify-between"
            page={page}
            pageSize={PAGE_SIZE}
            total={list.data.total}
            disabled={list.isFetching}
            onPageChange={setPage}
          />
        </>
      )}

      <InboxDetailDialog
        messageId={selectedId}
        markPending={actionPending}
        onClose={() => setSelectedId(null)}
        onMarkRead={(id) => markRead.mutate([id])}
      />

      <ConfirmDialog
        open={confirmAllRead && canMarkAllRead}
        onOpenChange={setConfirmAllRead}
        pending={markAllRead.isPending}
        title={t("inbox.markAllReadConfirmTitle")}
        description={
          unread.isSuccess
            ? t("inbox.markAllReadConfirmDescription", {
                count: unread.data,
              })
            : ""
        }
        confirmLabel={t("inbox.markAllReadConfirmAction")}
        onConfirm={async () => {
          const startSessionId = activeServerSessionId(client);
          if (startSessionId === null || startSessionId !== sessionId) {
            setConfirmAllRead(false);
            return;
          }
          try {
            await markAllRead.mutateAsync();
            if (!isCurrentServerSession(client, startSessionId)) {
              return;
            }
            setConfirmAllRead(false);
            setPage(1);
          } catch {
            if (isCurrentServerSession(client, startSessionId)) {
              setConfirmAllRead(false);
            }
          }
        }}
      />
    </section>
  );
}
