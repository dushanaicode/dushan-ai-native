import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { expect, test } from "vitest";
import { authKey } from "@/core/auth";
import { activeAuth, queryWrapper } from "@/core/core.test-support";
import { EditSessionsProvider } from "@/core/edit-sessions";
import { serverSessionKey } from "@/core/server-session";
import { emitWindowEvent } from "@/core/window-events";
import type { ChatHint } from "@/lib/generated/ChatHint";
import type { ChatSendInput } from "@/lib/generated/ChatSendInput";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import type { StreamChannel } from "@/lib/ipc/stream";
import { ChatWidget } from "./chat-window";

const streamId = "019a41a8-9000-7000-8000-000000000002";
const nextStreamId = "019a41a8-9000-7000-8000-000000000003";
const session = {
  sessionId: "1",
  serverUrl: "https://example.org",
  user: {
    id: "4",
    mobile: null,
    nickname: "渡山",
    avatar: null,
    avatarDataUrl: null,
  },
  connectedAt: "2026-12-18T10:00:00Z",
  lastRefreshedAt: null,
  refreshCount: 0,
  deletionCancelled: false,
};
const connected = {
  state: "connected",
  session,
  rememberedMobile: null,
  expiredReason: null,
  webviewOrigin: "http://tauri.localhost",
} satisfies ServerSessionStatus;
const waiting = {
  conversationId: "79",
  roundNo: 1,
  version: 1,
  state: "waiting",
  lastSeq: "2",
  aheadCount: 0,
  hasOnlineAgent: false,
};
const item = (seq: string, text: string) => ({
  kind: "text",
  id: seq,
  seq,
  createdAt: "2026-12-18T10:01:00Z",
  senderDomain: "member",
  senderName: null,
  text,
});
const page = {
  items: [item("1", "第一条"), item("2", "第二条")],
  lastSeq: "2",
  version: 1,
};
const hint = (seq: string): ChatHint => ({
  type: "message",
  conversationId: "79",
  seq,
});

function delayedPage() {
  let resolve!: (value: typeof page) => void;
  const promise = new Promise<typeof page>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function start(handle: (name: string, input: unknown) => unknown) {
  const { client, wrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, connected);
  client.setQueryData(authKey, activeAuth);
  let channel: StreamChannel<ChatHint>;
  let watches = 0;
  const calls = mockIpc((name, args) => {
    if (name === "customerservice_watch") {
      channel = (args as { channel: StreamChannel<ChatHint> }).channel;
      channel.onmessage({
        type: "started",
        streamId: ++watches === 1 ? streamId : nextStreamId,
      });
      return null;
    }
    if (name === "account_auth_status") return activeAuth;
    if (name === "app_stream_cancel" || name.startsWith("app_window_edit_"))
      return null;
    return handle(name, (args as { input: unknown }).input);
  });
  const router = createMemoryRouter([
    {
      path: "/",
      element: (
        <EditSessionsProvider>
          <ChatWidget />
        </EditSessionsProvider>
      ),
    },
  ]);
  const view = render(<RouterProvider router={router} />, {
    wrapper,
    reactStrictMode: true,
  });
  fireEvent.click(screen.getByRole("button", { name: "联系客服" }));
  const emit = (data: ChatHint) =>
    act(() => channel.onmessage({ type: "delta", seq: 1, data }));
  const expire = () =>
    act(() =>
      channel.onmessage({
        type: "failed",
        code: "backend.auth.session_expired",
        params: {},
      }),
    );
  const stopped = () =>
    act(() =>
      channel.onmessage({
        type: "progress",
        current: null,
        total: null,
        messageKey: null,
        params: { connection: "failed" },
      }),
    );
  return { calls, client, emit, expire, stopped, unmount: view.unmount };
}
function send(text: string, name = "发送") {
  fireEvent.change(screen.getByRole("textbox"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name }));
}

