import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { TFunction } from "i18next";
import { type FormEvent, useEffect, useState } from "react";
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
  profilePasswordPolicy,
  profilePasswordSmsSend,
  profilePasswordUpdate,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { PasswordPolicy } from "@/lib/generated/PasswordPolicy";
import type { ProfilePasswordSmsSendInput } from "@/lib/generated/ProfilePasswordSmsSendInput";
import type { ProfilePasswordUpdateInput } from "@/lib/generated/ProfilePasswordUpdateInput";
import type { ServerLogoutResult } from "@/lib/generated/ServerLogoutResult";
import {
  formatProfileErrorText,
  resolveProfileErrorMessage,
} from "./profile-error";

export function profilePasswordPolicyKey(sessionId: string) {
  return ["profile", "passwordPolicy", sessionId] as const;
}

const SMS_CODE_PATTERN = /^\d{4,6}$/;
const SMS_COOLDOWN_SECONDS = 60;

function validatePasswordForm(
  code: string,
  password: string,
  confirmPassword: string,
  policy: PasswordPolicy | null,
  t: TFunction,
): string | null {
  const trimmedCode = code.trim();
  if (!trimmedCode || !password || !confirmPassword) {
    return t("profile.password.required");
  }
  if (!SMS_CODE_PATTERN.test(trimmedCode)) {
    return t("profile.password.codeInvalid");
  }
  if (password !== confirmPassword) {
    return t("profile.password.mismatch");
  }
  if (policy) {
    if ([...password].length < policy.minLength) {
      return t("profile.password.tooShort", { minLength: policy.minLength });
    }
    if (new TextEncoder().encode(password).length > policy.maxBytes) {
      return t("profile.password.tooLong", { maxBytes: policy.maxBytes });
    }
  }
  return null;
}

