import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { i18n } from "@/core/i18n";
import type { InboxListInput } from "@/lib/generated/InboxListInput";
import type { InboxMessage } from "@/lib/generated/InboxMessage";
import {
  makeInboxMessage,
  mockInboxIpc,
  renderInbox,
} from "./inbox.test-support";
import { INBOX_POLL_INTERVAL_MS } from "./inbox-queries";

afterEach(() => {
  vi.useRealTimers();
});

test("站内信列表展示消息详情、筛选、搜索、分页，点击未读消息自动标已读并刷新未读数", async () => {
  let messages: InboxMessage[] = [
    makeInboxMessage({
      id: "1001",
      noticeTitle: "系统升级通知",
      noticeContent: "将于今晚 22:00 停机升级。",
      noticeType: 1,
      readStatus: false,
      readTime: null,
      publisherInfo: {
        nickname: "运维负责人",
        avatar: null,
      },
    }),
    makeInboxMessage({
      id: "1002",
      noticeTitle: "任务审批提醒",
      noticeContent: "你有一项新的任务待处理。",
      noticeType: 3,
      readStatus: true,
      readTime: "2026-12-09T11:00:00Z",
      publisherInfo: {
        nickname: null,
        avatar: null,
      },
    }),
  ];

  const calls = mockInboxIpc((command, payload) => {
    if (command === "inbox_unread_count") {
      return messages.filter((item) => !item.readStatus).length;
    }
    if (command === "inbox_list") {
      const input = (payload as { input: InboxListInput }).input;
      const filtered = messages.filter((item) => {
        if (
          input.readStatus !== undefined &&
          item.readStatus !== input.readStatus
        ) {
          return false;
        }
        if (
          input.noticeTitle &&
          !item.noticeTitle.includes(input.noticeTitle)
        ) {
          return false;
        }
        return true;
      });
      return {
        items: filtered,
        total:
          input.readStatus === undefined && !input.noticeTitle
            ? 21
            : filtered.length,
        page: input.page,
        pageSize: input.pageSize,
      };
    }
    if (command === "inbox_get") {
      const id = (payload as { input: { id: string } }).input.id;
      const found = messages.find((item) => item.id === id);
      if (found) return found;
      return Promise.reject({
        code: "backend.server.not_found",
        params: { serverMessage: "站内信不存在" },
        traceId: "inbox-get-missing",
      });
    }
    if (command === "inbox_mark_read") {
      const ids = (payload as { input: { ids: string[] } }).input.ids;
      messages = messages.map((item) =>
        ids.includes(item.id)
          ? {
              ...item,
              readStatus: true,
              readTime: "2026-12-09T12:00:00Z",
            }
          : item,
      );
      return null;
    }
    if (command === "inbox_mark_all_read") {
      messages = messages.map((item) => ({
        ...item,
        readStatus: true,
        readTime: item.readTime ?? "2026-12-09T12:05:00Z",
      }));
      return null;
    }
  });

  renderInbox("/inbox");

  await screen.findByText("系统升级通知");
  expect(screen.getByText("任务审批提醒")).toBeTruthy();
  expect(screen.getByText("运维负责人")).toBeTruthy();
  expect(screen.getByText(i18n.t("inbox.publisher.system"))).toBeTruthy();
  expect(screen.getByText(i18n.t("inbox.type.system"))).toBeTruthy();
  expect(screen.getByText(i18n.t("inbox.type.task"))).toBeTruthy();
  await screen.findByRole("status", {
    name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
  });

  // 分页跳转到下一页
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("kit.pagination.next") }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("inbox_list", {
      input: { page: 2, pageSize: 20 },
    }),
  );

  // 切换到“未读”筛选重置回第 1 页
  fireEvent.click(
    screen.getByRole("radio", { name: i18n.t("inbox.filter.unread") }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("inbox_list", {
      input: { page: 1, pageSize: 20, readStatus: false },
    }),
  );

  // 按标题搜索
  const searchInput = screen.getByLabelText(i18n.t("inbox.filter.searchLabel"));
  fireEvent.change(searchInput, { target: { value: "升级" } });
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.filter.search") }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("inbox_list", {
      input: {
        page: 1,
        pageSize: 20,
        readStatus: false,
        noticeTitle: "升级",
      },
    }),
  );

  // 打开未读消息详情弹窗，自动调用 inbox_mark_read 并展示正文
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.action.view") }),
  );
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("将于今晚 22:00 停机升级。");
  expect(calls).toHaveBeenCalledWith("inbox_get", {
    input: { id: "1001" },
  });
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("inbox_mark_read", {
      input: { sessionId: "1", ids: ["1001"] },
    }),
  );

  // 关闭详情弹窗后再检查顶栏未读徽标与页头“全部已读”状态
  fireEvent.click(
    within(dialog).getAllByRole("button", {
      name: i18n.t("inbox.detail.close"),
    })[0],
  );
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await waitFor(() =>
    expect(
      screen.queryByRole("status", {
        name: i18n.t("inbox.widget.unreadCount", { count: 1 }),
      }),
    ).toBeNull(),
  );
  await waitFor(() =>
    expect(
      (
        screen.getByRole("button", {
          name: i18n.t("inbox.markAllRead"),
        }) as HTMLButtonElement
      ).disabled,
    ).toBe(true),
  );
});

