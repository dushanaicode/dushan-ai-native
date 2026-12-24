import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { expect, test } from "vitest";
import { applyAppearance, getSnapshot } from "@/core/appearance-bridge";
import { activeAuth } from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import { serverSessionKey } from "@/core/server-session";
import { toast } from "@/kit";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { mockAppIpc, renderApp } from "./app.test-support";

test("首页装配真实导航、静态品牌及唯一 Toaster，主题与语言同步", async () => {
  const calls = mockAppIpc();
  const { container, client } = renderApp();
  await screen.findByRole("heading", { name: "你好，测试会员" });
  const navigation = await screen.findByRole("navigation", { name: "主导航" });
  expect(
    within(navigation)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href")),
  ).toEqual([
    "/",
    "/profile",
    "/inbox",
    "/announcement",
    "/pay",
    "/trade",
    "/trade/orders",
    "/settings",
  ]);
  act(() => {
    toast("integration-toast");
  });
  await screen.findByText("integration-toast");
  expect(container.querySelectorAll("[data-sonner-toaster]")).toHaveLength(1);
  expect(container.querySelector('img[src="/brand/logo.svg"]')).toBeTruthy();
  expect(
    calls.mock.calls.filter(([command]) => command === "app_window_watch"),
  ).toHaveLength(1);
  expect(
    calls.mock.calls.filter(([command]) => command === "app_workbench_get"),
  ).toHaveLength(1);
  expect(
    calls.mock.calls.some(([command]) => command === "app_settings_get"),
  ).toBe(false);
  await act(async () => {
    applyAppearance({ ...getSnapshot(), mode: "dark" });
    await i18n.changeLanguage("en-US");
  });
  expect(document.documentElement.lang).toBe("en-US");
  expect(screen.getByRole("heading", { name: "Hello, 测试会员" })).toBeTruthy();
  expect(
    container
      .querySelector("[data-sonner-toaster]")
      ?.getAttribute("data-sonner-theme"),
  ).toBe("dark");
  expect(
    screen.getByRole("navigation", { name: "Main navigation" }),
  ).toBeTruthy();
  expect(client.getQueryData(["app", "settings"])).toBeTruthy();
});

test("首页显示可见入口，昵称清空后只显示应用名，入口可聚焦并跳转", async () => {
  mockAppIpc();
  const { client, router } = renderApp();
  const home = await screen.findByRole("navigation", { name: "首页" });
  const navigation = screen.getByRole("navigation", { name: "主导航" });
  expect(
    within(home)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href")),
  ).toEqual(
    within(navigation)
      .getAllByRole("link")
      .map((link) => link.getAttribute("href"))
      .filter((path) => path !== "/"),
  );
  const status = client.getQueryData<ServerSessionStatus>(serverSessionKey);
  if (!status?.session) throw new Error("缺少会员会话");
  const { session } = status;
  act(() => {
    client.setQueryData(serverSessionKey, {
      ...status,
      session: { ...session, user: { ...session.user, nickname: null } },
    });
  });
  await screen.findByRole("heading", { name: i18n.t("app.name") });
  const settings = within(home).getByRole("link", { name: "设置" });
  settings.focus();
  expect(document.activeElement).toBe(settings);
  fireEvent.click(settings);
  await screen.findByRole("heading", { name: "通用" });
  expect(router.state.location.pathname).toBe("/settings/general");
});

