import { useIsMutating } from "@tanstack/react-query";
import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useEditSession } from "@/core/edit-sessions";
import {
  readSessionId,
  serverLogoutKey,
  useServerSession,
} from "@/core/server-session";
import {
  Badge,
  Button,
  ConfirmDialog,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  Icon,
  ScrollArea,
  Textarea,
} from "@/kit";
import type { ChatItem } from "@/lib/generated/ChatItem";
import { useChat } from "./use-chat";

export function ChatWidget() {
  const status = useServerSession();
  const sessionId = readSessionId(status.data);
  const exiting = useIsMutating({
    mutationKey: serverLogoutKey,
    predicate: (mutation) => mutation.state.context === sessionId,
  });
  if (
    sessionId === null ||
    exiting > 0 ||
    status.data?.state !== "connected" ||
    status.data.session === null
  )
    return null;
  const { serverUrl, user } = status.data.session;
  return (
    <ChatEntry
      key={JSON.stringify([sessionId, serverUrl, user.id])}
      sessionId={sessionId}
    />
  );
}

function ChatEntry({ sessionId }: { sessionId: string }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  return (
    <>
      <Button
        type="button"
        variant="ghost"
        className="px-2"
        onClick={() => setOpen(true)}
      >
        <Icon iconId="support" />
        {t("customerservice.title")}
      </Button>
      {open && <ChatWindow sessionId={sessionId} close={close} />}
    </>
  );
}

