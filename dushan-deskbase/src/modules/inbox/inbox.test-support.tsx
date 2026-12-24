import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router";
import { appModules, mockAppIpc, queryWrapper } from "@/core/core.test-support";
import { Toaster } from "@/kit";
import type { AppModules } from "@/lib/generated/AppModules";
import type { InboxMessage } from "@/lib/generated/InboxMessage";
import type { ServerSession } from "@/lib/generated/ServerSession";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { InboxPage } from "./inbox-page";
import { InboxHeaderWidget } from "./inbox-widget";

export function makeServerSession(
  overrides: Partial<ServerSession> = {},
): ServerSession {
  return {
    sessionId: "1",
    serverUrl: "https://api.example.com",
    user: {
      id: "1024",
      mobile: "13800138000",
      nickname: "测试会员",
      avatar: null,
      avatarDataUrl: null,
    },
    connectedAt: "2026-12-09T08:00:00Z",
    lastRefreshedAt: null,
    deletionCancelled: false,
    refreshCount: 0,
    ...overrides,
  };
}

export function makeConnectedStatus(
  sessionOverrides: Partial<ServerSession> = {},
): ServerSessionStatus {
  return {
    state: "connected",
    session: makeServerSession(sessionOverrides),
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
}

export function makeDisconnectedStatus(): ServerSessionStatus {
  return {
    state: "disconnected",
    session: null,
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
}

export function makeInboxModules(inboxEnabled = true): AppModules {
  const withoutInbox = appModules.modules.filter(
    (module) => module.id !== "inbox",
  );
  return {
    modules: [
      ...withoutInbox,
      {
        id: "inbox",
        version: "0.1.0",
        enabled: inboxEnabled,
        core: false,
        appliedMigrations: 0,
      },
    ],
  };
}

export function makeInboxMessage(
  overrides: Partial<InboxMessage> = {},
): InboxMessage {
  return {
    id: "1001",
    userId: "1024",
    userType: 1,
    noticeId: "5001",
    noticeTitle: "系统维护公告",
    noticeContent: "今晚 22:00 进行例行维护，请提前保存未提交的数据。",
    noticeType: 1,
    readStatus: false,
    readTime: null,
    createTime: "2026-12-09T10:00:00Z",
    publisherInfo: {
      nickname: "运维团队",
      avatar: null,
    },
    ...overrides,
  };
}

export function mockInboxIpc(
  override?: Parameters<typeof mockAppIpc>[0],
  options: {
    inboxEnabled?: boolean;
    sessionStatus?: ServerSessionStatus;
  } = {},
) {
  const modules = makeInboxModules(options.inboxEnabled ?? true);
  const status = options.sessionStatus ?? makeConnectedStatus();

  return mockAppIpc((command, payload) => {
    const result = override?.(command, payload);
    if (result !== undefined) return result;
    switch (command) {
      case "app_modules_list":
        return structuredClone(modules);
      case "server_session_status":
        return structuredClone(status);
      case "inbox_unread_count":
        return 0;
      case "inbox_list":
        return { items: [], total: 0, page: 1, pageSize: 20 };
      case "inbox_get":
        return Promise.reject({
          code: "backend.server.not_found",
          params: {},
          traceId: "inbox-not-found",
        });
      case "inbox_mark_read":
      case "inbox_mark_all_read":
        return null;
      case "inbox_notify_new":
        return true;
    }
  });
}

export function renderInbox(path = "/", { widget = true } = {}) {
  const { client } = queryWrapper();
  const router = createMemoryRouter(
    [
      {
        element: (
          <>
            {widget && <InboxHeaderWidget />}
            <Outlet />
            <Toaster />
          </>
        ),
        children: [
          { path: "/", element: <h1>首页</h1> },
          { path: "/inbox", element: <InboxPage /> },
        ],
      },
    ],
    { initialEntries: [path] },
  );
  return {
    client,
    router,
    ...render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    ),
  };
}