test.each([
  ["anonymous", "native"],
  ["anonymous", "hidden"],
  ["locked", "native"],
  ["locked", "hidden"],
] as const)(
  "认证 %s、标题栏 %s 时保留独立顶栏，不挂载工作台和通知",
  async (state, titlebar) => {
    const calls = mockAppIpc((command) =>
      command === "account_auth_status"
        ? {
            ...activeAuth,
            mode: "login",
            state,
            user:
              state === "anonymous"
                ? null
                : { ...activeAuth.user, mode: "login" },
            permissions: [],
          }
        : undefined,
    );
    renderApp("/", { titlebar: { value: titlebar, source: "default" } });
    await screen.findByRole("heading", {
      name: state === "locked" ? "已锁定" : "登录",
    });
    const header = screen.getByRole("banner");
    expect(header.closest('[data-kit="scroll-area"]')).toBeNull();
    expect(
      within(header).getByRole("link", { name: i18n.t("app.name") }),
    ).toBeTruthy();
    const controls = within(header).queryByRole("group", {
      name: i18n.t("shell.window.controls"),
    });
    if (titlebar === "hidden") {
      expect(controls).toBeTruthy();
      expect(controls?.parentElement?.classList.contains("h-full")).toBe(true);
      expect(header.classList.contains("pr-0")).toBe(true);
    } else {
      expect(controls).toBeNull();
      expect(header.classList.contains("pr-6")).toBe(true);
    }
    expect(screen.queryByRole("navigation", { name: "主导航" })).toBeNull();
    expect(
      calls.mock.calls.some(
        ([command]) =>
          command === "app_workbench_get" || command.startsWith("notify_"),
      ),
    ).toBe(false);
    expect(
      calls.mock.calls.filter(([command]) => command === "app_window_watch"),
    ).toHaveLength(1);
  },
);

test.each([
  "/unknown",
  "/styleguide",
  "/ai",
  "/account/users",
  "/Settings/general",
  "/NOTIFY",
])("未知及旧路径 %s 保持原路径并显示 404", async (path) => {
  mockAppIpc();
  const { router } = renderApp(path);
  await screen.findByRole("heading", { name: i18n.t("notFound.title") });
  expect(router.state.location.pathname).toBe(path);
  fireEvent.click(screen.getByRole("link", { name: i18n.t("notFound.home") }));
  await screen.findByRole("heading", { name: "你好，测试会员" });
  expect(router.state.location.pathname).toBe("/");
});

test("设置首项在 Shell 内呈现，共享窗口和工作台实例", async () => {
  const calls = mockAppIpc();
  const { router } = renderApp("/settings");
  await screen.findByRole("heading", { name: "通用" });
  expect(router.state.location.pathname).toBe("/settings/general");
  await act(async () => {
    await router.navigate("/settings/appearance");
  });
  await screen.findByRole("combobox", {
    name: i18n.t("settings.appearance.colorMode"),
  });
  expect(screen.getByRole("navigation", { name: "主导航" })).toBeTruthy();
  await waitFor(() =>
    expect(
      calls.mock.calls.filter(([command]) => command === "app_workbench_get"),
    ).toHaveLength(1),
  );
  expect(
    calls.mock.calls.filter(([command]) => command === "app_window_watch"),
  ).toHaveLength(1);
});

test("主题保存失败保持确认值并通过根 Toaster 呈现追踪信息", async () => {
  mockAppIpc((command) => {
    if (command === "app_settings_update")
      throw {
        code: "app.config.read_only",
        params: {},
        traceId: "theme-failed",
      };
  });
  const { client } = renderApp();
  const before = client.getQueryData(["app", "settings"]);
  fireEvent.click(await screen.findByRole("button", { name: "切换到深色" }));
  expect(await screen.findByText("追踪 ID：theme-failed")).toBeTruthy();
  expect(client.getQueryData(["app", "settings"])).toBe(before);
});

test("同一会员 ID 换服后，站内信按新地址重新查询未读数", async () => {
  let count = 2;
  const calls = mockAppIpc((command) => {
    if (command === "inbox_unread_count") return count;
  });
  const { client } = renderApp();
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count }),
  });
  const status = client.getQueryData<ServerSessionStatus>(serverSessionKey);
  if (!status?.session) throw new Error("缺少会员会话");
  const { session } = status;
  const serverUrl = "https://other.example.com";
  count = 8;
  await act(async () => {
    client.setQueryData(serverSessionKey, {
      ...status,
      session: { ...session, sessionId: "2", serverUrl },
      rememberedMobile: null,
    });
  });
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count }),
  });
  expect(
    client.getQueryData([
      "inbox",
      `${serverUrl}\0${session.user.id}`,
      "unread",
    ]),
  ).toBe(count);
  expect(calls.mock.calls.some(([name]) => name === "inbox_notify_new")).toBe(
    false,
  );
});

const INITIAL_AVATAR_DATA_URL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
const UPLOADED_AVATAR_DATA_URL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

