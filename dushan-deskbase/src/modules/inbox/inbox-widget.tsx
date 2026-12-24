import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useEffect, useId, useRef } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useNavigate } from "react-router";
import { formatIpcErrorMessage } from "@/core/ipc-error";
import { Button, Icon, toast } from "@/kit";
import { inboxNotifyNew } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import { useInboxScope, useInboxUnreadCount } from "./inbox-queries";

export function InboxHeaderWidget() {
  const { active, scopeKey } = useInboxScope();
  if (!active || scopeKey === null) return null;
  return <ActiveInboxHeaderWidget key={scopeKey} scopeKey={scopeKey} />;
}

function ActiveInboxHeaderWidget({ scopeKey }: { scopeKey: string }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const client = useQueryClient();
  const unread = useInboxUnreadCount();
  const descriptionId = useId();
  const lastUnreadRef = useRef<{ scopeKey: string; count: number } | null>(
    null,
  );
  const mountedRef = useRef(true);
  const toastSeqRef = useRef(0);
  const toastIdsRef = useRef(new Set<string>());
  const isInboxRoute = pathname === "/inbox" || pathname.startsWith("/inbox/");
  const previousInboxRouteRef = useRef(isInboxRoute);

  const dismissInboxToasts = useCallback(() => {
    const ids = [...toastIdsRef.current];
    toastIdsRef.current.clear();
    for (const id of ids) toast.dismiss(id);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      dismissInboxToasts();
      lastUnreadRef.current = null;
    };
  }, [dismissInboxToasts]);

  useEffect(() => {
    const enteredInbox = !previousInboxRouteRef.current && isInboxRoute;
    previousInboxRouteRef.current = isInboxRoute;
    if (enteredInbox) {
      dismissInboxToasts();
    }
  }, [dismissInboxToasts, isInboxRoute]);

  useEffect(() => {
    const refresh = () => {
      void client.invalidateQueries({
        queryKey: ["inbox", scopeKey, "unread"],
      });
    };
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [client, scopeKey]);

  const confirmedCount = unread.isSuccess ? unread.data : undefined;
  useEffect(() => {
    if (confirmedCount === undefined) return;
    const previous = lastUnreadRef.current;
    if (previous === null || previous.scopeKey !== scopeKey) {
      lastUnreadRef.current = { scopeKey, count: confirmedCount };
      return;
    }
    if (confirmedCount > previous.count) {
      const added = confirmedCount - previous.count;
      lastUnreadRef.current = { scopeKey, count: confirmedCount };
      if (isInboxRoute) {
        void client.invalidateQueries({
          queryKey: ["inbox", scopeKey, "list"],
        });
        return;
      }
      void inboxNotifyNew({
        addedCount: added,
        unreadCount: confirmedCount,
      }).catch((error: IpcError) => {
        if (!mountedRef.current) return;
        toast.error(formatIpcErrorMessage(error, t), {
          description: t("error.traceId", { traceId: error.traceId }),
        });
      });
      toastSeqRef.current += 1;
      const id = `inbox:${scopeKey}:${toastSeqRef.current}`;
      toastIdsRef.current.add(id);
      toast(t("inbox.toast.title"), {
        id,
        description: t("inbox.toast.body", { added, count: confirmedCount }),
        closeButton: true,
        onDismiss: () => {
          toastIdsRef.current.delete(id);
        },
        onAutoClose: () => {
          toastIdsRef.current.delete(id);
        },
        action: (
          <Button
            type="button"
            variant="ghost"
            onClick={() => {
              dismissInboxToasts();
              void navigate("/inbox");
            }}
          >
            {t("inbox.toast.open")}
          </Button>
        ),
      });
      return;
    }
    if (confirmedCount < previous.count) {
      lastUnreadRef.current = { scopeKey, count: confirmedCount };
    }
  }, [
    client,
    confirmedCount,
    dismissInboxToasts,
    isInboxRoute,
    navigate,
    scopeKey,
    t,
  ]);

  let overlay: ReactNode = null;
  let description: string | null = null;
  let title: string | undefined;

  if (unread.isPending) {
    description = t("inbox.widget.unreadLoading");
    title = description;
    overlay = (
      <span
        aria-hidden="true"
        className="absolute right-0.5 top-0.5 size-2 rounded-full bg-muted-foreground/60"
      />
    );
  } else if (unread.isError) {
    const reason = formatIpcErrorMessage(unread.error, t);
    if (unread.data !== undefined) {
      const staleCount = unread.data;
      description = t("inbox.widget.unreadStaleDetail", {
        count: staleCount,
        reason,
      });
      title = description;
      const alertLabel =
        staleCount > 0
          ? t("inbox.widget.unreadStale", { count: staleCount })
          : t("inbox.widget.unreadStaleZero");
      const badgeText =
        staleCount > 0 ? `${staleCount > 99 ? "99+" : staleCount}!` : "!";
      overlay = (
        <span
          role="alert"
          aria-label={alertLabel}
          className="absolute -right-1 -top-1 min-w-5 rounded-full bg-warning px-1 text-xs font-semibold text-warning-foreground"
        >
          {badgeText}
        </span>
      );
    } else {
      description = t("inbox.widget.unreadUnavailableDetail", { reason });
      title = description;
      overlay = (
        <span
          role="alert"
          aria-label={t("inbox.widget.unreadUnavailable")}
          className="absolute -right-1 -top-1 min-w-5 rounded-full bg-destructive px-1 text-xs font-semibold text-destructive-foreground"
        >
          !
        </span>
      );
    }
  } else if (unread.data > 0) {
    const badgeCount = unread.data;
    const countLabel = t("inbox.widget.unreadCount", { count: badgeCount });
    title = countLabel;
    overlay = (
      <span
        role="status"
        aria-label={countLabel}
        className="absolute -right-1 -top-1 min-w-5 rounded-full bg-primary px-1 text-xs text-primary-foreground"
      >
        {badgeCount > 99 ? "99+" : badgeCount}
      </span>
    );
  }

  return (
    <span className="inline-flex">
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label={t("inbox.widget.open")}
        aria-busy={unread.isPending ? true : undefined}
        aria-describedby={description !== null ? descriptionId : undefined}
        title={title}
        className="relative"
        onClick={() => {
          dismissInboxToasts();
          void navigate("/inbox");
        }}
        overlay={overlay}
      >
        <Icon iconId="inbox" />
      </Button>
      {description !== null && (
        <span id={descriptionId} className="sr-only">
          {description}
        </span>
      )}
    </span>
  );
}
