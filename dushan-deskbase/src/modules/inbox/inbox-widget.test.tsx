import { onlineManager, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { i18n } from "@/core/i18n";
import { createQueryClient } from "@/core/query-client";
import { serverSessionKey } from "@/core/server-session";
import { Toaster, toast } from "@/kit";
import {
  makeConnectedStatus,
  makeDisconnectedStatus,
  makeInboxMessage,
  makeInboxModules,
  mockInboxIpc,
  renderInbox,
} from "./inbox.test-support";
import { InboxPage } from "./inbox-page";
import {
  INBOX_POLL_INTERVAL_MS,
  useInboxMarkAllRead,
  useInboxMarkRead,
} from "./inbox-queries";
import { InboxHeaderWidget } from "./inbox-widget";

vi.mock("sonner", async (importOriginal) => {
  const original = await importOriginal<typeof import("sonner")>();
  return {
    ...original,
    toast: Object.assign(vi.fn(original.toast), original.toast),
  };
});

const defaultClients: ReturnType<typeof createQueryClient>[] = [];

function renderInboxWithDefaultClient(path = "/") {
  const client = createQueryClient();
  defaultClients.push(client);
  const router = createMemoryRouter(
    [
      {
        element: (
          <>
            <InboxHeaderWidget />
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

afterEach(() => {
  toast.dismiss();
  vi.mocked(toast).mockClear();
  for (const client of defaultClients) client.clear();
  defaultClients.length = 0;
  vi.useRealTimers();
});

test("首次拿到未读数只记录基准不弹通知，显示徽标并在超过 99 时展示 99+", async () => {
  let unread = 120;
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
  });

  const view = renderInbox("/");
  const badge = await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 120 }),
  });
  expect(badge.textContent).toBe("99+");
  expect(
    calls.mock.calls.some(([command]) => command === "inbox_notify_new"),
  ).toBe(false);
  expect(toast).not.toHaveBeenCalled();

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.widget.open") }),
  );
  await waitFor(() =>
    expect(view.router.state.location.pathname).toBe("/inbox"),
  );

  unread = 0;
  await act(async () => {
    await view.client.invalidateQueries({ queryKey: ["inbox"] });
  });
  await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
});

test("每 60 秒轮询未读数；增长时触发桌面通知并弹出通知，卸载后停止轮询", async () => {
  let unread = 2;
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") return true;
  });

  const view = renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 2 }),
  });
  expect(toast).not.toHaveBeenCalled();

  vi.useFakeTimers();
  await act(async () => {
    await view.client.invalidateQueries({ queryKey: ["inbox"] });
    await vi.advanceTimersByTimeAsync(1);
  });
  const countPolls = () =>
    calls.mock.calls.filter(([command]) => command === "inbox_unread_count")
      .length;
  const before = countPolls();

  unread = 5;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS + 10);
  });

  expect(countPolls()).toBe(before + 1);
  expect(
    screen.getByRole("status", {
      name: i18n.t("inbox.widget.unreadCount", { count: 5 }),
    }),
  ).toBeTruthy();
  expect(calls).toHaveBeenCalledWith("inbox_notify_new", {
    input: { addedCount: 3, unreadCount: 5 },
  });
  expect(toast).toHaveBeenCalledTimes(1);
  expect(toast).toHaveBeenCalledWith(
    i18n.t("inbox.toast.title"),
    expect.objectContaining({
      description: i18n.t("inbox.toast.body", { added: 3, count: 5 }),
      closeButton: true,
    }),
  );

  // 未读数不变或变小均不弹通知
  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS + 10);
  });
  expect(toast).toHaveBeenCalledTimes(1);

  unread = 3;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS + 10);
  });
  expect(toast).toHaveBeenCalledTimes(1);
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_notify_new"),
  ).toHaveLength(1);

  // 降回 3 后再次增长到 4，只按新增 1 条通知
  unread = 4;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS + 10);
  });
  expect(calls).toHaveBeenCalledWith("inbox_notify_new", {
    input: { addedCount: 1, unreadCount: 4 },
  });
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_notify_new"),
  ).toHaveLength(2);
  expect(toast).toHaveBeenCalledTimes(2);

  view.unmount();
  const stopped = countPolls();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS * 2);
  });
  expect(countPolls()).toBe(stopped);
});