function Entry({ item }: { item: ChatItem }) {
  const { t, i18n } = useTranslation();
  const when = new Date(item.createdAt).toLocaleString(i18n.language, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  if (item.kind === "system") {
    const event =
      item.eventType === "end" && item.fromName === null
        ? "closed"
        : item.eventType;
    return (
      <li className="flex items-center gap-3 py-1 text-center text-xs text-muted-foreground">
        <span className="min-w-2 flex-1 border-t border-border" />
        <span className="max-w-full wrap-anywhere">
          {t(`customerservice.${event}`, {
            when,
            from: item.fromName,
            to: item.toName,
          })}
        </span>
        <span className="min-w-2 flex-1 border-t border-border" />
      </li>
    );
  }
  const mine = item.senderDomain === "member";
  return (
    <li
      className={
        mine
          ? "flex flex-col items-end gap-1"
          : "flex flex-col items-start gap-1"
      }
    >
      <div className="text-xs text-muted-foreground">
        {mine ? t("customerservice.me") : item.senderName} ·{" "}
        <time dateTime={item.createdAt}>{when}</time>
      </div>
      <div
        className={
          mine
            ? "max-w-[85%] rounded-lg rounded-tr-sm bg-primary px-3 py-2 whitespace-pre-wrap wrap-anywhere text-primary-foreground"
            : "max-w-[85%] rounded-lg rounded-tl-sm border border-border bg-card px-3 py-2 whitespace-pre-wrap wrap-anywhere text-card-foreground"
        }
      >
        {item.text}
      </div>
    </li>
  );
}

export function ChatWindow({
  sessionId,
  close,
}: {
  sessionId: string;
  close: () => void;
}) {
  const { t } = useTranslation();
  const {
    actions,
    snapshot,
    draft,
    setDraft,
    connection,
    syncFailed,
    delivery,
    alert,
  } = useChat(sessionId, close);
  const unsent = delivery === "unsent";
  const awaitingLogin = delivery === "authRejected";
  const retryable = unsent || delivery === "authRestored";
  const leave = t(
    retryable || awaitingLogin
      ? "customerservice.discardUnsent"
      : "customerservice.leave",
  );
  // 原生退出只需让用户决定是否放弃。pending 会禁止返回和放弃两个操作。
  useEditSession("customerservice", {
    label: leave,
    dirty: delivery !== "idle",
    pending: false,
    canSave: false,
    blocksNavigation: () => false,
    save: async () => {},
    flush: async () => {},
    discard: async () => close(),
  });
  const [confirm, setConfirm] = useState(false);
  const timeline = useRef<HTMLDivElement>(null);
  const bottom = snapshot?.items.at(-1)?.seq;
  useLayoutEffect(() => {
    const view = timeline.current;
    if (view !== null && bottom !== undefined)
      view.scrollTop = view.scrollHeight;
  }, [bottom]);
  const current = snapshot?.current;
  const description = () => {
    if (current === undefined) return t("customerservice.loading");
    if (current === null) return t("customerservice.intro");
    switch (current.state) {
      case "waiting":
        return t("customerservice.waiting", { ahead: current.aheadCount });
      case "serving":
        return t("customerservice.serving", { name: current.agentName });
      case "ended":
        return t("customerservice.ended");
    }
  };
  const count = Array.from(draft).length;
  const invalid =
    count > 2000 || draft.includes("\0") || (count > 0 && draft.trim() === "");
  const disabled =
    (delivery !== "idle" && !retryable) ||
    snapshot === null ||
    invalid ||
    count === 0 ||
    (syncFailed && !unsent);
  const send = () => {
    if (!disabled && actions.current !== null) actions.current.send(draft);
  };
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (next) return;
        if (delivery !== "idle") setConfirm(true);
        else close();
      }}
    >
      <DialogContent className="flex h-[min(80dvh,42rem)] flex-col gap-3 sm:max-w-xl">
        <div className="space-y-1 pr-8">
          <div className="flex items-center gap-3">
            <DialogTitle className="flex items-center gap-2">
              <Icon iconId="support" />
              {t("customerservice.title")}
            </DialogTitle>
            <Badge
              role="status"
              tone={
                connection === "connected"
                  ? "success"
                  : connection === "connecting"
                    ? "info"
                    : "danger"
              }
            >
              {t(`customerservice.${connection}`)}
            </Badge>
          </div>
          <DialogDescription>{description()}</DialogDescription>
          {current?.state === "waiting" && !current.hasOnlineAgent && (
            <p className="text-body text-muted-foreground">
              {t("customerservice.offline")}
            </p>
          )}
        </div>
        <ScrollArea
          ref={timeline}
          className="min-h-0 flex-1 rounded-lg border border-border bg-muted/40 p-4"
        >
          {snapshot !== null && (
            <>
              {snapshot.items.length > 0 && snapshot.items[0].seq !== "1" && (
                <div className="mb-2 text-center">
                  <Button
                    variant="link"
                    onClick={() => actions.current?.refresh(true)}
                  >
                    {t("customerservice.more")}
                  </Button>
                </div>
              )}
              <ol
                aria-label={t("customerservice.history")}
                aria-live="polite"
                className="space-y-3"
              >
                {snapshot.items.map((item) => (
                  <Entry key={item.seq} item={item} />
                ))}
              </ol>
            </>
          )}
        </ScrollArea>
        {(connection === "disconnected" ||
          connection === "connectionFailed" ||
          syncFailed ||
          awaitingLogin ||
          delivery === "unknown") && (
          <div
            role="status"
            className="flex items-center justify-between gap-2 text-body text-muted-foreground"
          >
            <span>
              {syncFailed && t("customerservice.failed")}{" "}
              {awaitingLogin && t("errors.customerservice.send.auth_rejected")}
              {delivery === "unknown" && t("customerservice.unknown")}
            </span>
            <Button
              variant="outline"
              onClick={() =>
                connection === "connectionFailed"
                  ? actions.current?.reconnect()
                  : actions.current?.refresh(false)
              }
            >
              {t(
                delivery === "unknown"
                  ? "customerservice.checking"
                  : "customerservice.retry",
              )}
            </Button>
          </div>
        )}
        {retryable && (
          <p role="status" className="text-body text-muted-foreground">
            {t(
              unsent
                ? "errors.customerservice.send.not_sent"
                : "customerservice.authRestored",
            )}
          </p>
        )}
        {alert !== null && (
          <p role="alert" className="text-body text-destructive">
            {t(`customerservice.${alert}`)}
          </p>
        )}
        <Textarea
          aria-label={t("customerservice.placeholder")}
          aria-invalid={invalid}
          autoComplete="off"
          spellCheck={false}
          className="max-h-32 resize-none"
          placeholder={t("customerservice.placeholder")}
          value={draft}
          disabled={delivery !== "idle"}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              send();
            }
          }}
        />
        <div className="flex items-center justify-end gap-3">
          {invalid && (
            <p role="alert" className="text-body text-destructive">
              {t("customerservice.invalid")}
            </p>
          )}
          <span className="text-xs tabular-nums text-muted-foreground">
            {count} / 2000
          </span>
          <Button disabled={disabled} onClick={send}>
            {delivery === "sending"
              ? t("customerservice.sending")
              : retryable
                ? t("customerservice.resend")
                : current?.state === "ended"
                  ? t("customerservice.again")
                  : t("customerservice.send")}
          </Button>
        </div>
      </DialogContent>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title={t("customerservice.close")}
        description={leave}
        confirmLabel={t("customerservice.close")}
        onConfirm={close}
      />
    </Dialog>
  );
}
