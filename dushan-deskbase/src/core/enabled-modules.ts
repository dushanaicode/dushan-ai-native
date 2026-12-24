import { queryOptions, useQuery } from "@tanstack/react-query";
import type { AppModules } from "@/lib/generated/AppModules";
import { appModulesList } from "@/lib/generated/commands";
import type { IpcError } from "@/lib/generated/IpcError";
import { useAppSettings } from "./app-settings";
import { useAuthStatus } from "./auth";
import type { ModuleManifest } from "./contracts/module";
import {
  moduleOfPath,
  routeOfPath,
  useModuleDirectory,
} from "./module-directory";
import { useServerSession } from "./server-session";
import {
  evaluateVisibility,
  isModulePermitted,
  type VisibilityAuth,
} from "./visibility";

export const appModulesQuery = queryOptions<AppModules, IpcError>({
  queryKey: ["app", "modules"],
  queryFn: appModulesList,
  networkMode: "always",
  staleTime: Infinity,
  retry: false,
});

export type EnabledModulesState =
  | {
      status: "pending";
      isPending: true;
      error: null;
      enabled: undefined;
    }
  | {
      status: "error";
      isPending: false;
      error: IpcError;
      enabled: undefined;
    }
  | {
      status: "success";
      isPending: false;
      error: null;
      enabled: ReadonlySet<string>;
    };

export function useEnabledModules(): EnabledModulesState {
  const modules = useQuery(appModulesQuery);
  if (modules.isPending) {
    return {
      status: "pending",
      isPending: true,
      error: null,
      enabled: undefined,
    };
  }
  if (modules.isError) {
    return {
      status: "error",
      isPending: false,
      error: modules.error,
      enabled: undefined,
    };
  }
  return {
    status: "success",
    isPending: false,
    error: null,
    enabled: new Set(
      modules.data.modules
        .filter((module) => module.enabled)
        .map((module) => module.id),
    ),
  };
}

export function canOpenPath(
  manifests: readonly ModuleManifest[],
  enabled: ReadonlySet<string> | undefined,
  auth: VisibilityAuth | undefined,
  path: string,
): boolean {
  const manifest = moduleOfPath(manifests, path);
  if (!manifest) return path === "/" || path === "/settings";
  const route = routeOfPath(manifest, path);
  return Boolean(
    enabled?.has(manifest.id) &&
      route &&
      auth &&
      isModulePermitted(manifest, auth) &&
      evaluateVisibility(route, auth) === "visible",
  );
}

export function useCanOpen(path: string): boolean {
  const manifests = useModuleDirectory();
  const { enabled } = useEnabledModules();
  const auth = useAuthStatus();
  const settings = useAppSettings();
  const target = moduleOfPath(manifests, path);
  const needsServer = Boolean(
    target?.requiresServerAuth && enabled?.has("server"),
  );
  const serverSession = useServerSession(needsServer);
  const serverConnected =
    needsServer && serverSession.data?.state === "connected";
  return canOpenPath(
    manifests,
    enabled,
    auth.data &&
      settings.data &&
      (auth.isSuccess || auth.error?.code === "app.operation.busy")
      ? {
          authenticated: auth.data.state === "active",
          developerMode: settings.data.developerMode.value,
          mode: auth.data.mode,
          permissions: auth.data.permissions,
          serverConnected,
        }
      : undefined,
    path,
  );
}
