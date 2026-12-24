import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useDeveloperMode } from "@/core/developer-mode";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  notifyServerLogoutResult,
  useServerLogout,
  useServerSession,
} from "@/core/server-session";
import { useIpcErrorToast } from "@/core/use-ipc-toast";
import {
  Button,
  ConfirmDialog,
  type KeyValueItem,
  KeyValueList,
  Loading,
  PageHeader,
  PageHeadingLevelProvider,
  SettingGroup,
} from "@/kit";
import { formatDateTime } from "@/lib/datetime";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ServerSession } from "@/lib/generated/ServerSession";

function formatAccount(session: ServerSession) {
  const nickname = session.user.nickname?.trim();
  const mobile = session.user.mobile?.trim();
  if (nickname && mobile && nickname !== mobile) {
    return (
      <span className="inline-flex flex-wrap items-baseline gap-x-2">
        <span>{nickname}</span>
        <span className="text-sm text-muted-foreground">{mobile}</span>
      </span>
    );
  }
  return nickname || mobile || session.user.id;
}

export function ServerSettings() {
  const { t, i18n } = useTranslation();
  const status = useServerSession();
  const developer = useDeveloperMode();
  const logout = useServerLogout();
  const showErrorToast = useIpcErrorToast();
  const [confirmOpen, setConfirmOpen] = useState(false);

  const session =
    status.data?.state === "connected" ? status.data.session : null;

  const items: KeyValueItem[] = session
    ? [
        {
          key: "serverUrl",
          label: t("server.settings.serverUrl"),
          value: (
            <code className="select-text break-all font-mono text-sm">
              {session.serverUrl}
            </code>
          ),
        },
        {
          key: "account",
          label: t("server.settings.account"),
          value: formatAccount(session),
        },
        {
          key: "connectedAt",
          label: t("server.settings.connectedAt"),
          value: formatDateTime(session.connectedAt, i18n.language),
        },
        ...(developer && session.lastRefreshedAt
          ? [
              {
                key: "lastRefreshedAt",
                label: t("server.settings.lastRefreshedAt"),
                value: (
                  <span className="inline-flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span>
                      {formatDateTime(session.lastRefreshedAt, i18n.language)}
                    </span>
                    <span className="text-sm text-muted-foreground">
                      {t("server.settings.refreshCount", {
                        count: session.refreshCount,
                      })}
                    </span>
                  </span>
                ),
              },
            ]
          : []),
      ]
    : [];

  return (
    <section className="space-y-4">
      <PageHeadingLevelProvider level={2}>
        <PageHeader
          title={t("server.settings.title")}
          description={t("server.settings.description")}
        />
      </PageHeadingLevelProvider>

      {status.isPending ? (
        <Loading label={t("server.settings.loading")} />
      ) : status.isError ? (
        <div className="space-y-3">
          <IpcErrorMessage error={status.error} />
          <Button
            type="button"
            variant="outline"
            disabled={status.isFetching}
            onClick={() => void status.refetch()}
          >
            {t("server.gate.retry")}
          </Button>
        </div>
      ) : session ? (
        <>
          <SettingGroup title={t("server.settings.connectionGroup")}>
            <KeyValueList items={items} />
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-body text-muted-foreground">
                {t("server.settings.disconnectHint")}
              </p>
              <Button
                type="button"
                variant="destructive"
                disabled={logout.isPending}
                onClick={() => setConfirmOpen(true)}
              >
                {t("server.settings.disconnect")}
              </Button>
            </div>
          </SettingGroup>
          <ConfirmDialog
            open={confirmOpen}
            onOpenChange={setConfirmOpen}
            tone="destructive"
            pending={logout.isPending}
            title={t("server.settings.disconnectTitle")}
            description={t("server.settings.disconnectDescription")}
            confirmLabel={t("server.settings.disconnectConfirm")}
            onConfirm={async () => {
              try {
                const result = await logout.mutateAsync({
                  sessionId: session.sessionId,
                });
                notifyServerLogoutResult(result, t);
              } catch (error) {
                showErrorToast(error as IpcError);
              } finally {
                setConfirmOpen(false);
              }
            }}
          />
        </>
      ) : (
        <SettingGroup>
          <p className="text-body text-muted-foreground">
            {t("server.settings.disconnected")}
          </p>
        </SettingGroup>
      )}
    </section>
  );
}