test("首次重试用尽后保留历史和发送，刷新才重连并沿用待发请求", async () => {
  const writes: ChatSendInput[] = [];
  const { calls, emit, stopped } = start((name, input) => {
    if (name === "customerservice_current") return waiting;
    if (name === "customerservice_history") return page;
    if (name === "customerservice_send") {
      writes.push(input as ChatSendInput);
      throw {
        code: "customerservice.send.not_sent",
        params: {},
        traceId: "send",
      };
    }
    throw Error(name);
  });
  await screen.findByText("第二条");
  for (let i = 0; i < 6; i++) emit({ type: "disconnected" });
  expect(screen.getByText("正在连接…")).toBeTruthy();
  stopped();
  expect(screen.getByText("连接失败")).toBeTruthy();
  expect(screen.getByText("第二条")).toBeTruthy();
  send("继续咨询");
  await screen.findByRole("button", { name: "重试发送" });
  expect(writes[0].scope.streamId).toBe(streamId);
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_watch"),
  ).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "刷新" }));
  await screen.findByText("正在连接…");
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_watch"),
  ).toHaveLength(2);
  expect(calls).toHaveBeenCalledWith("customerservice_current", {
    input: { sessionId: "1", streamId: nextStreamId },
  });
  expect(writes).toHaveLength(1);
  emit({ type: "connected" });
  expect(screen.getByText("实时在线")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "重试发送" }));
  await waitFor(() => expect(writes).toHaveLength(2));
  expect(writes[1]).toEqual({
    ...writes[0],
    scope: { sessionId: "1", streamId: nextStreamId },
  });
});

test("刷新重连等待旧流读完历史，连续刷新只换流一次", async () => {
  const pending = delayedPage();
  const { calls, stopped } = start((name) => {
    if (name === "customerservice_current") return waiting;
    if (name === "customerservice_history") return pending.promise;
    throw Error(name);
  });
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      "customerservice_history",
      expect.anything(),
    ),
  );
  stopped();
  act(() => {
    window.dispatchEvent(new Event("focus"));
  });
  const retry = screen.getByRole("button", { name: "刷新" });
  fireEvent.click(retry);
  fireEvent.click(retry);
  expect(calls).not.toHaveBeenCalledWith(
    "app_stream_cancel",
    expect.anything(),
  );
  pending.resolve(page);
  await screen.findByText("第二条");
  await screen.findByText("正在连接…");
  expect(calls).toHaveBeenCalledWith("app_stream_cancel", {
    input: { streamId },
  });
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_current"),
  ).toHaveLength(2);
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_watch"),
  ).toHaveLength(2);
});

test("冷开即订阅，快照期间缓存最高水位，断线后不重复插入，关闭即取消", async () => {
  const first = delayedPage();
  const { emit, calls, unmount } = start((name, input) => {
    if (name === "customerservice_current") return waiting;
    if (name === "customerservice_history") {
      if ((input as { afterSeq: string | null }).afterSeq === null)
        return first.promise;
      return { version: 1, lastSeq: "3", items: [item("3", "新内容")] };
    }
    throw Error(name);
  });
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith(
      "customerservice_history",
      expect.anything(),
    ),
  );
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_watch"),
  ).toHaveLength(1);
  expect(screen.getByText("正在连接…")).toBeTruthy();
  emit({ type: "disconnected" });
  expect(screen.getByText("正在连接…")).toBeTruthy();
  expect(screen.queryByText("已断开")).toBeNull();
  emit(hint("3"));
  emit(hint("2"));
  first.resolve(page);
  await screen.findByText("新内容");
  expect(screen.getByText("前面还有 0 位")).toBeTruthy();
  expect(screen.getByText(/暂无客服在线/)).toBeTruthy();
  emit({ type: "connected" });
  expect(screen.getByText("实时在线")).toBeTruthy();
  expect(screen.queryByText("正在连接…")).toBeNull();
  emit(hint("3"));
  emit({ type: "disconnected" });
  await screen.findByText("已断开");
  expect(screen.getAllByText("新内容")).toHaveLength(1);
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_history"),
  ).toHaveLength(2);
  expect(calls).toHaveBeenCalledWith("customerservice_history", {
    input: {
      scope: { sessionId: "1", streamId },
      conversationId: "79",
      beforeSeq: null,
      afterSeq: "2",
    },
  });
  unmount();
  expect(calls).toHaveBeenCalledWith("app_stream_cancel", {
    input: { streamId },
  });
});

