import { useTranslation } from "react-i18next";
import { toast } from "@/kit";
import type { IpcError } from "@/lib/generated/IpcError";
import { formatIpcErrorMessage } from "./ipc-error";

export function useIpcErrorToast(): (error: IpcError) => void {
  const { t } = useTranslation();
  return (error) => {
    toast.error(formatIpcErrorMessage(error, t), {
      description: t("error.traceId", { traceId: error.traceId }),
    });
  };
}
