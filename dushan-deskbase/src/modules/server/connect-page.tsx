import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import { refreshServerSession } from "@/core/server-session";
import { Alert, Button, FormField, Input, Spinner, toast } from "@/kit";
import {
  serverLogin,
  serverPasswordReset,
  serverSmsLogin,
  serverSmsSend,
} from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import type { SessionExpiredNotice } from "@/lib/generated/SessionExpiredNotice";
import { CaptchaDialog } from "./captcha-dialog";
import { resolveServerErrorMessage } from "./server-error";
import { ServerLayout } from "./server-layout";

const MOBILE_PATTERN = /^1[3-9]\d{9}$/;

type Mode = "password" | "sms" | "reset";
type Action = "submit" | "send";

function ExpiredNoticeBanner({
  notice,
  webviewOrigin,
}: {
  notice: SessionExpiredNotice;
  webviewOrigin: string;
}) {
  const { t } = useTranslation();
  if (notice.kind === "originDenied") {
    const trimmedOrigin = notice.origin === null ? "" : notice.origin.trim();
    const origin = trimmedOrigin ? trimmedOrigin : webviewOrigin;
    return (
      <Alert tone="danger" title={t("server.connect.originDeniedTitle")}>
        <p>{t("server.connect.originDenied", { origin })}</p>
      </Alert>
    );
  }
  return (
    <Alert tone="warning" title={t("server.connect.sessionExpiredTitle")}>
      <p>{t("server.connect.sessionExpired")}</p>
    </Alert>
  );
}

