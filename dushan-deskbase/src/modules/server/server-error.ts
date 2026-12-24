import type { TFunction } from "i18next";
import type { IpcError } from "@/lib/generated/IpcError";

export function resolveServerErrorMessage(
  error: IpcError,
  t: TFunction,
  webviewOrigin: string,
): string {
  if (error.code === "backend.auth.origin_denied") {
    const rawOrigin = error.params.origin;
    const trimmedOrigin = typeof rawOrigin === "string" ? rawOrigin.trim() : "";
    const origin = trimmedOrigin ? trimmedOrigin : webviewOrigin;
    return t("server.connect.originDenied", { origin });
  }
  return t(`errors.${error.code}`, error.params);
}