test("点击新站内信 toast 动作按钮会关闭提示并直接导航到 /inbox", async () => {
  let unread = 1;
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") return true;
  });
  const dismiss = vi.spyOn(toast, "dismiss");

  const view = renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  unread = 3;
  fireEvent.focus(window);

  await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
  expect(calls).toHaveBeenCalledWith("inbox_notify_new", {
    input: { addedCount: 2, unreadCount: 3 },
  });

  const toastId = vi.mocked(toast).mock.calls[0][1]?.id;
  const otherId = toast("其他提示");
  fireEvent.click(
    await screen.findByRole("button", { name: i18n.t("inbox.toast.open") }),
  );
  expect(dismiss).toHaveBeenCalledWith(toastId);
  expect(dismiss).not.toHaveBeenCalledWith(otherId);
  expect(dismiss).not.toHaveBeenCalledWith();
  await waitFor(() =>
    expect(view.router.state.location.pathname).toBe("/inbox"),
  );
  expect(screen.getByText("其他提示")).toBeTruthy();
});

test("点击顶栏站内信入口进入站内信页时只收起新消息提示，不影响其他提示", async () => {
  let unread = 1;
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") return true;
  });
  const dismiss = vi.spyOn(toast, "dismiss");

  const view = renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  unread = 2;
  fireEvent.focus(window);
  await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
  const toastId = vi.mocked(toast).mock.calls[0][1]?.id;

  const otherId = toast("独立成功提示");
  await screen.findByText("独立成功提示");

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.widget.open") }),
  );
  expect(dismiss).toHaveBeenCalledWith(toastId);
  expect(dismiss).not.toHaveBeenCalledWith(otherId);
  expect(dismiss).not.toHaveBeenCalledWith();
  await waitFor(() =>
    expect(view.router.state.location.pathname).toBe("/inbox"),
  );
  await waitFor(() =>
    expect(screen.queryByText(i18n.t("inbox.toast.title"))).toBeNull(),
  );
  expect(screen.getByText("独立成功提示")).toBeTruthy();
});

test("经其他导航进入站内信页时只收起站内信提示，不影响其他提示", async () => {
  let unread = 1;
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") return true;
  });
  const dismiss = vi.spyOn(toast, "dismiss");

  const view = renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  unread = 2;
  fireEvent.focus(window);
  await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
  const firstToastId = vi.mocked(toast).mock.calls[0][1]?.id;

  const otherId = toast("保留提示");
  await screen.findByText("保留提示");

  await act(async () => {
    await view.router.navigate("/inbox");
  });
  await waitFor(() => expect(dismiss).toHaveBeenCalledWith(firstToastId));
  expect(dismiss).not.toHaveBeenCalledWith(otherId);
  expect(dismiss).not.toHaveBeenCalledWith();
  await waitFor(() =>
    expect(screen.queryByText(i18n.t("inbox.toast.title"))).toBeNull(),
  );
  expect(screen.getByText("保留提示")).toBeTruthy();

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.widget.open") }),
  );
  expect(dismiss).not.toHaveBeenCalledWith(otherId);
  expect(dismiss).not.toHaveBeenCalledWith();
  expect(screen.getByText("保留提示")).toBeTruthy();
});

test("切换账号或退出登录后重置基准计数并清理本组件弹出的 toast", async () => {
  let unread = 1;
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") return true;
  });
  const dismiss = vi.spyOn(toast, "dismiss");

  const view = renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  unread = 2;
  fireEvent.focus(window);
  await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
  const toastId = vi.mocked(toast).mock.calls[0][1]?.id;

  // 切换到另一个远端会员，高未读数仅记录为新账号基准，不应误报
  unread = 9;
  await act(async () => {
    view.client.setQueryData(
      serverSessionKey,
      makeConnectedStatus({
        user: {
          id: "2048",
          mobile: "13900139000",
          nickname: "Alice",
          avatar: null,
          avatarDataUrl: null,
        },
      }),
    );
  });

  await waitFor(() => expect(dismiss).toHaveBeenCalledWith(toastId));
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 9 }),
  });
  expect(toast).toHaveBeenCalledTimes(1);
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_notify_new"),
  ).toHaveLength(1);

  // 退出远端会话后隐藏部件且停止查询
  await act(async () => {
    view.client.setQueryData(serverSessionKey, makeDisconnectedStatus());
  });
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: i18n.t("inbox.widget.open") }),
    ).toBeNull(),
  );
});

