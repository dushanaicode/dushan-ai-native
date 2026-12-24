import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  activeServerSessionId,
  isCurrentServerSession,
  readSessionId,
  refreshServerSession,
  safeAvatarDataUrl,
  useServerSession,
} from "@/core/server-session";
import {
  Avatar,
  AvatarFallback,
  Badge,
  Button,
  Card,
  CardContent,
  CardHeader,
  CardTitle,
  FormField,
  Input,
  type KeyValueItem,
  KeyValueList,
  Loading,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Spinner,
  toast,
} from "@/kit";
import {
  appFilePick,
  profileAvatarUpload,
  profileGet,
  profileUpdate,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ProfileUpdateInput } from "@/lib/generated/ProfileUpdateInput";
import type { ProfileWriteResult } from "@/lib/generated/ProfileWriteResult";
import type { UserProfile } from "@/lib/generated/UserProfile";
import { resolveProfileErrorMessage } from "./profile-error";

export function profileInfoKey(sessionId: string) {
  return ["profile", "info", sessionId] as const;
}

const AVATAR_FILE_EXTENSIONS = ["png", "jpg", "jpeg", "gif", "webp"];

type ProfileWriteOutcome = {
  sessionId: string;
  result: ProfileWriteResult;
};

type ProfileWriteSuccessKey =
  | "profile.info.saved"
  | "profile.info.avatarUploaded"
  | "profile.info.avatarCleared";

type RefreshFailureState = {
  noticeKey:
    | "profile.info.savedRefreshFailed"
    | "profile.info.avatarUploadedRefreshFailed"
    | "profile.info.avatarClearedRefreshFailed";
  successKey: ProfileWriteSuccessKey;
  error: IpcError;
};

type ProfileWriteCallbacks = {
  refreshRetrying: boolean;
  onWriteStart: () => void;
  onWriteSynced: (
    targetSessionId: string,
    profile: UserProfile,
    successKey: ProfileWriteSuccessKey,
  ) => Promise<void>;
  onWriteRefreshFailed: (
    targetSessionId: string,
    state: RefreshFailureState,
  ) => Promise<void>;
};

type FormValues = {
  nickname: string;
  sex: string;
};

type FieldErrors = Partial<Record<keyof FormValues, string>>;

function initialSexValue(sex: number | null): string {
  if (sex === null) return "";
  if (sex === 0 || sex === 1 || sex === 2) return String(sex);
  throw new Error(`Invalid profile sex: ${sex}`);
}

function profileFormFingerprint(profile: UserProfile): string {
  const nickname = profile.nickname === null ? "" : profile.nickname;
  const sex = profile.sex === null ? "" : String(profile.sex);
  return [profile.id, nickname, sex].join("\0");
}

function validateNicknameChange(
  trimmedNickname: string,
  t: TFunction,
): FieldErrors {
  const errors: FieldErrors = {};
  if (!trimmedNickname) {
    errors.nickname = t("profile.info.nicknameRequired");
  } else if ([...trimmedNickname].length > 30) {
    errors.nickname = t("profile.info.nicknameTooLong");
  }
  return errors;
}

function RefreshFailureNotice({
  state,
  retrying,
  onRetry,
}: {
  state: RefreshFailureState;
  retrying: boolean;
  onRetry: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-3 rounded-lg border border-border p-4">
      <p className="text-body font-medium">{t(state.noticeKey)}</p>
      <IpcErrorMessage
        error={state.error}
        message={resolveProfileErrorMessage(state.error, t)}
      />
      <Button
        type="button"
        variant="outline"
        disabled={retrying}
        onClick={onRetry}
      >
        {retrying && <Spinner aria-hidden="true" />}
        {t(
          retrying
            ? "profile.info.retryingRefresh"
            : "profile.info.retryRefresh",
        )}
      </Button>
    </div>
  );
}