test("顶栏使用会话快照的 data URL 头像，上传后立即刷新，清空后回到首字", async () => {
  let avatar: string | null =
    "http://127.0.0.1:48281/admin-api/infra/file/10/get/avatar-old.png";
  let avatarDataUrl: string | null = INITIAL_AVATAR_DATA_URL;
  mockAppIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return {
          state: "connected",
          session: {
            sessionId: "1",
            serverUrl: "http://127.0.0.1:48281",
            user: {
              id: "1",
              mobile: "13800138000",
              nickname: "爱丽丝",
              avatar,
              avatarDataUrl,
            },
            connectedAt: "2026-12-09T08:00:00.000Z",
            lastRefreshedAt: null,
            deletionCancelled: false,
            refreshCount: 0,
          },
          rememberedMobile: "13800138000",
          expiredReason: null,
          webviewOrigin: "http://tauri.localhost",
        };
      case "profile_get":
        return {
          id: "1",
          nickname: "爱丽丝",
          avatar,
          avatarDataUrl,
          mobile: "13800138000",
          email: "alice@example.com",
          sex: 2,
          point: 100,
          experience: 200,
          level: null,
        };
      case "app_file_pick":
        return { token: "tok-topbar-1", fileName: "new.png", format: null };
      case "profile_avatar_upload":
        avatar =
          "http://127.0.0.1:48281/admin-api/infra/file/10/get/avatar-new.png";
        avatarDataUrl = UPLOADED_AVATAR_DATA_URL;
        return {
          status: "synced",
          profile: {
            id: "1",
            nickname: "爱丽丝",
            avatar,
            avatarDataUrl,
            mobile: "13800138000",
            email: "alice@example.com",
            sex: 2,
            point: 100,
            experience: 200,
            level: null,
          },
        };
      case "profile_update": {
        const input = (payload as { input: { avatar?: string } }).input;
        if (input.avatar === "") {
          avatar = null;
          avatarDataUrl = null;
        }
        return {
          status: "synced",
          profile: {
            id: "1",
            nickname: "爱丽丝",
            avatar,
            avatarDataUrl,
            mobile: "13800138000",
            email: "alice@example.com",
            sex: 2,
            point: 100,
            experience: 200,
            level: null,
          },
        };
      }
    }
  });

  renderApp("/profile");
  const userMenuTrigger = await screen.findByRole("button", { name: "爱丽丝" });
  expect(
    userMenuTrigger.querySelector(`img[src="${INITIAL_AVATAR_DATA_URL}"]`),
  ).toBeTruthy();

  // 上传头像后，顶栏头像立即刷新为新的 data URL
  const uploadButton = await screen.findByRole("button", {
    name: i18n.t("profile.info.uploadAvatar"),
  });
  fireEvent.click(uploadButton);
  await waitFor(() =>
    expect(
      userMenuTrigger.querySelector(`img[src="${UPLOADED_AVATAR_DATA_URL}"]`),
    ).toBeTruthy(),
  );

  // 清空头像后，顶栏移除图片并回到首字
  const clearButton = screen.getByRole("button", {
    name: i18n.t("profile.info.clearAvatar"),
  });
  fireEvent.click(clearButton);
  await waitFor(() => {
    expect(userMenuTrigger.querySelector("img")).toBeNull();
    expect(userMenuTrigger.textContent).toContain("爱");
  });
});

test("头像下载失败（仅有原始 http 地址而无 avatarDataUrl）时顶栏回到首字", async () => {
  mockAppIpc((command) => {
    if (command === "server_session_status") {
      return {
        state: "connected",
        session: {
          sessionId: "1",
          serverUrl: "http://127.0.0.1:48281",
          user: {
            id: "1",
            mobile: "13800138000",
            nickname: "爱丽丝",
            avatar:
              "http://127.0.0.1:48281/admin-api/infra/file/10/get/broken.png",
            avatarDataUrl: null,
          },
          connectedAt: "2026-12-09T08:00:00.000Z",
          lastRefreshedAt: null,
          deletionCancelled: false,
          refreshCount: 0,
        },
        rememberedMobile: "13800138000",
        expiredReason: null,
        webviewOrigin: "http://tauri.localhost",
      };
    }
  });

  renderApp("/");
  const userMenuTrigger = await screen.findByRole("button", { name: "爱丽丝" });
  expect(userMenuTrigger.querySelector("img")).toBeNull();
  expect(userMenuTrigger.textContent).toContain("爱");
});