test("进线结果未知且首次核对为空，保留原键与草稿，核对成功后只显示一份", async () => {
  let key = "",
    checks = 0;
  const { calls } = start((name, input) => {
    if (name === "customerservice_current")
      return checks >= 2
        ? { ...waiting, aheadCount: 1, hasOnlineAgent: true }
        : null;
    if (name === "customerservice_send") {
      const request = input as ChatSendInput;
      key = request.requestId;
      throw { code: "backend.network.timeout", params: {}, traceId: "timeout" };
    }
    if (name === "customerservice_result") {
      checks++;
      return checks === 1
        ? null
        : {
            seq: "2",
            conversationId: "79",
            messageId: "2",
            requestId: key,
            createTime: "2026-12-18T10:01:00Z",
          };
    }
    if (name === "customerservice_history") return page;
    throw Error(name);
  });
  await screen.findByText("发送第一条消息，开始咨询。");
  send("第二条");
  const check = await screen.findByRole("button", { name: "核对结果" });
  await waitFor(() => expect(checks).toBe(1));
  expect(screen.getByRole("textbox")).toHaveProperty("disabled", true);
  expect(calls).toHaveBeenCalledWith("customerservice_send", {
    input: {
      scope: { sessionId: "1", streamId },
      text: "第二条",
      requestId: key,
      expectedVersion: 0,
      conversationId: null,
    },
  });
  fireEvent.click(check);
  await screen.findByText("前面还有 1 位");
  expect(calls).toHaveBeenCalledWith("customerservice_result", {
    input: { scope: { sessionId: "1", streamId }, requestId: key, enter: true },
  });
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_send"),
  ).toHaveLength(1);
  expect(screen.getAllByText("第二条")).toHaveLength(1);
  expect(screen.getByRole("textbox")).toHaveProperty("value", "");
});

test("重进使用已结束版本，冲突只刷新，保留原文等会员确认", async () => {
  let ended = true;
  const { calls } = start((name) => {
    if (name === "customerservice_current")
      return ended
        ? { ...waiting, state: "ended", version: 3 }
        : { ...waiting, version: 4 };
    if (name === "customerservice_history") return { ...page, version: 3 };
    if (name === "customerservice_send") {
      ended = false;
      throw {
        code: "backend.server.error",
        params: { serverCode: "1005003000" },
        traceId: "conflict",
      };
    }
    throw Error(name);
  });
  await screen.findByText("第一条");
  send("继续咨询", "重新咨询");
  await screen.findByText("前面还有 0 位");
  expect(calls).toHaveBeenCalledWith("customerservice_send", {
    input: expect.objectContaining({
      expectedVersion: 3,
      conversationId: null,
    }),
  });
  expect(screen.getByRole("textbox")).toHaveProperty("value", "继续咨询");
  expect(screen.getByRole("alert").textContent).toContain("接待状态已变化");
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_send"),
  ).toHaveLength(1);
});

