import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import {
  isOverridden,
  useAppSettings,
  useSettingsPending,
  useSettingsUpdate,
} from "@/core/app-settings";
import { useSessionActions } from "@/core/auth";
import { IpcErrorMessage } from "@/core/ipc-error";
import { safeAvatarDataUrl } from "@/core/server-session";
import { useIpcErrorToast } from "@/core/use-ipc-toast";
import {
  Avatar,
  AvatarFallback,
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  Icon,
  Skeleton,
} from "@/kit";
import type { CurrentUser } from "@/lib/generated/CurrentUser";
import type { Language } from "@/lib/generated/Language";
import type { Theme } from "@/lib/generated/Theme";

export interface ShellServerUser {
  displayName: string;
  mobile?: string;
  avatar?: string;
}

export function UserMenu({
  user,
  profilePath,
  serverUser,
  onServerLogout,
  serverLogoutPending = false,
}: {
  user: CurrentUser;
  profilePath?: string;
  serverUser?: ShellServerUser;
  onServerLogout?: () => void;
  serverLogoutPending?: boolean;
}) {
  const { t } = useTranslation();
  const settings = useAppSettings();
  const update = useSettingsUpdate();
  const pending = useSettingsPending();
  const session = useSessionActions();
  const onError = useIpcErrorToast();
  const avatarUrl = safeAvatarDataUrl(serverUser?.avatar);
  const [failedAvatarUrl, setFailedAvatarUrl] = useState<string | null>(null);

  if (settings.isPending) return <Skeleton className="size-8 rounded-full" />;
  if (settings.isError) return <IpcErrorMessage error={settings.error} />;
  const name =
    serverUser?.displayName ||
    serverUser?.mobile ||
    user.displayName ||
    t("account.user.owner");
  const { language, theme } = settings.data;
  const showAvatarImage = avatarUrl !== null && failedAvatarUrl !== avatarUrl;
  const hasServerLogout = typeof onServerLogout === "function";
  const hasLocalActions = user.mode === "login";

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size={serverUser ? "default" : "icon"}
          className={
            serverUser
              ? "h-9 max-w-44 gap-2 rounded-full pl-1 pr-3"
              : "rounded-full"
          }
          aria-label={name}
          title={t("shell.userMenu")}
        >
          <Avatar className="bg-primary/15 text-primary" aria-hidden="true">
            {showAvatarImage ? (
              <img
                src={avatarUrl}
                alt=""
                className="size-full object-cover"
                onError={() => setFailedAvatarUrl(avatarUrl)}
              />
            ) : (
              <AvatarFallback className="font-semibold">
                {Array.from(name)[0]}
              </AvatarFallback>
            )}
          </Avatar>
          {serverUser && (
            <span className="truncate text-sm font-medium">{name}</span>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel>
          <div className="truncate font-semibold">{name}</div>
          {serverUser?.mobile && serverUser.mobile !== name && (
            <div className="truncate text-xs font-normal text-muted-foreground">
              {serverUser.mobile}
            </div>
          )}
        </DropdownMenuLabel>
        {profilePath && (
          <DropdownMenuItem asChild>
            <Link to={profilePath}>
              <Icon iconId="profile" />
              {t("shell.userMenu.profile")}
            </Link>
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuLabel>{t("shell.userMenu.language")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          aria-label={t("shell.userMenu.language")}
          value={language.value}
          title={t(`settings.source.${language.source}`)}
          onValueChange={(value) =>
            update.mutate({ language: value as Language }, { onError })
          }
        >
          {(["zh-CN", "en-US"] as const).map((value) => (
            <DropdownMenuRadioItem
              key={value}
              value={value}
              disabled={pending || isOverridden(language.source)}
            >
              {t(`language.${value}`)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        <DropdownMenuLabel>{t("theme.label")}</DropdownMenuLabel>
        <DropdownMenuRadioGroup
          aria-label={t("theme.label")}
          value={theme.value}
          title={t(`settings.source.${theme.source}`)}
          onValueChange={(value) =>
            update.mutate({ theme: value as Theme }, { onError })
          }
        >
          {(["system", "light", "dark"] as const).map((value) => (
            <DropdownMenuRadioItem
              key={value}
              value={value}
              disabled={pending || isOverridden(theme.source)}
            >
              {t(`theme.${value}`)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
        {(hasLocalActions || hasServerLogout) && (
          <>
            <DropdownMenuSeparator />
            {hasLocalActions && (
              <DropdownMenuItem
                disabled={session.isPending}
                onSelect={() => session.mutate("lock", { onError })}
              >
                <Icon iconId="lock" />
                {t("account.auth.lock")}
              </DropdownMenuItem>
            )}
            {hasServerLogout && (
              <DropdownMenuItem
                disabled={serverLogoutPending}
                onSelect={() => onServerLogout()}
              >
                <Icon iconId="logout" />
                {hasLocalActions
                  ? t("server.auth.logout")
                  : t("account.auth.logout")}
              </DropdownMenuItem>
            )}
            {hasLocalActions && (
              <DropdownMenuItem
                disabled={session.isPending}
                onSelect={() => session.mutate("logout", { onError })}
              >
                <Icon iconId="logout" />
                {hasServerLogout
                  ? t("account.auth.localLogout")
                  : t("account.auth.logout")}
              </DropdownMenuItem>
            )}
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