function ProfileOverviewCard({
  profile,
  sessionId,
  refreshRetrying,
  onWriteStart,
  onWriteSynced,
  onWriteRefreshFailed,
}: {
  profile: UserProfile;
  sessionId: string;
} & ProfileWriteCallbacks) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const memberId = profile.id.trim();
  if (!memberId) {
    throw new Error("Profile id is empty");
  }
  const empty = t("profile.common.empty");
  const avatarDataUrl = safeAvatarDataUrl(profile.avatarDataUrl);
  const showAvatar = avatarDataUrl !== null && failedSrc !== avatarDataUrl;
  const hasAvatar = profile.avatar !== null && profile.avatar.trim() !== "";
  const trimmedNickname =
    profile.nickname === null ? "" : profile.nickname.trim();
  const trimmedMobile = profile.mobile === null ? "" : profile.mobile.trim();
  const trimmedEmail = profile.email === null ? "" : profile.email.trim();
  const displayName =
    trimmedNickname !== ""
      ? trimmedNickname
      : trimmedMobile !== ""
        ? trimmedMobile
        : memberId;
  const secondaryLabel =
    trimmedMobile !== "" && trimmedMobile !== displayName
      ? trimmedMobile
      : t("profile.info.memberIdSubtitle", { id: memberId });
  const initial = Array.from(displayName)[0];

  const uploadMutation = useMutation<
    ProfileWriteOutcome | null,
    IpcError,
    void
  >({
    mutationFn: async () => {
      const startSessionId = activeServerSessionId(client);
      if (startSessionId === null || startSessionId !== sessionId) {
        return null;
      }
      const picked = await appFilePick({
        purpose: "store",
        extensions: AVATAR_FILE_EXTENSIONS,
      });
      if (!picked) return null;
      if (!isCurrentServerSession(client, startSessionId)) {
        return null;
      }
      const result = await profileAvatarUpload({
        sessionId: startSessionId,
        fileToken: picked.token,
      });
      return { sessionId: startSessionId, result };
    },
    gcTime: 0,
    onSuccess: async (outcome) => {
      if (!outcome || !isCurrentServerSession(client, outcome.sessionId)) {
        return;
      }
      if (outcome.result.status === "synced") {
        await onWriteSynced(
          outcome.sessionId,
          outcome.result.profile,
          "profile.info.avatarUploaded",
        );
        return;
      }
      await onWriteRefreshFailed(outcome.sessionId, {
        noticeKey: "profile.info.avatarUploadedRefreshFailed",
        successKey: "profile.info.avatarUploaded",
        error: outcome.result.error,
      });
    },
  });

  const clearAvatarMutation = useMutation<
    ProfileWriteOutcome | null,
    IpcError,
    void
  >({
    mutationFn: async () => {
      const startSessionId = activeServerSessionId(client);
      if (startSessionId === null || startSessionId !== sessionId) {
        return null;
      }
      const result = await profileUpdate({
        sessionId: startSessionId,
        avatar: "",
      });
      return { sessionId: startSessionId, result };
    },
    gcTime: 0,
    onSuccess: async (outcome) => {
      if (!outcome || !isCurrentServerSession(client, outcome.sessionId)) {
        return;
      }
      if (outcome.result.status === "synced") {
        await onWriteSynced(
          outcome.sessionId,
          outcome.result.profile,
          "profile.info.avatarCleared",
        );
        return;
      }
      await onWriteRefreshFailed(outcome.sessionId, {
        noticeKey: "profile.info.avatarClearedRefreshFailed",
        successKey: "profile.info.avatarCleared",
        error: outcome.result.error,
      });
    },
  });

  const avatarBusy =
    uploadMutation.isPending ||
    clearAvatarMutation.isPending ||
    refreshRetrying;
  const avatarError = uploadMutation.error ?? clearAvatarMutation.error;

  const items: KeyValueItem[] = [
    {
      key: "memberId",
      label: t("profile.info.memberId"),
      value: <span className="font-mono text-sm">{memberId}</span>,
    },
    {
      key: "mobile",
      label: t("profile.info.mobile"),
      value: trimmedMobile !== "" ? trimmedMobile : empty,
    },
    {
      key: "email",
      label: t("profile.info.email"),
      value: trimmedEmail !== "" ? trimmedEmail : empty,
    },
    {
      key: "level",
      label: t("profile.info.level"),
      value: profile.level ? (
        <Badge tone="info">
          {t("profile.info.levelValue", {
            name: profile.level.name,
            level: profile.level.level,
          })}
        </Badge>
      ) : (
        empty
      ),
    },
    {
      key: "point",
      label: t("profile.info.point"),
      value: String(profile.point),
    },
    {
      key: "experience",
      label: t("profile.info.experience"),
      value: String(profile.experience),
    },
  ];

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-4">
            <Avatar className="size-16 bg-primary/15 text-primary">
              {showAvatar ? (
                <img
                  src={avatarDataUrl}
                  alt={displayName}
                  className="size-full object-cover"
                  onError={() => setFailedSrc(avatarDataUrl)}
                />
              ) : (
                <AvatarFallback className="text-lg font-semibold">
                  {initial}
                </AvatarFallback>
              )}
            </Avatar>
            <div className="min-w-0 space-y-1">
              <CardTitle className="text-lg">{displayName}</CardTitle>
              <p className="text-sm text-muted-foreground">{secondaryLabel}</p>
              <p className="text-xs text-muted-foreground">
                {t("profile.info.avatarHint")}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={avatarBusy}
              onClick={() => {
                clearAvatarMutation.reset();
                uploadMutation.mutate();
              }}
            >
              {uploadMutation.isPending && <Spinner aria-hidden="true" />}
              {t(
                uploadMutation.isPending
                  ? "profile.info.uploadingAvatar"
                  : "profile.info.uploadAvatar",
              )}
            </Button>
            <Button
              type="button"
              variant="ghost"
              disabled={avatarBusy || !hasAvatar}
              onClick={() => {
                onWriteStart();
                uploadMutation.reset();
                clearAvatarMutation.mutate();
              }}
            >
              {clearAvatarMutation.isPending && <Spinner aria-hidden="true" />}
              {t(
                clearAvatarMutation.isPending
                  ? "profile.info.clearingAvatar"
                  : "profile.info.clearAvatar",
              )}
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {avatarError && (
          <IpcErrorMessage
            error={avatarError}
            message={resolveProfileErrorMessage(avatarError, t)}
          />
        )}
        <KeyValueList items={items} columns={2} />
      </CardContent>
    </Card>
  );
}

