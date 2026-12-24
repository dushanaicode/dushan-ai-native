import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  isCurrentServerSession,
  readSessionId,
  useServerSession,
} from "@/core/server-session";
import {
  Button,
  Card,
  CardContent,
  DataTable,
  type DataTableColumn,
  EmptyState,
  Pagination,
  Spinner,
} from "@/kit";
import { formatDateTime } from "@/lib/datetime";
import {
  profileGet,
  profileLevels,
  profilePointPage,
  profileSignIn,
  profileSignInSummary,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ProfileLevelThreshold } from "@/lib/generated/ProfileLevelThreshold";
import type { ProfilePointPage } from "@/lib/generated/ProfilePointPage";
import type { ProfilePointRecord } from "@/lib/generated/ProfilePointRecord";
import type { ProfileSignInReward } from "@/lib/generated/ProfileSignInReward";
import type { ProfileSignInSummary } from "@/lib/generated/ProfileSignInSummary";
import type { UserProfile } from "@/lib/generated/UserProfile";
import { profileInfoKey } from "./profile-info-tab";

const PAGE_SIZE = 10;
const ALREADY_SIGNED_IN = "1003010000";
const SIGN_IN_NOT_CONFIGURED = "1003009000";

export function ProfilePointsTab() {
  const sessionId = readSessionId(useServerSession().data);
  if (sessionId === null) return null;
  return <MemberPoints key={sessionId} sessionId={sessionId} />;
}

function MemberPoints({ sessionId }: { sessionId: string }) {
  const { t, i18n } = useTranslation();
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const infoKey = profileInfoKey(sessionId);
  const summaryKey = ["profile", "signIn", sessionId];
  const pointsKey = ["profile", "points", sessionId];
  const profile = useQuery<UserProfile, IpcError>({
    queryKey: infoKey,
    queryFn: profileGet,
  });
  const levels = useQuery<ProfileLevelThreshold[], IpcError>({
    queryKey: ["profile", "levels", sessionId],
    queryFn: profileLevels,
  });
  const summary = useQuery<ProfileSignInSummary, IpcError>({
    queryKey: summaryKey,
    queryFn: profileSignInSummary,
  });
  const records = useQuery<ProfilePointPage, IpcError>({
    queryKey: [...pointsKey, page],
    queryFn: () => profilePointPage({ page, pageSize: PAGE_SIZE }),
  });

  const signIn = useMutation<ProfileSignInReward, IpcError>({
    mutationFn: () => profileSignIn({ sessionId }),
    gcTime: 0,
    onSettled: async (reward, error) => {
      if (!isCurrentServerSession(client, sessionId)) return;
      if (error && error.params.serverCode !== ALREADY_SIGNED_IN) return;
      await Promise.all([
        client.cancelQueries({ queryKey: infoKey }),
        client.cancelQueries({ queryKey: pointsKey }),
      ]);
      if (reward) {
        client.setQueryData<ProfileSignInSummary>(summaryKey, {
          continuousDay: reward.day,
          todaySignIn: true,
        });
      }
      setPage(1);
      await Promise.all([
        client.invalidateQueries({ queryKey: infoKey }),
        client.invalidateQueries({ queryKey: summaryKey }),
        client.invalidateQueries({ queryKey: pointsKey }),
      ]);
    },
  });

  const failures = [profile, levels, summary, records].filter(
    (query) => query.isError,
  );
  const member = profile.isSuccess ? profile.data : undefined;
  const current = member?.level;
  // 等级列表只含已启用等级，按序号升序返回，序号可以不连续。
  const next =
    levels.isSuccess &&
    (current
      ? levels.data.find((item) => item.level > current.level)
      : levels.data[0]);
  const columns: DataTableColumn<ProfilePointRecord>[] = [
    {
      id: "time",
      header: t("profile.points.time"),
      cell: (row) => formatDateTime(row.createTime, i18n.language),
    },
    {
      id: "change",
      header: t("profile.points.change"),
      align: "end",
      cell: (row) => (
        <span className="font-medium tabular-nums">
          {row.point > 0 ? "+" : ""}
          {row.point}
        </span>
      ),
    },
    {
      id: "reason",
      header: t("profile.points.reason"),
      cell: (row) => {
        const key = `profile.points.bizType.${row.bizType}`;
        return row.isDefaultTitle && i18n.exists(key) ? t(key) : row.title;
      },
    },
  ];

  return (
    <div className="space-y-4">
      {failures.length > 0 && (
        <div className="space-y-3">
          <IpcErrorMessage error={failures[0].error} />
          <Button
            type="button"
            variant="outline"
            disabled={failures.some((query) => query.isFetching)}
            onClick={() => {
              for (const query of failures) void query.refetch();
            }}
          >
            {t("profile.common.retry")}
          </Button>
        </div>
      )}
      <Card>
        <CardContent className="space-y-4">
          {profile.isPending && <Spinner />}
          {member && (
            <dl className="grid grid-cols-3 gap-stack">
              <div>
                <dt className="text-muted-foreground">
                  {t("profile.info.level")}
                </dt>
                <dd className="text-lg font-semibold">
                  {current ? current.name : t("profile.common.empty")}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">
                  {t("profile.info.experience")}
                </dt>
                <dd className="text-lg font-semibold tabular-nums">
                  {member.experience}
                </dd>
                {next && next.experience > member.experience && (
                  <dd className="text-sm text-muted-foreground">
                    {t("profile.points.remaining", {
                      amount: next.experience - member.experience,
                    })}
                  </dd>
                )}
              </div>
              <div>
                <dt className="text-muted-foreground">
                  {t("profile.points.balance")}
                </dt>
                <dd className="text-lg font-semibold tabular-nums">
                  {member.point}
                </dd>
              </div>
            </dl>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <div aria-live="polite" className="space-y-1">
              {summary.isSuccess && (
                <p className="font-medium">
                  {t("profile.points.streak", {
                    count: summary.data.continuousDay,
                  })}
                </p>
              )}
              {signIn.data && summary.data?.todaySignIn && (
                <p className="text-sm text-muted-foreground">
                  {t("profile.points.reward", {
                    points: signIn.data.point,
                    experience: signIn.data.experience,
                  })}
                </p>
              )}
            </div>
            <Button
              type="button"
              disabled={
                !summary.isSuccess ||
                summary.data.todaySignIn ||
                signIn.isPending
              }
              onClick={() => signIn.mutate()}
            >
              {signIn.isPending && <Spinner aria-hidden="true" />}
              {summary.data?.todaySignIn
                ? t("profile.points.signed")
                : t("profile.points.sign")}
            </Button>
          </div>
          {signIn.isError &&
            signIn.error.params.serverCode !== ALREADY_SIGNED_IN && (
              <IpcErrorMessage
                error={signIn.error}
                message={
                  signIn.error.params.serverCode === SIGN_IN_NOT_CONFIGURED
                    ? t("profile.points.unavailable")
                    : undefined
                }
              />
            )}
        </CardContent>
      </Card>
      {!records.isError && (
        <>
          <h2 className="text-lg font-semibold">
            {t("profile.points.history")}
          </h2>
          <DataTable
            caption={t("profile.points.history")}
            columns={columns}
            rows={records.data?.items}
            getRowId={(row) => row.id}
            refreshing={records.isFetching}
            emptyView={<EmptyState title={t("profile.points.empty")} />}
          />
          {records.data && (
            <div className="flex justify-end">
              <Pagination
                page={page}
                pageSize={PAGE_SIZE}
                total={records.data.total}
                onPageChange={setPage}
                disabled={records.isFetching}
              />
            </div>
          )}
        </>
      )}
    </div>
  );
}