export function ConnectPage({ status }: { status: ServerSessionStatus }) {
  const { t } = useTranslation();
  const client = useQueryClient();
  const [mobile, setMobile] = useState(status.rememberedMobile ?? "");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<Mode>("password");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState<Action | null>(null);
  const [captchaAction, setCaptchaAction] = useState<Action | null>(null);
  const [captchaRequired, setCaptchaRequired] = useState(false);
  const [resetDone, setResetDone] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const submitting = busy !== null || captchaAction !== null;
  const purpose = mode === "reset" ? "password_reset" : "login";
  const [loginError, setLoginError] = useState<IpcError | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const mountedRef = useRef(true);
  const trimmedMobile = mobile.trim();

  useEffect(() => {
    if (cooldown === 0) return;
    const timer = window.setTimeout(() => setCooldown(cooldown - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  function clearSecrets() {
    setPassword("");
    setCode("");
    setCaptchaAction(null);
  }

  function changeMode(next: Mode) {
    clearSecrets();
    setMode(next);
    setResetDone(false);
    setLoginError(null);
    setValidationError(null);
  }

  function start(action: Action) {
    if (submitting || (action === "send" && cooldown > 0)) return;
    setLoginError(null);
    setResetDone(false);
    if (
      action === "submit" &&
      mode !== "sms" &&
      (!password || !trimmedMobile)
    ) {
      setValidationError(
        mode === "reset"
          ? "server.connect.newPasswordRequired"
          : "server.connect.credentialsRequired",
      );
      return;
    }
    if (!MOBILE_PATTERN.test(trimmedMobile)) {
      setValidationError("server.connect.mobileInvalid");
      return;
    }
    if (action === "submit" && mode !== "password" && !/^\d{4,6}$/.test(code)) {
      setValidationError("server.connect.codeInvalid");
      return;
    }
    setValidationError(null);
    if (captchaRequired && (action === "send" || mode === "password")) {
      setCaptchaAction(action);
    } else {
      void run(action);
    }
  }

  async function run(action: Action, verification?: string) {
    setCaptchaAction(null);
    setBusy(action);
    const account = { mobile: trimmedMobile };
    const proof = verification === undefined ? {} : { verification };
    try {
      if (action === "send") {
        await serverSmsSend({ ...account, purpose, ...proof });
        if (mountedRef.current) {
          setCode("");
          setCooldown(60);
        }
        return;
      }
      if (mode === "reset") {
        await serverPasswordReset({ ...account, code, password });
        if (mountedRef.current) {
          changeMode("password");
          setResetDone(true);
        }
        return;
      }
      const session =
        mode === "sms"
          ? await serverSmsLogin({ ...account, code })
          : await serverLogin({ ...account, password, ...proof });
      if (mountedRef.current) clearSecrets();
      if (session.deletionCancelled) {
        toast.success(t("server.connect.deletionCancelled"));
      }
      await refreshServerSession(client);
    } catch (error) {
      if (!mountedRef.current) return;
      const failure = error as IpcError;
      if (
        failure.code === "backend.auth.captcha_required" &&
        (action === "send" || mode === "password")
      ) {
        setCaptchaRequired(true);
        setCaptchaAction(action);
      } else {
        setLoginError(failure);
      }
    } finally {
      if (mountedRef.current) setBusy(null);
    }
  }

  return (
    <div className="flex w-full min-w-0 max-w-md flex-col gap-stack">
      {status.expiredReason && (
        <ExpiredNoticeBanner
          notice={status.expiredReason}
          webviewOrigin={status.webviewOrigin}
        />
      )}
      <ServerLayout
        title={t(
          mode === "reset" ? "server.connect.forgot" : "server.connect.title",
        )}
        description={t(
          mode === "reset"
            ? "server.connect.resetDescription"
            : "server.connect.description",
        )}
      >
        <form
          noValidate
          className="flex min-w-0 flex-col gap-stack"
          onSubmit={(event) => {
            event.preventDefault();
            start("submit");
          }}
        >
          <FormField label={t("server.connect.mobile")} required>
            {(control) => (
              <Input
                {...control}
                type="tel"
                inputMode="tel"
                autoComplete="tel"
                maxLength={11}
                spellCheck={false}
                placeholder={t("server.connect.mobilePlaceholder")}
                value={mobile}
                disabled={submitting}
                onChange={(event) => {
                  setMobile(event.target.value);
                  setCode("");
                  setLoginError(null);
                  setResetDone(false);
                  setValidationError(null);
                }}
              />
            )}
          </FormField>

          {mode !== "password" && (
            <FormField label={t("server.connect.code")} required>
              {(control) => (
                <div className="flex min-w-0 items-center gap-2">
                  <Input
                    {...control}
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    maxLength={6}
                    value={code}
                    disabled={submitting}
                    onChange={(event) => {
                      setCode(event.target.value);
                      setValidationError(null);
                      setLoginError(null);
                    }}
                  />
                  <Button
                    type="button"
                    variant="outline"
                    disabled={submitting || cooldown > 0}
                    onClick={() => start("send")}
                  >
                    {busy === "send" && <Spinner aria-hidden="true" />}
                    {cooldown > 0
                      ? t("server.connect.cooldown", { seconds: cooldown })
                      : t("server.connect.send")}
                  </Button>
                </div>
              )}
            </FormField>
          )}

          {mode !== "sms" && (
            <FormField
              label={t(
                mode === "reset"
                  ? "server.connect.newPassword"
                  : "server.connect.password",
              )}
              required
            >
              {(control) => (
                <Input
                  {...control}
                  type="password"
                  autoComplete={
                    mode === "reset" ? "new-password" : "current-password"
                  }
                  value={password}
                  disabled={submitting}
                  onChange={(event) => {
                    setPassword(event.target.value);
                    setValidationError(null);
                  }}
                />
              )}
            </FormField>
          )}

          {resetDone && (
            <p role="status" className="text-body">
              {t("server.connect.resetDone")}
            </p>
          )}
          {validationError && (
            <p role="alert" className="text-body text-destructive">
              {t(validationError)}
            </p>
          )}

          {loginError && (
            <IpcErrorMessage
              error={loginError}
              message={resolveServerErrorMessage(
                loginError,
                t,
                status.webviewOrigin,
              )}
            />
          )}

          <Button type="submit" disabled={submitting}>
            {busy === "submit" && <Spinner aria-hidden="true" />}
            {mode === "reset"
              ? t("server.connect.reset")
              : t(
                  busy === "submit"
                    ? "server.connect.submitting"
                    : "server.connect.submit",
                )}
          </Button>
          <div className="flex items-center justify-between gap-2">
            <Button
              type="button"
              variant="link"
              disabled={submitting}
              onClick={() =>
                changeMode(mode === "password" ? "sms" : "password")
              }
            >
              {t(
                mode === "password"
                  ? "server.connect.smsLogin"
                  : "server.connect.passwordLogin",
              )}
            </Button>
            {mode !== "reset" && (
              <Button
                type="button"
                variant="link"
                disabled={submitting}
                onClick={() => changeMode("reset")}
              >
                {t("server.connect.forgot")}
              </Button>
            )}
          </div>
        </form>
        {captchaAction && (
          <CaptchaDialog
            purpose={purpose}
            onCancel={() => setCaptchaAction(null)}
            onVerified={(verification) => void run(captchaAction, verification)}
          />
        )}
      </ServerLayout>
    </div>
  );
}