function ProfileEditForm({
  profile,
  sessionId,
  refreshRetrying,
  onWriteStart,
  onWriteSynced,
  onWriteRefreshFailed,
}: {
  profile: UserProfile;
  sessionId: string;
} & ProfileWriteCallbacks) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const initialNickname =
    profile.nickname === null ? "" : profile.nickname.trim();
  const initialSex = initialSexValue(profile.sex);
  const [values, setValues] = useState<FormValues>(() => ({
    nickname: profile.nickname === null ? "" : profile.nickname,
    sex: initialSex,
  }));
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});

  const trimmedNickname = values.nickname.trim();
  const nicknameChanged = trimmedNickname !== initialNickname;
  const sexChanged = values.sex !== initialSex;
  const hasChanges = nicknameChanged || sexChanged;

  const updateMutation = useMutation<
    ProfileWriteResult,
    IpcError,
    ProfileUpdateInput
  >({
    mutationFn: (input) => profileUpdate(input),
    gcTime: 0,
    onSuccess: async (result, input) => {
      if (!isCurrentServerSession(client, input.sessionId)) {
        return;
      }
      if (result.status === "synced") {
        await onWriteSynced(
          input.sessionId,
          result.profile,
          "profile.info.saved",
        );
        return;
      }
      await onWriteRefreshFailed(input.sessionId, {
        noticeKey: "profile.info.savedRefreshFailed",
        successKey: "profile.info.saved",
        error: result.error,
      });
    },
  });

  function updateField<K extends keyof FormValues>(
    key: K,
    value: FormValues[K],
  ) {
    setValues((prev) => ({ ...prev, [key]: value }));
    setFieldErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (updateMutation.isPending || refreshRetrying) return;
    if (!hasChanges) return;
    if (nicknameChanged) {
      const errors = validateNicknameChange(trimmedNickname, t);
      if (Object.keys(errors).length > 0) {
        setFieldErrors(errors);
        return;
      }
    }
    const startSessionId = activeServerSessionId(client);
    if (startSessionId === null || startSessionId !== sessionId) {
      return;
    }
    setFieldErrors({});
    onWriteStart();
    const input: ProfileUpdateInput = { sessionId: startSessionId };
    if (nicknameChanged) {
      input.nickname = trimmedNickname;
    }
    if (sexChanged) {
      input.sex = Number(values.sex);
    }
    updateMutation.mutate(input);
  }

  const saving = updateMutation.isPending;

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("profile.info.editTitle")}</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          noValidate
          className="flex flex-col gap-stack"
          onSubmit={handleSubmit}
        >
          <div className="grid grid-cols-1 gap-stack sm:grid-cols-2">
            <FormField
              label={t("profile.info.nickname")}
              required
              error={fieldErrors.nickname}
            >
              {(control) => (
                <Input
                  {...control}
                  value={values.nickname}
                  maxLength={30}
                  disabled={saving}
                  onChange={(event) =>
                    updateField("nickname", event.target.value)
                  }
                />
              )}
            </FormField>

            <FormField label={t("profile.info.sex")}>
              {(control) => (
                <Select
                  value={values.sex}
                  disabled={saving}
                  onValueChange={(next) => updateField("sex", next)}
                >
                  <SelectTrigger
                    {...control}
                    aria-label={t("profile.info.sex")}
                    className="w-full"
                  >
                    <SelectValue placeholder={t("profile.info.sexUnset")} />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="0">
                      {t("profile.info.sexUnknown")}
                    </SelectItem>
                    <SelectItem value="1">
                      {t("profile.info.sexMale")}
                    </SelectItem>
                    <SelectItem value="2">
                      {t("profile.info.sexFemale")}
                    </SelectItem>
                  </SelectContent>
                </Select>
              )}
            </FormField>
          </div>

          {updateMutation.isError && (
            <IpcErrorMessage
              error={updateMutation.error}
              message={resolveProfileErrorMessage(updateMutation.error, t)}
            />
          )}

          <div className="flex justify-end">
            <Button
              type="submit"
              disabled={saving || refreshRetrying || !hasChanges}
            >
              {saving && <Spinner aria-hidden="true" />}
              {t(saving ? "profile.info.saving" : "profile.info.save")}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