export function ProfilePasswordTab() {
  const { t } = useTranslation();
  const client = useQueryClient();
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [cooldown, setCooldown] = useState(0);

  const sessionStatus = useServerSession();
  const logout = useServerLogout();
  const sessionId = readSessionId(sessionStatus.data);

  const policyQuery = useQuery<PasswordPolicy | null, IpcError>({
    queryKey:
      sessionId === null
        ? (["profile", "passwordPolicy", "disconnected"] as const)
        : profilePasswordPolicyKey(sessionId),
    queryFn: profilePasswordPolicy,
    enabled: sessionId !== null,
    retry: false,
  });

  const smsMutation = useMutation<
    string,
    IpcError,
    ProfilePasswordSmsSendInput
  >({
    mutationFn: async (input) => {
      await profilePasswordSmsSend(input);
      return input.sessionId;
    },
    gcTime: 0,
    onSuccess: (doneSessionId) => {
      if (!isCurrentServerSession(client, doneSessionId)) {
        return;
      }
      setCooldown(SMS_COOLDOWN_SECONDS);
      toast.success(t("profile.password.smsSent"));
    },
  });

  const submitMutation = useMutation<
    null,
    IpcError,
    ProfilePasswordUpdateInput
  >({
    mutationFn: (input) => profilePasswordUpdate(input),
    gcTime: 0,
    onSuccess: async (_, input) => {
      if (!isCurrentServerSession(client, input.sessionId)) {
        return;
      }
      setCode("");
      setPassword("");
      setConfirmPassword("");
      let result: ServerLogoutResult;
      try {
        result = await logout.mutateAsync({ sessionId: input.sessionId });
      } catch (error) {
        const ipcError = error as IpcError;
        if (ipcError.code === "backend.auth.session_expired") return;
        const current = activeServerSessionId(client);
        if (current !== null && current !== input.sessionId) return;
        toast.error(
          t("profile.password.savedLogoutFailed", {
            reason: formatProfileErrorText(ipcError, t),
          }),
          {
            description: t("error.traceId", { traceId: ipcError.traceId }),
          },
        );
        return;
      }
      const current = activeServerSessionId(client);
      if (current !== null && current !== input.sessionId) return;
      if (result === "remoteConfirmed") {
        toast.success(t("profile.password.savedRelogin"));
      } else if (result === "remoteUnconfirmed") {
        toast.warning(t("profile.password.savedReloginRemoteUnconfirmed"));
      } else {
        throw new Error("Unexpected server logout result");
      }
    },
  });

  const sendingSms = smsMutation.isPending;
  const submitting = submitMutation.isPending;
  const smsError = smsMutation.error;
  const submitError = submitMutation.error;
  const policyReady = policyQuery.isSuccess;

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = window.setInterval(() => {
      setCooldown((current) => (current <= 1 ? 0 : current - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldown]);

  function handleSendSms() {
    if (sendingSms || cooldown > 0 || submitting) return;
    const startSessionId = activeServerSessionId(client);
    if (startSessionId === null || startSessionId !== sessionId) {
      return;
    }
    smsMutation.mutate({ sessionId: startSessionId });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitting || !policyQuery.isSuccess) return;
    const message = validatePasswordForm(
      code,
      password,
      confirmPassword,
      policyQuery.data,
      t,
    );
    if (message !== null) {
      setValidationError(message);
      return;
    }
    const startSessionId = activeServerSessionId(client);
    if (startSessionId === null || startSessionId !== sessionId) {
      return;
    }
    setValidationError(null);
    submitMutation.mutate({
      sessionId: startSessionId,
      code: code.trim(),
      password,
    });
  }

  return (
    <Card className="max-w-xl">
      <CardHeader>
        <CardTitle>{t("profile.password.title")}</CardTitle>
        <CardDescription>{t("profile.password.description")}</CardDescription>
      </CardHeader>
      <CardContent>
        <form
          noValidate
          className="flex flex-col gap-stack"
          onSubmit={handleSubmit}
        >
          {policyQuery.isPending && (
            <p
              role="status"
              className="rounded-md bg-muted/50 px-3 py-2 text-sm text-muted-foreground"
            >
              {t("profile.password.policyLoading")}
            </p>
          )}
          {policyQuery.isError && (
            <div className="space-y-2 rounded-md border border-destructive/30 bg-destructive/5 p-3">
              <IpcErrorMessage
                error={policyQuery.error}
                message={resolveProfileErrorMessage(policyQuery.error, t)}
              />
              <Button
                type="button"
                variant="outline"
                disabled={policyQuery.isFetching}
                onClick={() => void policyQuery.refetch()}
              >
                {t("profile.common.retry")}
              </Button>
            </div>
          )}
          {policyQuery.isSuccess && policyQuery.data !== null && (
            <p className="rounded-md bg-muted/50 px-3 py-2 text-sm text-muted-foreground">
              {t("profile.password.policyHint", {
                minLength: policyQuery.data.minLength,
                maxBytes: policyQuery.data.maxBytes,
              })}
            </p>
          )}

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
                    setValidationError(null);
                  }}
                />
                <Button
                  type="button"
                  variant="outline"
                  className="shrink-0"
                  disabled={submitting || sendingSms || cooldown > 0}
                  onClick={handleSendSms}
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

          {smsError && (
            <IpcErrorMessage
              error={smsError}
              message={resolveProfileErrorMessage(smsError, t)}
            />
          )}

          <FormField label={t("profile.password.newPassword")} required>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                value={password}
                disabled={submitting}
                onChange={(event) => {
                  setPassword(event.target.value);
                  setValidationError(null);
                }}
              />
            )}
          </FormField>

          <FormField label={t("profile.password.confirmPassword")} required>
            {(control) => (
              <Input
                {...control}
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                disabled={submitting}
                onChange={(event) => {
                  setConfirmPassword(event.target.value);
                  setValidationError(null);
                }}
              />
            )}
          </FormField>

          {validationError && (
            <p role="alert" className="text-body text-destructive">
              {validationError}
            </p>
          )}

          {submitError && (
            <IpcErrorMessage
              error={submitError}
              message={resolveProfileErrorMessage(submitError, t)}
            />
          )}

          <div className="flex justify-end">
            <Button type="submit" disabled={submitting || !policyReady}>
              {submitting && <Spinner aria-hidden="true" />}
              {t(
                submitting
                  ? "profile.password.submitting"
                  : "profile.password.submit",
              )}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
