import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  isCurrentServerSession,
  readSessionId,
  useServerSession,
} from "@/core/server-session";
import {
  Badge,
  Button,
  ConfirmDialog,
  DataTable,
  type DataTableColumn,
  EmptyState,
  Spinner,
  toast,
} from "@/kit";
import { formatDateTime } from "@/lib/datetime";
import {
  profileKickoutOtherDevices,
  profileOnlineDevices,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { OnlineDevice } from "@/lib/generated/OnlineDevice";
import { resolveProfileErrorMessage } from "./profile-error";

export function profileOnlineDevicesKey(sessionId: string) {
  return ["profile", "onlineDevices", sessionId] as const;
}

export function ProfileDevicesTab() {
  const sessionId = readSessionId(useServerSession().data);
  if (sessionId === null) return null;
  return <MemberDevices key={sessionId} sessionId={sessionId} />;
}

function MemberDevices({ sessionId }: { sessionId: string }) {
  const { t, i18n } = useTranslation();
  const client = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const queryKey = profileOnlineDevicesKey(sessionId);
  const devicesQuery = useQuery<OnlineDevice[], IpcError>({
    queryKey,
    queryFn: profileOnlineDevices,
  });

  const kickout = useMutation<null, IpcError>({
    mutationFn: () => profileKickoutOtherDevices({ sessionId }),
    gcTime: 0,
    onSuccess: async () => {
      if (!isCurrentServerSession(client, sessionId)) return;
      toast.success(t("profile.devices.signedOutOthers"));
      await client.invalidateQueries({ queryKey });
    },
    onSettled: () => setConfirming(false),
  });

  const columns = useMemo<DataTableColumn<OnlineDevice>[]>(() => {
    const empty = t("profile.common.empty");
    return [
      {
        id: "device",
        header: t("profile.devices.colDevice"),
        rowHeader: true,
        cell: (device) => (
          <div className="flex flex-wrap items-center gap-2">
            <span>
              {device.deviceName?.trim() || t("profile.devices.unknownDevice")}
            </span>
            {device.isCurrent && (
              <Badge tone="primary">{t("profile.devices.currentBadge")}</Badge>
            )}
          </div>
        ),
      },
      {
        id: "location",
        header: t("profile.devices.colLocation"),
        cell: (device) => {
          const ip = device.ipAddress?.trim();
          const location = device.loginLocation?.trim();
          if (!ip && !location) return empty;
          return (
            <div className="space-y-0.5">
              {ip && <div className="font-mono text-sm">{ip}</div>}
              {location && (
                <div className="text-xs text-muted-foreground">{location}</div>
              )}
            </div>
          );
        },
      },
      {
        id: "client",
        header: t("profile.devices.colClient"),
        cell: (device) => {
          const parts = [device.browser?.trim(), device.os?.trim()].filter(
            Boolean,
          );
          return parts.length > 0 ? parts.join(" / ") : empty;
        },
      },
      {
        id: "loginTime",
        header: t("profile.devices.colLoginTime"),
        className: "whitespace-nowrap",
        cell: (device) =>
          formatDateTime(device.loginTime, i18n.language, { fallback: empty }),
      },
      {
        id: "status",
        header: t("profile.devices.colStatus"),
        cell: (device) => (
          <Badge tone={device.online ? "success" : "neutral"}>
            {t(
              device.online
                ? "profile.devices.statusOnline"
                : "profile.devices.statusOffline",
            )}
          </Badge>
        ),
      },
    ];
  }, [i18n.language, t]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-body text-muted-foreground">
          {t("profile.devices.description")}
        </p>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={devicesQuery.isFetching}
            onClick={() => void devicesQuery.refetch()}
          >
            {devicesQuery.isFetching && <Spinner aria-hidden="true" />}
            {t("profile.devices.refresh")}
          </Button>
          {/* 设备列表按客户端分组，仅一行也可能包含其他会话。 */}
          <Button
            type="button"
            variant="destructive"
            disabled={!devicesQuery.isSuccess || kickout.isPending}
            onClick={() => {
              kickout.reset();
              setConfirming(true);
            }}
          >
            {t("profile.devices.signOutOthers")}
          </Button>
        </div>
      </div>
      <ConfirmDialog
        open={confirming}
        onOpenChange={setConfirming}
        pending={kickout.isPending}
        tone="destructive"
        title={t("profile.devices.signOutOthersTitle")}
        description={t("profile.devices.signOutOthersDescription")}
        confirmLabel={t("profile.devices.confirmSignOut")}
        onConfirm={() => {
          if (isCurrentServerSession(client, sessionId)) kickout.mutate();
        }}
      />
      {kickout.isError && (
        <IpcErrorMessage
          error={kickout.error}
          message={resolveProfileErrorMessage(kickout.error, t)}
        />
      )}

      <DataTable
        caption={t("profile.devices.tableCaption")}
        columns={columns}
        rows={devicesQuery.data}
        getRowId={(device) => device.tokenId}
        refreshing={devicesQuery.isFetching}
        emptyView={<EmptyState title={t("profile.devices.empty")} />}
        errorView={
          devicesQuery.isError ? (
            <div className="space-y-3 p-panel">
              <IpcErrorMessage
                error={devicesQuery.error}
                message={resolveProfileErrorMessage(devicesQuery.error, t)}
              />
              <Button
                type="button"
                variant="outline"
                disabled={devicesQuery.isFetching}
                onClick={() => void devicesQuery.refetch()}
              >
                {t("profile.common.retry")}
              </Button>
            </div>
          ) : undefined
        }
      />
    </div>
  );
}