test.each(["disconnected", "disabled"] as const)(
  "未连接服务器或模块停用时不发起站内信查询：%s",
  async (mode) => {
    const calls = mockInboxIpc(undefined, {
      inboxEnabled: mode !== "disabled",
      sessionStatus:
        mode === "disconnected"
          ? makeDisconnectedStatus()
          : makeConnectedStatus(),
    });
    const view = renderInbox("/");
    await waitFor(() =>
      expect(view.client.getQueryState(["app", "modules"])?.status).toBe(
        "success",
      ),
    );
    if (mode === "disconnected") {
      await waitFor(() =>
        expect(view.client.getQueryState(serverSessionKey)?.status).toBe(
          "success",
        ),
      );
    }
    fireEvent.focus(window);
    expect(
      calls.mock.calls.some(([command]) => command.startsWith("inbox_")),
    ).toBe(false);
    expect(
      screen.queryByRole("button", { name: i18n.t("inbox.widget.open") }),
    ).toBeNull();
    expect(makeInboxModules(false).modules.some((m) => m.id === "inbox")).toBe(
      true,
    );
  },
);

test("默认查询客户端遇到会话过期时立即失效会话且不再重试", async () => {
  vi.useFakeTimers();
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") {
      return Promise.reject({
        code: "backend.auth.session_expired",
        params: {},
        traceId: "expired-poll-1",
      });
    }
  });

  renderInboxWithDefaultClient("/");

  await act(async () => {
    await vi.advanceTimersByTimeAsync(50);
  });
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_unread_count"),
  ).toHaveLength(1);
  expect(
    calls.mock.calls.filter(([command]) => command === "server_session_status"),
  ).toHaveLength(2);

  await act(async () => {
    await vi.advanceTimersByTimeAsync(8_000);
  });
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_unread_count"),
  ).toHaveLength(1);
});

test("默认查询客户端持续限流时轮询不因默认重试放大请求", async () => {
  vi.useFakeTimers();
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") {
      return Promise.reject({
        code: "backend.server.rate_limited",
        params: {},
        traceId: "rate-limit-1",
      });
    }
  });

  renderInboxWithDefaultClient("/");

  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS * 3 + 10_000);
  });

  const totalCalls = calls.mock.calls.filter(
    ([command]) => command === "inbox_unread_count",
  ).length;
  expect(totalCalls).toBeLessThanOrEqual(4);
});

test("窗口隐藏到后台时单次断网不会卡住后台轮询，网络恢复后仍能收到新消息通知", async () => {
  vi.useFakeTimers();
  let visibility: DocumentVisibilityState = "visible";
  const originalVisibility = Object.getOwnPropertyDescriptor(
    document,
    "visibilityState",
  );
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => visibility,
  });

  try {
    let unread = 1;
    let transientFailOnce = false;
    const calls = mockInboxIpc((command) => {
      if (command === "inbox_unread_count") {
        if (transientFailOnce) {
          transientFailOnce = false;
          return Promise.reject({
            code: "backend.network.unreachable",
            params: {},
            traceId: "blip-1",
          });
        }
        return unread;
      }
      if (command === "inbox_notify_new") return true;
    });

    renderInboxWithDefaultClient("/");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(
      calls.mock.calls.filter(([command]) => command === "inbox_unread_count"),
    ).toHaveLength(1);

    visibility = "hidden";
    document.dispatchEvent(new Event("visibilitychange"));
    transientFailOnce = true;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS + 100);
    });

    unread = 3;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS * 2 + 100);
    });

    expect(calls).toHaveBeenCalledWith("inbox_notify_new", {
      input: { addedCount: 2, unreadCount: 3 },
    });
  } finally {
    if (originalVisibility) {
      Object.defineProperty(document, "visibilityState", originalVisibility);
    } else {
      delete (document as unknown as Record<string, unknown>).visibilityState;
    }
  }
});

test("已在站内信页时收到新消息只刷新列表，不发桌面通知也不弹提示框", async () => {
  let unread = 1;
  let messages = [
    makeInboxMessage({
      id: "5001",
      noticeTitle: "原有站内信",
      readStatus: false,
    }),
  ];
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_list") {
      return {
        items: messages,
        total: messages.length,
        page: 1,
        pageSize: 20,
      };
    }
    if (command === "inbox_notify_new") return true;
  });

  renderInbox("/inbox");
  await screen.findByText("原有站内信");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });
  const listCallsBefore = calls.mock.calls.filter(
    ([command]) => command === "inbox_list",
  ).length;

  unread = 2;
  messages = [
    makeInboxMessage({
      id: "5002",
      noticeTitle: "新到达的站内信",
      readStatus: false,
    }),
    ...messages,
  ];
  fireEvent.focus(window);

  await waitFor(() =>
    expect(
      screen.getByRole("status", {
        name: i18n.t("inbox.widget.unreadCount", { count: 2 }),
      }),
    ).toBeTruthy(),
  );
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_notify_new"),
  ).toHaveLength(0);
  expect(toast).not.toHaveBeenCalled();
  await screen.findByText("新到达的站内信");
  expect(
    calls.mock.calls.filter(([command]) => command === "inbox_list").length,
  ).toBeGreaterThan(listCallsBefore);
});

