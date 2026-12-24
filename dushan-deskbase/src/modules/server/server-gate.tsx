import { useQueryClient } from "@tanstack/react-query";
import { Fragment, type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  notifyServerLogoutResult,
  useServerLogout,
  useServerSession,
} from "@/core/server-session";
import { Button, ScrollArea, Spinner } from "@/kit";
import type { ServerSession } from "@/lib/generated/ServerSession";
import { ConnectPage } from "./connect-page";
import { ServerLayout } from "./server-layout";

function isPreservedQueryKey(queryKey: readonly unknown[]) {
  const [scope, item] = queryKey;
  return (
    (scope === "account" && item === "auth") ||
    (scope === "app" && (item === "settings" || item === "modules")) ||
    (scope === "server" && item === "session")
  );
}

export function ServerGate({
  children,
  header,
}: {
  children: (session: ServerSession) => ReactNode;
  header: ReactNode;
}) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const status = useServerSession();
  const logout = useServerLogout();
  const session =
    status.data !== undefined && status.data.state === "connected"
      ? status.data.session
      : null;
  const scopeKey = (() => {
    if (session === null) return null;
    const sessionId = session.sessionId.trim();
    const serverUrl = session.serverUrl.trim();
    const userId = session.user.id.trim();
    if (!sessionId || !serverUrl || !userId) return null;
    return `${sessionId}\0${serverUrl}\0${userId}`;
  })();
  const [cacheScope, setCacheScope] = useState(scopeKey);

  // 维护独占会拒绝所有 Normal 查询；busy 不代表服务器会话失效。
  const maintenanceBusy =
    status.error?.code === "app.operation.busy" && status.data !== undefined;

  useEffect(() => {
    if (cacheScope === scopeKey) return;
    if (cacheScope !== null) {
      const filter = {
        predicate: (query: { queryKey: readonly unknown[] }) =>
          !isPreservedQueryKey(query.queryKey),
      };
      void client.cancelQueries(filter);
      client.removeQueries(filter);
    }
    setCacheScope(scopeKey);
  }, [client, cacheScope, scopeKey]);

  const failed = status.isError && !maintenanceBusy;
  // 新页面首次渲染就会读取缓存，须先清理上次连接的业务数据。
  const loading =
    status.isPending || (cacheScope !== null && cacheScope !== scopeKey);
  let content: ReactNode;
  if (loading) {
    content = (
      <ServerLayout>
        <p role="status" className="text-center text-muted-foreground">
          {t("server.gate.loading")}
        </p>
      </ServerLayout>
    );
  } else if (!failed && status.data?.state === "disconnected") {
    content = <ConnectPage status={status.data} />;
  } else if (!failed && session && scopeKey !== null) {
    return <Fragment key={scopeKey}>{children(session)}</Fragment>;
  } else {
    content = (
      <ServerLayout title={t("server.gate.errorTitle")}>
        {failed ? (
          <IpcErrorMessage error={status.error} />
        ) : (
          <p role="alert">{t("errors.backend.protocol.invalid")}</p>
        )}
        {logout.isError && <IpcErrorMessage error={logout.error} />}
        <div className="flex flex-wrap justify-center gap-2">
          <Button
            type="button"
            disabled={status.isFetching || logout.isPending}
            onClick={() => void status.refetch()}
          >
            {t("server.gate.retry")}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={status.isFetching || logout.isPending}
            onClick={() =>
              logout.mutate(
                {},
                {
                  onSuccess: (result) => notifyServerLogoutResult(result, t),
                },
              )
            }
          >
            {logout.isPending && <Spinner aria-hidden="true" />}
            {t("server.gate.signOut")}
          </Button>
        </div>
      </ServerLayout>
    );
  }

  return (
    <div className="flex h-dvh flex-col overflow-hidden bg-background text-foreground">
      {!loading && header}
      <ScrollArea
        region="content"
        className="min-h-0 flex-1"
        plateClassName="flex min-h-full"
      >
        <main className="flex w-full items-center justify-center p-panel">
          {content}
        </main>
      </ScrollArea>
    </div>
  );
}