test("点击全部已读经确认后调用 inbox_mark_all_read 并清空顶栏与页头未读计数", async () => {
  let unread = 3;
  const items = [
    makeInboxMessage({ id: "2001", noticeTitle: "消息一", readStatus: false }),
    makeInboxMessage({ id: "2002", noticeTitle: "消息二", readStatus: false }),
  ];

  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return unread;
    if (command === "inbox_list") {
      return {
        items: items.map((item) => ({ ...item, readStatus: unread === 0 })),
        total: items.length,
        page: 1,
        pageSize: 20,
      };
    }
    if (command === "inbox_mark_all_read") {
      unread = 0;
      return null;
    }
  });

  renderInbox("/inbox");
  await screen.findByText("消息一");
  const markAllButton = screen.getByRole("button", {
    name: i18n.t("inbox.markAllRead"),
  }) as HTMLButtonElement;
  await waitFor(() => expect(markAllButton.disabled).toBe(false));

  fireEvent.click(markAllButton);
  const confirmDialog = await screen.findByRole("alertdialog");
  fireEvent.click(
    within(confirmDialog).getByRole("button", {
      name: i18n.t("inbox.markAllReadConfirmAction"),
    }),
  );

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("inbox_mark_all_read", {
      input: { sessionId: "1" },
    }),
  );
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  await waitFor(() => expect(markAllButton.disabled).toBe(true));
  expect(screen.getByText(i18n.t("inbox.allReadSummary"))).toBeTruthy();
  expect(screen.queryByRole("status")).toBeNull();
});

test("标记已读或读取不存在的详情失败时展示 IpcErrorMessage 追踪编号", async () => {
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return 1;
    if (command === "inbox_list") {
      return {
        items: [makeInboxMessage({ id: "3001", readStatus: false })],
        total: 1,
        page: 1,
        pageSize: 20,
      };
    }
    if (command === "inbox_mark_read") {
      return Promise.reject({
        code: "backend.server.error",
        params: {},
        traceId: "inbox-mark-err",
      });
    }
    if (command === "inbox_get") {
      return Promise.reject({
        code: "backend.server.not_found",
        params: {},
        traceId: "inbox-detail-404",
      });
    }
  });

  renderInbox("/inbox");
  await screen.findByText("系统维护公告");
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.action.markRead") }),
  );
  await screen.findByText(/inbox-mark-err/);

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.action.view") }),
  );
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText(/inbox-detail-404/);
});

