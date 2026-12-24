import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { IpcErrorMessage } from "@/core/ipc-error";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Slider,
  Spinner,
} from "@/kit";
import type { CaptchaPurpose } from "@/lib/generated/CaptchaPurpose";
import { serverCaptchaCheck, serverCaptchaGet } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import type { ServerCaptcha } from "@/lib/generated/ServerCaptcha";

const IMAGE_WIDTH = 320;

export function CaptchaDialog({
  purpose,
  onCancel,
  onVerified,
}: {
  purpose: CaptchaPurpose;
  onCancel: () => void;
  onVerified: (verification: string) => void;
}) {
  const { t } = useTranslation();
  const puzzle = useQuery<ServerCaptcha, IpcError>({
    queryKey: ["server", "captcha", purpose],
    queryFn: () => serverCaptchaGet({ purpose }),
    // 同一弹窗只取一次挑战。切回窗口不换图，关闭后不缓存。
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
  const challenge = puzzle.isSuccess && !puzzle.isFetching ? puzzle.data : null;
  const [x, setX] = useState(0);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<IpcError | null>(null);
  const mounted = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  async function check(position: number) {
    if (!challenge || checking) return;
    setChecking(true);
    setError(null);
    try {
      const verification = await serverCaptchaCheck({
        purpose,
        challengeId: challenge.challengeId,
        x: position,
      });
      if (mounted.current) onVerified(verification);
    } catch (failure) {
      if (!mounted.current) return;
      setX(0);
      setError(failure as IpcError);
      setChecking(false);
    }
  }

  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onCancel();
      }}
    >
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>{t("server.captcha.title")}</DialogTitle>
          <DialogDescription>{t("server.captcha.slide")}</DialogDescription>
        </DialogHeader>
        {challenge && (
          <div className="mx-auto w-full max-w-80">
            <div className="relative overflow-hidden rounded-control">
              <img
                src={`data:image/jpeg;base64,${challenge.image}`}
                alt={t("server.captcha.image")}
                className="block w-full"
              />
              <img
                src={`data:image/png;base64,${challenge.piece}`}
                alt=""
                className="pointer-events-none absolute top-0 h-full"
                style={{
                  left: `${(x / IMAGE_WIDTH) * 100}%`,
                  width: `${(challenge.pieceWidth / IMAGE_WIDTH) * 100}%`,
                }}
              />
            </div>
            <Slider
              aria-label={t("server.captcha.slide")}
              min={0}
              max={IMAGE_WIDTH - challenge.pieceWidth}
              value={x}
              disabled={
                checking || error?.code === "backend.auth.captcha_expired"
              }
              onChange={(event) => setX(event.currentTarget.valueAsNumber)}
              onPointerUp={(event) =>
                void check(event.currentTarget.valueAsNumber)
              }
              onKeyDown={(event) => {
                if (event.key === "Enter")
                  void check(event.currentTarget.valueAsNumber);
              }}
            />
          </div>
        )}
        {puzzle.error && <IpcErrorMessage error={puzzle.error} />}
        {error && <IpcErrorMessage error={error} />}
        <Button
          type="button"
          variant="outline"
          disabled={checking || puzzle.isFetching}
          onClick={() => {
            setX(0);
            setError(null);
            void puzzle.refetch();
          }}
        >
          {(checking || puzzle.isFetching) && <Spinner aria-hidden="true" />}
          {t("server.captcha.refresh")}
        </Button>
      </DialogContent>
    </Dialog>
  );
}