test("桌面通知投递失败时弹出带追踪编号的错误提示，策略跳过返回 false 时不报错", async () => {
  let unread = 1;
  let notifyMode: "skip" | "fail" = "skip";
  const errorToast = vi.spyOn(toast, "error");
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") {
      if (notifyMode === "skip") return false;
      return Promise.reject({
        code: "notify.desktop.failed",
        params: {},
        traceId: "inbox-desktop-fail",
      });
    }
  });

  renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  unread = 2;
  fireEvent.focus(window);
  await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
  expect(errorToast).not.toHaveBeenCalled();

  notifyMode = "fail";
  unread = 3;
  fireEvent.focus(window);
  await waitFor(() => expect(errorToast).toHaveBeenCalledTimes(1));
  const [, options] = errorToast.mock.calls[0];
  expect(String(options?.description)).toContain("inbox-desktop-fail");
});

test("组件卸载后迟到的桌面通知失败回调不弹出错误提示", async () => {
  let unread = 1;
  let rejectNotify!: (error: unknown) => void;
  const errorToast = vi.spyOn(toast, "error");
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_notify_new") {
      return new Promise<boolean>((_, reject) => {
        rejectNotify = reject;
      });
    }
  });

  const view = renderInbox("/");
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  unread = 2;
  fireEvent.focus(window);
  await waitFor(() => expect(rejectNotify).toBeDefined());

  view.unmount();
  await act(async () => {
    rejectNotify({
      code: "notify.desktop.failed",
      params: {},
      traceId: "late-unmounted-notify-err",
    });
    await Promise.resolve();
  });

  expect(errorToast).not.toHaveBeenCalled();
});

test("收件箱全部已读与批量已读在调用 mutate 后同步换会话时仍绑定原会话标识", async () => {
  const calls = mockInboxIpc(undefined, {
    sessionStatus: makeConnectedStatus({ sessionId: "21" }),
  });
  const client = createQueryClient();
  defaultClients.push(client);
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );

  const markAll = renderHook(() => useInboxMarkAllRead(), { wrapper });
  await waitFor(() => expect(markAll.result.current.active).toBe(true));

  let markAllPromise: Promise<null> | undefined;
  let markAllInvokedBeforeSwitch = false;
  await act(async () => {
    markAllPromise = markAll.result.current.mutateAsync();
    markAllInvokedBeforeSwitch = calls.mock.calls.some(
      ([cmd]) => cmd === "inbox_mark_all_read",
    );
    client.setQueryData(
      serverSessionKey,
      makeConnectedStatus({ sessionId: "22" }),
    );
    await Promise.allSettled([markAllPromise]);
  });

  expect(markAllInvokedBeforeSwitch).toBe(false);
  const markAllSent = calls.mock.calls.filter(
    ([cmd]) => cmd === "inbox_mark_all_read",
  );
  expect(markAllSent).toHaveLength(1);
  expect(markAllSent[0][1]).toEqual({ input: { sessionId: "21" } });

  const markRead = renderHook(() => useInboxMarkRead(), { wrapper });
  await waitFor(() => expect(markRead.result.current.active).toBe(true));

  let markReadPromise: Promise<null> | undefined;
  await act(async () => {
    markReadPromise = markRead.result.current.mutateAsync(["1001", "1002"]);
    client.setQueryData(
      serverSessionKey,
      makeConnectedStatus({ sessionId: "23" }),
    );
    await Promise.allSettled([markReadPromise]);
  });

  const markReadSent = calls.mock.calls.filter(
    ([cmd]) => cmd === "inbox_mark_read",
  );
  expect(markReadSent).toHaveLength(1);
  expect(markReadSent[0][1]).toEqual({
    input: { sessionId: "22", ids: ["1001", "1002"] },
  });
});

