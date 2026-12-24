import { QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test, vi } from "vitest";
import type { ModuleRoute } from "@/core/contracts/module";
import {
  activeAuth,
  appModules,
  defaultSettings,
  mockAppIpc,
  queryWrapper,
} from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import { serverSessionKey } from "@/core/server-session";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { ModuleGate } from "./module-gate";

function mount(
  route: Partial<ModuleRoute> = {},
  moduleId = "files",
  requiresServerAuth?: boolean,
) {
  const factory = vi.fn(async () => ({ default: () => <h1>授权页面</h1> }));
  const { client } = queryWrapper();
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ModuleGate
          moduleId={moduleId}
          route={{ path: "/files", Component: factory, ...route }}
          requiresServerAuth={requiresServerAuth}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { client, factory };
}

function connectedServerSession(): ServerSessionStatus {
  return {
    state: "connected",
    session: {
      sessionId: "1",
      serverUrl: "https://api.example.com",
      user: {
        id: "1",
        mobile: "13800138000",
        nickname: "爱丽丝",
        avatar: null,
        avatarDataUrl: null,
      },
      connectedAt: "2026-12-09T08:00:00Z",
      lastRefreshedAt: null,
      deletionCancelled: false,
      refreshCount: 0,
    },
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
}

function disconnectedServerSession(): ServerSessionStatus {
  return {
    state: "disconnected",
    session: null,
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
}

test.each([
  "disabled",
  "developer",
  "permission",
  "authMode",
  "anonymous",
] as const)("%s 门控阻止调用懒工厂", async (kind) => {
  mockAppIpc((command) => {
    if (command === "app_modules_list" && kind === "disabled")
      return {
        modules: appModules.modules.map((module) => ({
          ...module,
          enabled: false,
        })),
      };
    if (command === "account_auth_status")
      return {
        ...activeAuth,
        state: kind === "anonymous" ? "anonymous" : "active",
        permissions: [],
      };
  });
  const { factory } = mount({
    ...(kind === "developer" ? { developerOnly: true } : {}),
    ...(kind === "permission" ? { permission: "files.file.read" } : {}),
    ...(kind === "authMode" ? { authMode: "login" } : {}),
  });
  expect(
    await screen.findByText(
      kind === "disabled" || kind === "developer" ? "404" : "403",
    ),
  ).toBeTruthy();
  expect(factory).not.toHaveBeenCalled();
});

test.each(["app_modules_list", "account_auth_status", "app_settings_get"])(
  "%s 未就绪及失败不调用懒工厂",
  async (command) => {
    let reject!: (error: unknown) => void;
    const pending = new Promise<never>((_, fail) => {
      reject = fail;
    });
    mockAppIpc((name) => (name === command ? pending : undefined));
    const { factory } = mount({ developerOnly: true });
    expect(screen.getByRole("status")).toBeTruthy();
    expect(factory).not.toHaveBeenCalled();
    await act(async () =>
      reject({
        code: "app.cache.unavailable",
        params: {},
        traceId: "gate-error",
      }),
    );
    expect((await screen.findByRole("alert")).textContent).toContain(
      "gate-error",
    );
    expect(factory).not.toHaveBeenCalled();
  },
);

test("可见后才加载，权限收回立即卸载内容", async () => {
  mockAppIpc(undefined, { developerMode: { value: true, source: "file" } });
  const { client, factory } = mount({
    developerOnly: true,
    permission: "files.file.read",
  });
  await screen.findByRole("heading", { name: "授权页面" });
  expect(factory).toHaveBeenCalledTimes(1);
  act(() =>
    client.setQueryData(["account", "auth"], {
      ...activeAuth,
      permissions: [],
    }),
  );
  await screen.findByRole("heading", { name: i18n.t("forbidden.title") });
  expect(screen.queryByText("授权页面")).toBeNull();
  act(() => client.setQueryData(["app", "settings"], defaultSettings));
  expect(await screen.findByText("404")).toBeTruthy();
});

test("requiresServerAuth 在已连接会员会话时放行，断连后立即卸载", async () => {
  mockAppIpc((command) => {
    if (command === "server_session_status") return connectedServerSession();
  });
  const { client, factory } = mount({}, "files", true);
  await screen.findByRole("heading", { name: "授权页面" });
  expect(factory).toHaveBeenCalledTimes(1);

  act(() => client.setQueryData(serverSessionKey, disconnectedServerSession()));
  await screen.findByRole("heading", { name: i18n.t("forbidden.title") });
  expect(screen.queryByText("授权页面")).toBeNull();
});

test.each(["disconnected", "serverDisabled"] as const)(
  "requiresServerAuth 在 %s 时返回 403 且不加载页面",
  async (scenario) => {
    const calls = mockAppIpc((command) => {
      if (command === "app_modules_list" && scenario === "serverDisabled") {
        return {
          modules: appModules.modules.map((module) =>
            module.id === "server" ? { ...module, enabled: false } : module,
          ),
        };
      }
      if (command === "server_session_status") {
        return disconnectedServerSession();
      }
    });
    const { factory } = mount({}, "files", true);
    expect(await screen.findByText("403")).toBeTruthy();
    expect(factory).not.toHaveBeenCalled();
    if (scenario === "serverDisabled") {
      expect(
        calls.mock.calls.some(([name]) => name === "server_session_status"),
      ).toBe(false);
    }
  },
);

test("requiresServerAuth 等待 serverSession 就绪与失败时不调用懒工厂", async () => {
  let rejectSession!: (error: unknown) => void;
  const pending = new Promise<never>((_, fail) => {
    rejectSession = fail;
  });
  const calls = mockAppIpc((command) =>
    command === "server_session_status" ? pending : undefined,
  );
  const { factory } = mount({}, "files", true);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("server_session_status", {}),
  );
  expect(screen.getByRole("status")).toBeTruthy();
  expect(factory).not.toHaveBeenCalled();

  await act(async () =>
    rejectSession({
      code: "backend.network.unreachable",
      params: {},
      traceId: "server-gate-error",
    }),
  );
  expect((await screen.findByRole("alert")).textContent).toContain(
    "server-gate-error",
  );
  expect(factory).not.toHaveBeenCalled();
});

test("未声明 requiresServerAuth 时不查询 serverSession", async () => {
  const calls = mockAppIpc();
  mount({}, "files");
  await screen.findByRole("heading", { name: "授权页面" });
  expect(
    calls.mock.calls.some(([name]) => name === "server_session_status"),
  ).toBe(false);
});
