import type { ComponentProps, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useAppSettings } from "@/core/app-settings";
import { useAuthStatus } from "@/core/auth";
import { EditSessionsProvider } from "@/core/edit-sessions";
import { useCanOpen, useEnabledModules } from "@/core/enabled-modules";
import { FileIngressButton, FileIngressProvider } from "@/core/file-ingress";
import { IpcErrorMessage } from "@/core/ipc-error";
import { LazyContent, LoadingContent } from "@/core/lazy-content";
import { usePageSessionScope } from "@/core/page-session";
import {
  notifyServerLogoutResult,
  useServerLogout,
} from "@/core/server-session";
import { SettingsDraftProvider } from "@/core/settings/drafts";
import { useIpcErrorToast } from "@/core/use-ipc-toast";
import {
  evaluateVisibility,
  isModulePermitted,
  type VisibilityAuth,
} from "@/core/visibility";
import type { AuthStatus } from "@/lib/generated/AuthStatus";
import type { ServerSession } from "@/lib/generated/ServerSession";
import { AuthGate } from "@/modules/account/auth-gate";
import { ServerGate } from "@/modules/server/server-gate";
import {
  buildNavTree,
  ConnectedWindowControls,
  dragRegion,
  isDesktopPlatform,
  Shell,
  ThemeToggle,
  UserMenu,
  WindowChromeProvider,
} from "@/shell";
import { BrandLogo } from "./brand-logo";
import { manifests } from "./module-registry";
import { AppRoutes } from "./routes";
import { useSectionDirectory } from "./settings/sections";

export function App({
  platform,
}: {
  platform: ComponentProps<typeof WindowChromeProvider>["platform"];
}) {
  const settings = useAppSettings();
  if (settings.isPending) return <LoadingContent />;
  if (settings.isError) return <IpcErrorMessage error={settings.error} />;
  const titlebar = isDesktopPlatform(platform)
    ? settings.data.titlebar.value
    : "native";
  const gateHeader = (
    <header
      {...dragRegion(titlebar)}
      className={`flex h-13 shrink-0 items-center justify-between gap-3 border-b border-border pl-6 ${titlebar === "hidden" ? "pr-0" : "pr-6"}`}
    >
      <BrandLogo />
      <div className="flex h-full shrink-0 items-center gap-3">
        <ThemeToggle />
        <ConnectedWindowControls />
      </div>
    </header>
  );
  return (
    <WindowChromeProvider titlebar={titlebar} platform={platform}>
      <AuthGate header={gateHeader}>
        <AppShell header={gateHeader} />
      </AuthGate>
    </WindowChromeProvider>
  );
}

function AppShell({ header }: { header: ReactNode }) {
  const auth = useAuthStatus();
  const modules = useEnabledModules();
  const activeAuth = auth.data;
  const activeUser = activeAuth?.user ?? null;
  if (activeAuth?.state !== "active" || activeUser === null) return null;
  if (modules.isPending) return <LoadingContent />;
  if (modules.error) return <IpcErrorMessage error={modules.error} />;
  if (modules.enabled.has("server")) {
    return (
      <ServerGate header={header}>
        {(serverSession) => (
          <ActiveShell
            auth={activeAuth}
            userId={activeUser.id}
            enabled={modules.enabled}
            serverSession={serverSession}
          />
        )}
      </ServerGate>
    );
  }
  return (
    <ActiveShell
      auth={activeAuth}
      userId={activeUser.id}
      enabled={modules.enabled}
    />
  );
}

function ActiveShell({
  auth,
  userId,
  enabled,
  serverSession,
}: {
  auth: AuthStatus;
  userId: string;
  enabled: ReadonlySet<string>;
  serverSession?: ServerSession;
}) {
  usePageSessionScope(userId);
  const { t } = useTranslation();
  const settings = useAppSettings();
  const serverLogout = useServerLogout();
  const onError = useIpcErrorToast();
  const serverConnected = Boolean(serverSession);
  const directory = useSectionDirectory(auth, userId, serverConnected);
  const localProfileVisible = useCanOpen("/account/profile");
  const canOpenRemoteProfile = useCanOpen("/profile");
  const remoteProfileVisible = serverConnected && canOpenRemoteProfile;
  const profilePath = remoteProfileVisible
    ? "/profile"
    : localProfileVisible
      ? "/account/profile"
      : undefined;
  const visibility: VisibilityAuth = {
    authenticated: auth.state === "active",
    developerMode: settings.data?.developerMode.value === true,
    mode: auth.mode,
    permissions: auth.permissions,
    serverConnected,
  };
  return (
    <EditSessionsProvider>
      <SettingsDraftProvider>
        <FileIngressProvider>
          <Shell
            userId={userId}
            manifests={manifests}
            enabled={enabled}
            auth={visibility}
            tree={buildNavTree(manifests, enabled, visibility)}
            sections={
              directory.status === "success" ? directory.table.visible : []
            }
            slots={{
              brand: <BrandLogo />,
              headerEnd: (
                <>
                  <FileIngressButton />
                  <HeaderWidgets enabled={enabled} auth={visibility} />
                  <ThemeToggle />
                  {auth.user && (
                    <UserMenu
                      user={auth.user}
                      profilePath={profilePath}
                      serverUser={
                        serverSession
                          ? {
                              displayName:
                                serverSession.user.nickname?.trim() ||
                                serverSession.user.mobile ||
                                serverSession.user.id,
                              mobile: serverSession.user.mobile ?? undefined,
                              avatar:
                                serverSession.user.avatarDataUrl ?? undefined,
                            }
                          : undefined
                      }
                      onServerLogout={
                        serverSession
                          ? () =>
                              serverLogout.mutate(
                                { sessionId: serverSession.sessionId },
                                {
                                  onSuccess: (result) =>
                                    notifyServerLogoutResult(result, t),
                                  onError,
                                },
                              )
                          : undefined
                      }
                      serverLogoutPending={serverLogout.isPending}
                    />
                  )}
                </>
              ),
            }}
          >
            <AppRoutes directory={directory} />
          </Shell>
        </FileIngressProvider>
      </SettingsDraftProvider>
    </EditSessionsProvider>
  );
}

function HeaderWidgets({
  enabled,
  auth,
}: {
  enabled: ReadonlySet<string>;
  auth: VisibilityAuth;
}) {
  const widgets = manifests
    .filter(
      (manifest) =>
        enabled.has(manifest.id) && isModulePermitted(manifest, auth),
    )
    .flatMap((manifest) => manifest.headerWidgets)
    .filter((widget) => evaluateVisibility(widget, auth) === "visible")
    .sort(
      (a, b) => a.order - b.order || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
    );
  return widgets.map((widget) => (
    <LazyContent key={widget.id} factory={widget.Component} fallback={null} />
  ));
}
