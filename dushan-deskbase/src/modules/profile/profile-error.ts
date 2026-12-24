import type { TFunction } from "i18next";
import { formatIpcErrorMessage } from "@/core/ipc-error";
import type { IpcError } from "@/lib/generated/IpcError";

export function resolveProfileErrorMessage(
  error: IpcError,
  t: TFunction,
): string {
  return formatIpcErrorMessage(error, t);
}

export function formatProfileErrorText(error: IpcError, t: TFunction): string {
  return formatIpcErrorMessage(error, t);
}
