import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  activeServerSessionId,
  isCurrentServerSession,
  readSessionId,
  useServerLogout,
  useServerSession,
} from "@/core/server-session";
import {
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  FormField,
  Input,
  Spinner,
  toast,
} from "@/kit";
import {
  profileDeletionRequest,
  profileDeletionSmsSend,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ProfileDeletionRequestInput } from "@/lib/generated/ProfileDeletionRequestInput";
import {
  formatProfileErrorText,
  resolveProfileErrorMessage,
} from "./profile-error";

export function ProfileDeletionTab() {
  const { t } = useTranslation();
  const client = useQueryClient();
  const sessionId = readSessionId(useServerSession().data);
  const logout = useServerLogout();
  const [code, setCode] = useState("");
  const [cooldown, setCooldown] = useState(0);
  useEffect(() => {
    if (cooldown === 0) return;
    const timer = window.setTimeout(() => setCooldown(cooldown - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  const send = useMutation<number, IpcError, string>({
    mutationFn: (id) => profileDeletionSmsSend({ sessionId: id }),
    gcTime: 0,
    onSuccess: (_, id) => {
      if (!isCurrentServerSession(client, id)) return;
      setCooldown(60);
      toast.success(t("profile.password.smsSent"));
    },
  });
  const submit = useMutation<null, IpcError, ProfileDeletionRequestInput>({
    mutationFn: profileDeletionRequest,
    gcTime: 0,
    onSuccess: async (_, input) => {
      if (!isCurrentServerSession(client, input.sessionId)) return;
      setCode("");
      try {
        await logout.mutateAsync({ sessionId: input.sessionId });
      } catch (error) {
        const failure = error as IpcError;
        if (failure.code !== "backend.auth.session_expired") {
          toast.error(
            t("profile.deletion.logoutFailed", {
              reason: formatProfileErrorText(failure, t),
            }),
          );
          return;
        }
      }
      const current = activeServerSessionId(client);
      if (current === null || current === input.sessionId)
        toast.success(t("profile.deletion.submitted"));
    },
  });
  const sendingSms = send.isPending;
  const submitting = submit.isPending;
  const valid = /^\d{4,6}$/.test(code);
  return (
    <Card className="max-w-xl">
      <CardHeader>
        <CardTitle>{t("profile.tabs.deletion")}</CardTitle>
        <CardDescription>{t("profile.deletion.cooling")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm">{t("profile.deletion.removed")}</p>
        <p className="text-sm">{t("profile.deletion.retained")}</p>
        <FormField
          label={t("profile.password.smsCode")}
          description={t("profile.password.smsCodeHint")}
          required
        >
          {(control) => (
            <div className="flex min-w-0 items-center gap-2">
              <Input
                {...control}
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                placeholder={t("profile.password.smsCodePlaceholder")}
                value={code}
                disabled={submitting}
                onChange={(event) => {
                  setCode(event.target.value);
                  submit.reset();
                }}
              />
              <Button
                type="button"
                variant="outline"
                className="shrink-0"
                disabled={submitting || sendingSms || cooldown > 0}
                onClick={() => {
                  if (sessionId !== null) send.mutate(sessionId);
                }}
              >
                {sendingSms && <Spinner aria-hidden="true" />}
                {cooldown > 0
                  ? t("profile.password.smsCooldown", { seconds: cooldown })
                  : t(
                      sendingSms
                        ? "profile.password.smsSending"
                        : "profile.password.smsSend",
                    )}
              </Button>
            </div>
          )}
        </FormField>

        {send.error && (
          <IpcErrorMessage
            error={send.error}
            message={resolveProfileErrorMessage(send.error, t)}
          />
        )}
        {submit.error && (
          <IpcErrorMessage
            error={submit.error}
            message={resolveProfileErrorMessage(submit.error, t)}
          />
        )}
        <Button
          type="button"
          variant="destructive"
          disabled={submitting || sendingSms || !valid || sessionId === null}
          onClick={() => {
            if (sessionId !== null && isCurrentServerSession(client, sessionId))
              submit.mutate({ sessionId, code });
          }}
        >
          {submitting && <Spinner aria-hidden="true" />}
          {t("profile.deletion.confirm")}
        </Button>
      </CardContent>
    </Card>
  );
}