test("站内信详情按富文本渲染 HTML 正文并过滤危险内容与远程图片", async () => {
  const richMessage = makeInboxMessage({
    id: "4001",
    noticeTitle: "富文本安全展示验证",
    noticeContent:
      '<p>富文本安全验证正文</p><img class="vben-tiptap__image" src="x"><p>正常正文结尾 &lt;img src=x onerror=alert(1)&gt; &lt;script&gt;alert(1)&lt;/script&gt;</p>',
    readStatus: true,
  });

  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return 0;
    if (command === "inbox_list") {
      return {
        items: [richMessage],
        total: 1,
        page: 1,
        pageSize: 20,
      };
    }
    if (command === "inbox_get") return richMessage;
  });

  renderInbox("/inbox");
  await screen.findByText("富文本安全展示验证");
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("inbox.action.view") }),
  );

  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("富文本安全验证正文");
  expect(dialog.querySelector("img,script")).toBeNull();
  expect(
    within(dialog).getByText(i18n.t("kit.richText.imagePlaceholder")),
  ).toBeTruthy();
  expect(
    within(dialog).getByText(
      "正常正文结尾 <img src=x onerror=alert(1)> <script>alert(1)</script>",
    ),
  ).toBeTruthy();
});

test("未读数加载中或请求失败时不显示全部已读，且禁用全部已读按钮", async () => {
  const pendingView = (() => {
    mockInboxIpc((command) => {
      if (command === "inbox_unread_count") {
        return new Promise<number>(() => {});
      }
      if (command === "inbox_list") {
        return {
          items: [makeInboxMessage({ id: "6001", readStatus: false })],
          total: 1,
          page: 1,
          pageSize: 20,
        };
      }
    });
    return renderInbox("/inbox");
  })();

  await screen.findByText("系统维护公告");
  expect(screen.queryByText(i18n.t("inbox.allReadSummary"))).toBeNull();
  expect(
    (
      screen.getByRole("button", {
        name: i18n.t("inbox.markAllRead"),
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
  pendingView.unmount();

  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") {
      return Promise.reject({
        code: "backend.network.unreachable",
        params: {},
        traceId: "unread-fail-trace",
      });
    }
    if (command === "inbox_list") {
      return {
        items: [makeInboxMessage({ id: "6002", readStatus: false })],
        total: 1,
        page: 1,
        pageSize: 20,
      };
    }
  });

  renderInbox("/inbox", { widget: false });
  await screen.findByText(i18n.t("inbox.unreadFailed"));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.queryByText(i18n.t("inbox.allReadSummary"))).toBeNull();
  expect(
    (
      screen.getByRole("button", {
        name: i18n.t("inbox.markAllRead"),
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});

test("站内信页按周期自动刷新列表，即使未读总数保持不变也能拉到新消息", async () => {
  let title = "初始未读消息";
  const calls = mockInboxIpc((command) => {
    if (command === "inbox_unread_count") return 1;
    if (command === "inbox_list") {
      return {
        items: [
          makeInboxMessage({
            id: "7001",
            noticeTitle: title,
            readStatus: false,
          }),
        ],
        total: 1,
        page: 1,
        pageSize: 20,
      };
    }
  });

  const view = renderInbox("/inbox");
  await screen.findByText("初始未读消息");
  const before = calls.mock.calls.filter(
    ([command]) => command === "inbox_list",
  ).length;

  vi.useFakeTimers();
  await act(async () => {
    await view.client.invalidateQueries({ queryKey: ["inbox"] });
    await vi.advanceTimersByTimeAsync(1);
  });
  const afterSync = calls.mock.calls.filter(
    ([command]) => command === "inbox_list",
  ).length;
  title = "同未读数替换的新消息";
  await act(async () => {
    await vi.advanceTimersByTimeAsync(INBOX_POLL_INTERVAL_MS + 10);
  });
  const afterPoll = calls.mock.calls.filter(
    ([command]) => command === "inbox_list",
  ).length;
  expect(afterPoll).toBeGreaterThan(Math.max(before, afterSync));
  expect(screen.getByText("同未读数替换的新消息")).toBeTruthy();
  view.unmount();
});

test("消息发布时间非法时立即抛错而不向 time.dateTime 回写原始非法文本", async () => {
  const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
  try {
    const { Component } = await import("react");
    class CatchBoundary extends Component<
      { children: React.ReactNode },
      { error: Error | null }
    > {
      state = { error: null as Error | null };
      static getDerivedStateFromError(error: Error) {
        return { error };
      }
      render() {
        return this.state.error ? (
          <p data-testid="inbox-caught">{this.state.error.message}</p>
        ) : (
          this.props.children
        );
      }
    }

    mockInboxIpc((command) => {
      if (command === "inbox_unread_count") return 1;
      if (command === "inbox_list") {
        return {
          items: [
            makeInboxMessage({
              id: "8001",
              createTime: "2026-02-30T10:00:00Z",
            }),
          ],
          total: 1,
          page: 1,
          pageSize: 20,
        };
      }
    });

    const { QueryClientProvider } = await import("@tanstack/react-query");
    const { render } = await import("@testing-library/react");
    const { createMemoryRouter, RouterProvider } = await import("react-router");
    const { queryWrapper } = await import("@/core/core.test-support");
    const { serverSessionKey } = await import("@/core/server-session");
    const { InboxPage } = await import("./inbox-page");
    const { makeConnectedStatus, makeInboxModules } = await import(
      "./inbox.test-support"
    );

    const { client } = queryWrapper();
    client.setQueryData(["app", "modules"], makeInboxModules());
    client.setQueryData(serverSessionKey, makeConnectedStatus());
    const router = createMemoryRouter(
      [
        {
          path: "/inbox",
          element: (
            <CatchBoundary>
              <InboxPage />
            </CatchBoundary>
          ),
        },
      ],
      { initialEntries: ["/inbox"] },
    );
    render(
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    expect(await screen.findByTestId("inbox-caught")).toHaveProperty(
      "textContent",
      "Invalid server datetime: 2026-02-30T10:00:00Z",
    );
  } finally {
    errorSpy.mockRestore();
  }
});

test("未读数先失败时只显示列表加载，列表失败后重试同时刷新两项", async () => {
  let rejectList!: (error: unknown) => void;
  const pending = new Promise((_, reject) => {
    rejectList = reject;
  });
  const error = {
    code: "backend.network.unreachable",
    params: {},
    traceId: "list-offline",
  };
  let lists = 0;
  let counts = 0;
  mockInboxIpc((command) => {
    if (command === "inbox_unread_count") {
      return ++counts === 1
        ? Promise.reject({ ...error, traceId: "count-offline" })
        : 1;
    }
    if (command === "inbox_list") {
      return ++lists === 1
        ? pending
        : {
            items: [
              makeInboxMessage({ id: "6003", noticeTitle: "重试后的消息" }),
            ],
            total: 1,
            page: 1,
            pageSize: 20,
          };
    }
  });
  renderInbox("/inbox", { widget: false });
  await screen.findByText(i18n.t("inbox.unreadFailed"));
  expect(screen.getByText(i18n.t("inbox.loading"))).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  await act(async () => rejectList(error));
  expect((await screen.findByRole("alert")).textContent).toContain(
    "list-offline",
  );
  expect(screen.queryByText(i18n.t("inbox.loading"))).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("kit.error.retry") }),
  );
  await screen.findByText("重试后的消息");
  expect([lists, counts]).toEqual([2, 2]);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("刷新失败保留旧站内信列表", async () => {
  let offline = false;
  mockInboxIpc((command) => {
    if (command === "inbox_list") {
      if (offline)
        return Promise.reject({
          code: "backend.network.unreachable",
          params: {},
          traceId: "stale-list",
        });
      return {
        items: [makeInboxMessage({ id: "6004", noticeTitle: "上次的消息" })],
        total: 1,
        page: 1,
        pageSize: 20,
      };
    }
  });
  const { client } = renderInbox("/inbox", { widget: false });
  await screen.findByText("上次的消息");
  offline = true;
  await act(async () => {
    await client.invalidateQueries({ queryKey: ["inbox"] });
  });
  await screen.findByText(/stale-list/);
  expect(screen.getByText("上次的消息")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: i18n.t("kit.error.retry") }),
  ).toBeTruthy();
});