function ActiveProfileInfoTab({
  profile,
  sessionId,
}: {
  profile: UserProfile;
  sessionId: string;
}) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const [refreshFailure, setRefreshFailure] =
    useState<RefreshFailureState | null>(null);

  const retryRefreshMutation = useMutation<
    UserProfile | null,
    IpcError,
    ProfileWriteSuccessKey
  >({
    mutationFn: async () => {
      const startSessionId = activeServerSessionId(client);
      if (startSessionId === null || startSessionId !== sessionId) {
        return null;
      }
      return profileGet();
    },
    gcTime: 0,
    onSuccess: async (freshProfile, successKey) => {
      if (!freshProfile || !isCurrentServerSession(client, sessionId)) {
        return;
      }
      setRefreshFailure(null);
      client.setQueryData(profileInfoKey(sessionId), freshProfile);
      toast.success(t(successKey));
      await refreshServerSession(client);
    },
    onError: async (error) => {
      if (!isCurrentServerSession(client, sessionId)) {
        return;
      }
      setRefreshFailure((prev) => (prev ? { ...prev, error } : prev));
      if (error.code === "backend.auth.session_expired") {
        await refreshServerSession(client);
      }
    },
  });

  async function handleWriteSynced(
    targetSessionId: string,
    updatedProfile: UserProfile,
    successKey: ProfileWriteSuccessKey,
  ) {
    if (!isCurrentServerSession(client, targetSessionId)) {
      return;
    }
    setRefreshFailure(null);
    client.setQueryData(profileInfoKey(targetSessionId), updatedProfile);
    toast.success(t(successKey));
    await refreshServerSession(client);
  }

  async function handleWriteRefreshFailed(
    targetSessionId: string,
    state: RefreshFailureState,
  ) {
    if (!isCurrentServerSession(client, targetSessionId)) {
      return;
    }
    setRefreshFailure(state);
    if (state.error.code === "backend.auth.session_expired") {
      await refreshServerSession(client);
    }
  }

  const callbacks: ProfileWriteCallbacks = {
    refreshRetrying: retryRefreshMutation.isPending,
    onWriteStart: () => setRefreshFailure(null),
    onWriteSynced: handleWriteSynced,
    onWriteRefreshFailed: handleWriteRefreshFailed,
  };

  return (
    <div className="space-y-6">
      {refreshFailure && (
        <RefreshFailureNotice
          state={refreshFailure}
          retrying={retryRefreshMutation.isPending}
          onRetry={() => retryRefreshMutation.mutate(refreshFailure.successKey)}
        />
      )}
      <ProfileOverviewCard
        profile={profile}
        sessionId={sessionId}
        {...callbacks}
      />
      <ProfileEditForm
        key={`${sessionId}\0${profileFormFingerprint(profile)}`}
        profile={profile}
        sessionId={sessionId}
        {...callbacks}
      />
    </div>
  );
}

export function ProfileInfoTab() {
  const { t } = useTranslation();
  const sessionStatus = useServerSession();
  const sessionId = readSessionId(sessionStatus.data);

  const profileQuery = useQuery<UserProfile, IpcError>({
    queryKey:
      sessionId === null
        ? (["profile", "info", "disconnected"] as const)
        : profileInfoKey(sessionId),
    queryFn: profileGet,
    enabled: sessionId !== null,
  });

  if (sessionId === null || profileQuery.isPending) {
    return <Loading label={t("profile.info.loading")} />;
  }

  if (profileQuery.isError) {
    return (
      <div className="space-y-3">
        <IpcErrorMessage
          error={profileQuery.error}
          message={resolveProfileErrorMessage(profileQuery.error, t)}
        />
        <Button
          type="button"
          variant="outline"
          disabled={profileQuery.isFetching}
          onClick={() => void profileQuery.refetch()}
        >
          {t("profile.common.retry")}
        </Button>
      </div>
    );
  }

  return (
    <ActiveProfileInfoTab
      key={sessionId}
      profile={profileQuery.data}
      sessionId={sessionId}
    />
  );
}
