import { onlineManager } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { defaultSettings, queryWrapper } from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import { toast } from "@/kit";
import type { ServerSession } from "@/lib/generated/ServerSession";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { ServerSettings } from "./server-settings";

afterEach(() => {
  onlineManager.setOnline(true);
  vi.restoreAllMocks();
});

function makeSession(overrides: Partial<ServerSession> = {}): ServerSession {
  return {
    sessionId: "1",
    serverUrl: "https://api.example.com",
    user: {
      id: "u-42",
      mobile: "13800138000",
      nickname: "爱丽丝",
      avatar: null,
      avatarDataUrl: null,
    },
    connectedAt: "2026-12-09T08:00:00Z",
    lastRefreshedAt: "2026-12-09T09:15:00Z",
    deletionCancelled: false,
    refreshCount: 3,
    ...overrides,
  };
}

test("开发者可看会员信息和令牌续期时间，确认后退出登录", async () => {
  const session = makeSession();
  let connected = true;
  const successToast = vi.spyOn(toast, "success");
  const warningToast = vi.spyOn(toast, "warning");
  const calls = mockIpc((command) => {
    switch (command) {
      case "app_settings_get":
        return {
          ...defaultSettings,
          developerMode: { value: true, source: "file" },
        };
      case "server_session_status":
        return (
          connected
            ? {
                state: "connected",
                session,
                rememberedMobile: null,
                expiredReason: null,
                webviewOrigin: "http://tauri.localhost",
              }
            : {
                state: "disconnected",
                session: null,
                rememberedMobile: "13800138000",
                expiredReason: null,
                webviewOrigin: "http://tauri.localhost",
              }
        ) satisfies ServerSessionStatus;
      case "server_logout":
        connected = false;
        return "remoteConfirmed";
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });
  const { wrapper } = queryWrapper();
  render(<ServerSettings />, { wrapper });

  await screen.findByText("https://api.example.com");
  expect(
    screen.getByRole("heading", {
      name: i18n.t("server.settings.title"),
      level: 2,
    }),
  ).toBeTruthy();
  expect(screen.queryByText("连接状态")).toBeNull();
  expect(screen.getByText("爱丽丝")).toBeTruthy();
  expect(screen.getByText("13800138000")).toBeTruthy();
  expect(
    screen.getByText(i18n.t("server.settings.lastRefreshedAt")),
  ).toBeTruthy();
  expect(
    screen.getByText(i18n.t("server.settings.refreshCount", { count: 3 })),
  ).toBeTruthy();

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("server.settings.disconnect") }),
  );
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog.textContent).toContain(
    i18n.t("server.settings.disconnectDescription"),
  );
  fireEvent.click(
    within(dialog).getByRole("button", {
      name: i18n.t("server.settings.disconnectConfirm"),
    }),
  );

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("server_logout", {
      input: { sessionId: "1" },
    }),
  );
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  await screen.findByText(i18n.t("server.settings.disconnected"));
  expect(successToast).toHaveBeenCalledWith(i18n.t("server.logout.confirmed"));
  expect(warningToast).not.toHaveBeenCalled();
});

test("会员看不到续期信息", async () => {
  const session = makeSession();
  mockIpc((command) => {
    if (command === "app_settings_get") return defaultSettings;
    if (command === "server_session_status") {
      return {
        state: "connected",
        session,
        rememberedMobile: null,
        expiredReason: null,
        webviewOrigin: "http://tauri.localhost",
      } satisfies ServerSessionStatus;
    }
    throw new Error(`Unexpected command: ${command}`);
  });
  const { wrapper } = queryWrapper();
  render(<ServerSettings />, { wrapper });

  await screen.findByText("https://api.example.com");
  expect(
    screen.queryByText(i18n.t("server.settings.lastRefreshedAt")),
  ).toBeNull();
});

test.each([
  "server.logout.secret_cleanup_failed",
  "server.logout.persistence_failed",
  "server.logout.cleanup_incomplete",
] as const)(
  "离线或本机清理失败（%s）时立即退回断开态并按实际结果提示错误",
  async (errorCode) => {
    const session = makeSession();
    let connected = true;
    const errorToast = vi.spyOn(toast, "error");
    const calls = mockIpc((command) => {
      if (command === "app_settings_get") return defaultSettings;
      switch (command) {
        case "server_session_status":
          return (
            connected
              ? {
                  state: "connected",
                  session,
                  rememberedMobile: null,
                  expiredReason: null,
                  webviewOrigin: "http://tauri.localhost",
                }
              : {
                  state: "disconnected",
                  session: null,
                  rememberedMobile: "13800138000",
                  expiredReason: null,
                  webviewOrigin: "http://tauri.localhost",
                }
          ) satisfies ServerSessionStatus;
        case "server_logout":
          connected = false;
          return Promise.reject({
            code: errorCode,
            params: {},
            traceId: "cleanup-trace-1",
          });
        default:
          throw new Error(`Unexpected command: ${command}`);
      }
    });

    onlineManager.setOnline(false);
    const { wrapper } = queryWrapper();
    render(<ServerSettings />, { wrapper });

    await screen.findByText("https://api.example.com");
    fireEvent.click(
      screen.getByRole("button", {
        name: i18n.t("server.settings.disconnect"),
      }),
    );
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog.textContent).toContain(
      i18n.t("server.settings.disconnectDescription"),
    );
    fireEvent.click(
      within(dialog).getByRole("button", {
        name: i18n.t("server.settings.disconnectConfirm"),
      }),
    );

    await waitFor(() =>
      expect(calls).toHaveBeenCalledWith("server_logout", {
        input: { sessionId: "1" },
      }),
    );
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await screen.findByText(i18n.t("server.settings.disconnected"));
    expect(errorToast).toHaveBeenCalledTimes(1);
    const [message, options] = errorToast.mock.calls[0];
    expect(String(message)).toContain(i18n.t(`errors.${errorCode}`));
    expect(String(options?.description)).toContain("cleanup-trace-1");
  },
);

test("本机清理完成但远端未确认注销时提示告警措辞而非远端已确认", async () => {
  const session = makeSession();
  let connected = true;
  const successToast = vi.spyOn(toast, "success");
  const warningToast = vi.spyOn(toast, "warning");
  mockIpc((command) => {
    switch (command) {
      case "app_settings_get":
        return defaultSettings;
      case "server_session_status":
        return (
          connected
            ? {
                state: "connected",
                session,
                rememberedMobile: null,
                expiredReason: null,
                webviewOrigin: "http://tauri.localhost",
              }
            : {
                state: "disconnected",
                session: null,
                rememberedMobile: "13800138000",
                expiredReason: null,
                webviewOrigin: "http://tauri.localhost",
              }
        ) satisfies ServerSessionStatus;
      case "server_logout":
        connected = false;
        return "remoteUnconfirmed";
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });
  const { wrapper } = queryWrapper();
  render(<ServerSettings />, { wrapper });

  await screen.findByText("https://api.example.com");
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("server.settings.disconnect") }),
  );
  const dialog = await screen.findByRole("alertdialog");
  fireEvent.click(
    within(dialog).getByRole("button", {
      name: i18n.t("server.settings.disconnectConfirm"),
    }),
  );

  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  await screen.findByText(i18n.t("server.settings.disconnected"));
  expect(warningToast).toHaveBeenCalledWith(
    i18n.t("server.logout.unconfirmed"),
  );
  expect(successToast).not.toHaveBeenCalled();
});