test.each(["换服", "切号", "过期重登", "注销"] as const)(
  "%s 清屏并丢弃旧响应",
  async (reason) => {
    const old = delayedPage();
    let next = false;
    const { client, calls, emit } = start((name) => {
      if (name === "customerservice_current") return next ? null : waiting;
      if (name === "customerservice_history") return old.promise;
      throw Error(name);
    });
    await waitFor(() =>
      expect(calls).toHaveBeenCalledWith(
        "customerservice_history",
        expect.anything(),
      ),
    );
    fireEvent.change(screen.getByRole("textbox"), {
      target: { value: "旧草稿" },
    });
    next = true;
    if (reason === "注销" || reason === "过期重登") {
      act(() => {
        client.setQueryData(serverSessionKey, {
          ...connected,
          session: null,
          state: "disconnected",
        });
      });
      await waitFor(() => expect(screen.queryByText("联系客服")).toBeNull());
    }
    act(() => {
      client.setQueryData(serverSessionKey, {
        ...connected,
        session: {
          ...session,
          sessionId: "2",
          serverUrl:
            reason === "换服" ? "https://new.example.org" : session.serverUrl,
          user: { ...session.user, id: reason === "切号" ? "8" : "4" },
        },
      });
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(calls).toHaveBeenCalledWith("app_stream_cancel", {
      input: { streamId },
    });
    emit(hint("5"));
    fireEvent.click(await screen.findByRole("button", { name: "联系客服" }));
    await screen.findByText("发送第一条消息，开始咨询。");
    await act(async () => old.resolve(page));
    expect(screen.queryByText("第一条")).toBeNull();
    expect(screen.getByRole("textbox")).toHaveProperty("value", "");
    expect(calls).toHaveBeenCalledWith("customerservice_current", {
      input: { sessionId: "2", streamId: nextStreamId },
    });
  },
);

test("接手时丢掉旧版本整页，只发布新版本，同一序号的记录 ID 必须匹配回执", async () => {
  let reads = 0;
  let sent = false;
  const { calls } = start((name, input) => {
    if (name === "customerservice_current") {
      reads++;
      if (reads === 1) return waiting;
      return {
        state: "serving",
        version: 2,
        roundNo: 1,
        conversationId: "79",
        lastSeq: sent ? "3" : "2",
        agentName: "渡山客服二号",
      };
    }
    if (name === "customerservice_history") {
      if (reads === 1)
        return { ...page, items: [item("1", "旧版本")], version: 2 };
      return sent
        ? { version: 2, lastSeq: "3", items: [item("3", "回执不符")] }
        : { ...page, version: 2 };
    }
    if (name === "customerservice_send") {
      sent = true;
      return {
        messageId: "77",
        seq: "3",
        requestId: (input as ChatSendInput).requestId,
        conversationId: "79",
        createTime: "2026-12-18T10:01:00Z",
      };
    }
    throw Error(name);
  });
  await screen.findByText("客服 渡山客服二号 正在接待");
  expect(screen.queryByText("旧版本")).toBeNull();
  send("新消息");
  await screen.findByText(/同步未完成/);
  expect(screen.queryByText("回执不符")).toBeNull();
  expect(calls).toHaveBeenCalledWith("customerservice_send", {
    input: expect.objectContaining({
      expectedVersion: 2,
      conversationId: "79",
    }),
  });
});

test.each(["建连失败", "原写被拒"])(
  "%s 后只能手动重试，水位变化仍保留原键、原文、原版本",
  async (failure) => {
    const rejected = failure === "原写被拒";
    let restored = false;
    const writes: ChatSendInput[] = [];
    let version = 1;
    const { emit, calls } = start((name, input) => {
      if (name === "customerservice_current") {
        if (rejected && writes.length === 1 && !restored)
          throw {
            code: "backend.server.rate_limited",
            params: {},
            traceId: "limited",
          };
        return {
          ...waiting,
          version,
          lastSeq: writes.length === 2 ? "3" : "2",
        };
      }
      if (name === "customerservice_history")
        return writes.length === 2
          ? { version, lastSeq: "3", items: [item("3", "仅此一次")] }
          : page;
      if (name === "customerservice_send") {
        const request = input as ChatSendInput;
        writes.push(request);
        if (writes.length === 1)
          throw {
            code: rejected
              ? "customerservice.send.auth_rejected"
              : "customerservice.send.not_sent",
            params: {},
            traceId: "connect",
          };
        return {
          conversationId: "79",
          messageId: "3",
          seq: "3",
          requestId: request.requestId,
          createTime: "2026-12-18T10:01:00Z",
        };
      }
      throw Error(name);
    });
    await screen.findByText("第二条");
    send("仅此一次");
    if (rejected) {
      await screen.findByText(/登录验证未通过/);
      fireEvent.click(screen.getByRole("button", { name: "刷新" }));
      await screen.findByText(/同步未完成/);
      expect(screen.queryByRole("button", { name: "重试发送" })).toBeNull();
      expect(screen.queryByRole("button", { name: "核对结果" })).toBeNull();
      expect(screen.getByRole("textbox")).toHaveProperty("value", "仅此一次");
      restored = true;
    } else {
      await screen.findByRole("button", { name: "重试发送" });
    }
    expect(screen.getByRole("textbox")).toHaveProperty("disabled", true);
    version = 2;
    emit({ type: "connected" });
    await waitFor(() => expect(screen.queryByText("已断开")).toBeNull());
    if (rejected) await screen.findByText(/登录已恢复/);
    const retry = await screen.findByRole("button", { name: "重试发送" });
    expect(writes).toHaveLength(1);
    expect(calls.mock.calls.some(([n]) => n === "customerservice_result")).toBe(
      false,
    );
    fireEvent.click(retry);
    await screen.findByText("仅此一次");
    expect(writes).toHaveLength(2);
    expect(writes[1]).toEqual(writes[0]);
    expect(writes[1]).toMatchObject({
      text: "仅此一次",
      expectedVersion: 1,
      conversationId: "79",
    });
    expect(screen.getAllByText("仅此一次")).toHaveLength(1);
  },
);

test("续期暂时断连保留待核对原号和水位，确认过期后清屏并丢弃迟到的页", async () => {
  const slow = delayedPage();
  let key = "";
  const { emit, expire, calls } = start((name, input) => {
    if (name === "customerservice_current") return waiting;
    if (name === "customerservice_history")
      return (input as { afterSeq: string | null }).afterSeq === null
        ? page
        : slow.promise;
    if (name === "customerservice_send") {
      key = (input as ChatSendInput).requestId;
      throw {
        code: "backend.network.unreachable",
        params: {},
        traceId: "lost-reply",
      };
    }
    if (name === "customerservice_result") return null;
    throw Error(name);
  });
  await screen.findByText("第二条");
  emit({ type: "connected" });
  send("未收到回执");
  await screen.findByRole("button", { name: "核对结果" });
  emit({ type: "disconnected" });
  expect(screen.getByText("已断开")).toBeTruthy();
  expect(screen.getByRole("textbox")).toHaveProperty("value", "未收到回执");
  emit({ type: "connected" });
  expect(screen.getByText("实时在线")).toBeTruthy();
  expect(screen.queryByText("正在连接…")).toBeNull();
  emit(hint("3"));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("customerservice_history", {
      input: expect.objectContaining({ afterSeq: "2" }),
    }),
  );
  const results = calls.mock.calls.filter(
    ([n]) => n === "customerservice_result",
  );
  expect(results.length).toBeGreaterThan(1);
  for (const [, args] of results)
    expect(args).toMatchObject({ input: { requestId: key, enter: false } });
  expire();
  await act(async () =>
    slow.resolve({ ...page, items: [item("3", "旧窗口内容")], lastSeq: "3" }),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText("旧窗口内容")).toBeNull();
  expect(
    calls.mock.calls.filter(([n]) => n === "customerservice_send"),
  ).toHaveLength(1);
});

test.each(["发送中", "待核对"])(
  "%s 的原生退出可以返回或放弃，不能保存或重发",
  async (phase) => {
    const stalled = delayedPage();
    const { calls } = start((name) => {
      if (
        name === "customerservice_current" ||
        name === "customerservice_result"
      )
        return null;
      if (name === "customerservice_send") {
        if (phase === "发送中") return stalled.promise;
        throw { code: "backend.network.timeout", params: {}, traceId: "lost" };
      }
      throw Error(name);
    });
    await screen.findByText("发送第一条消息，开始咨询。");
    send("仅保存在当前窗口");
    await screen.findByRole("button", {
      name: phase === "发送中" ? "正在发送…" : "核对结果",
    });
    await waitFor(() =>
      expect(calls).toHaveBeenCalledWith("app_window_edit_state", {
        input: { dirty: true, pending: false },
      }),
    );
    for (const proceed of [false, true]) {
      const requestId = crypto.randomUUID();
      act(() => {
        emitWindowEvent("deskbase:edit-close", {
          type: "close_edit",
          requestId,
        });
      });
      const dialog = within(await screen.findByRole("alertdialog"));
      expect(dialog.getByText(/客服消息发送结果待核对/)).toBeTruthy();
      expect(dialog.queryByRole("button", { name: "保存并离开" })).toBeNull();
      expect(dialog.queryByText("仅保存在当前窗口")).toBeNull();
      fireEvent.click(
        dialog.getByRole("button", { name: proceed ? "放弃修改" : "继续编辑" }),
      );
      await waitFor(() =>
        expect(calls).toHaveBeenCalledWith("app_window_edit_decide", {
          input: { requestId, proceed },
        }),
      );
      if (!proceed)
        expect(screen.getByRole("textbox")).toHaveProperty(
          "value",
          "仅保存在当前窗口",
        );
    }
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      calls.mock.calls.filter(([n]) => n === "customerservice_send"),
    ).toHaveLength(1);
  },
);

test("自动接手与转接按顺序显示两位客服的公开称谓", async () => {
  const system = {
    kind: "system",
    createdAt: "2026-12-18T10:01:00Z",
    roundNo: 1,
  };
  start((name) => {
    if (name === "customerservice_current") return { ...waiting, lastSeq: "4" };
    if (name === "customerservice_history")
      return {
        ...page,
        lastSeq: "4",
        items: [
          ...page.items,
          {
            ...system,
            id: "3",
            seq: "3",
            eventType: "auto",
            fromName: null,
            toName: "渡山客服",
          },
          {
            ...system,
            id: "4",
            seq: "4",
            eventType: "transfer",
            fromName: "渡山客服",
            toName: "渡山客服一号",
          },
        ],
      };
    throw Error(name);
  });
  const lines = within(
    await screen.findByRole("list", { name: "咨询记录" }),
  ).getAllByRole("listitem");
  expect(lines[2].textContent).toMatch(
    /客服 渡山客服 于 .*开始接待（自动分配）/,
  );
  expect(lines[3].textContent).toMatch(
    /客服 渡山客服 于 .*转交给客服 渡山客服一号/,
  );
});