test("离线或初次未读数查询失败时展示不可用告警和可访问说明，轮询失败不弹提示", async () => {
  const previousOnline = onlineManager.isOnline();
  vi.useFakeTimers();
  onlineManager.setOnline(false);
  const errorToast = vi.spyOn(toast, "error");
  try {
    const calls = mockInboxIpc((command) => {
      if (command === "inbox_unread_count") {
        return Promise.reject({
          code: "backend.network.unreachable",
          params: {},
          traceId: "unread-offline-1",
        });
      }
    });

    const { client } = renderInboxWithDefaultClient("/");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });

    const states = client
      .getQueryCache()
      .getAll()
      .filter((query) => query.queryKey.includes("unread"))
      .map((query) => query.state.status);
    expect(states).toEqual(["error"]);
    expect(
      calls.mock.calls.filter(([cmd]) => cmd === "inbox_unread_count"),
    ).toHaveLength(1);

    const open = screen.getByRole("button", {
      name: i18n.t("inbox.widget.open"),
    });
    expect(screen.queryByRole("status")).toBeNull();
    const alert = screen.getByRole("alert", {
      name: i18n.t("inbox.widget.unreadUnavailable"),
    });
    expect(alert.textContent).toBe("!");
    const describedById = open.getAttribute("aria-describedby");
    expect(describedById).toBeTruthy();
    const description = document.getElementById(describedById ?? "");
    expect(description?.textContent).toContain(
      i18n.t("inbox.widget.unreadUnavailable"),
    );
    expect(description?.textContent).toContain(
      i18n.t("errors.backend.network.unreachable"),
    );
    expect(open.getAttribute("title")).toContain(
      i18n.t("inbox.widget.unreadUnavailable"),
    );

    // 多次轮询持续失败不得弹 toast
    await act(async () => {
      await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS * 2 + 100);
    });
    expect(toast).not.toHaveBeenCalled();
    expect(errorToast).not.toHaveBeenCalled();
  } finally {
    onlineManager.setOnline(previousOnline);
  }
});

test("未读数为合法的 0 时区分于加载中和失败，不显示角标也不显示告警", async () => {
  let resolveUnread!: (count: number) => void;
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") {
      return new Promise<number>((resolve) => {
        resolveUnread = resolve;
      });
    }
  });

  const { client } = renderInbox("/");
  const open = await screen.findByRole("button", {
    name: i18n.t("inbox.widget.open"),
  });
  expect(open.getAttribute("aria-busy")).toBe("true");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();

  await act(async () => {
    resolveUnread(0);
    await Promise.resolve();
  });

  await waitFor(() => {
    const unreadQuery = client
      .getQueryCache()
      .getAll()
      .find((query) => query.queryKey.includes("unread"));
    expect(unreadQuery?.state.status).toBe("success");
    expect(unreadQuery?.state.data).toBe(0);
  });
  expect(open.getAttribute("aria-busy")).toBeNull();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByRole("status")).toBeNull();
  expect(open.hasAttribute("aria-describedby")).toBe(false);
  expect(open.getAttribute("title")).toBeNull();
});

test("已有未读缓存后再次轮询失败时保留旧数并标明未更新，恢复后回到正常角标且不弹提示", async () => {
  let unread = 4;
  let shouldFail = false;
  const errorToast = vi.spyOn(toast, "error");
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") {
      if (shouldFail) {
        return Promise.reject({
          code: "backend.network.unreachable",
          params: {},
          traceId: "unread-stale-1",
        });
      }
      return unread;
    }
  });

  renderInbox("/");
  const initialBadge = await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 4 }),
  });
  expect(initialBadge.textContent).toBe("4");
  expect(screen.queryByRole("alert")).toBeNull();

  shouldFail = true;
  fireEvent.focus(window);

  const staleAlert = await screen.findByRole("alert", {
    name: i18n.t("inbox.widget.unreadStale", { count: 4 }),
  });
  expect(staleAlert.textContent).toContain("4");
  expect(screen.queryByRole("status")).toBeNull();

  const open = screen.getByRole("button", {
    name: i18n.t("inbox.widget.open"),
  });
  const describedById = open.getAttribute("aria-describedby");
  expect(describedById).toBeTruthy();
  const description = document.getElementById(describedById ?? "");
  expect(description?.textContent).toContain("未读数没有更新，上次是 4 条。");
  expect(description?.textContent).toContain(
    i18n.t("errors.backend.network.unreachable"),
  );
  expect(open.getAttribute("title")).toContain("未读数没有更新，上次是 4 条。");
  expect(toast).not.toHaveBeenCalled();
  expect(errorToast).not.toHaveBeenCalled();

  shouldFail = false;
  unread = 4;
  fireEvent.focus(window);
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 4 }),
  });
  expect(screen.queryByRole("alert")).toBeNull();
});
