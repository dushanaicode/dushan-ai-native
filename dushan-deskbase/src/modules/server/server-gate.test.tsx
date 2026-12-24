import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { queryWrapper } from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import {
  isCurrentServerSession,
  serverSessionKey,
  useServerLogout,
} from "@/core/server-session";
import { toast } from "@/kit";
import type { ServerSession } from "@/lib/generated/ServerSession";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { ServerGate } from "./server-gate";

const activeSession: ServerSession = {
  sessionId: "1",
  serverUrl: "https://api.example.com",
  user: {
    id: "u-1",
    mobile: "13800138000",
    nickname: "爱丽丝",
    avatar: null,
    avatarDataUrl: null,
  },
  connectedAt: "2026-12-09T08:00:00Z",
  lastRefreshedAt: null,
  deletionCancelled: false,
  refreshCount: 0,
};

test("加载与错误态阻断主壳，出错时可重试或退出登录", async () => {
  let rejectStatus!: (error: unknown) => void;
  const pending = new Promise((_, reject) => {
    rejectStatus = reject;
  });
  let phase: "pending" | "disconnected" = "pending";
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        if (phase === "pending") return pending;
        return {
          state: "disconnected",
          session: null,
          rememberedMobile: null,
          expiredReason: null,
          webviewOrigin: "http://tauri.localhost",
        } satisfies ServerSessionStatus;
      case "server_logout":
        phase = "disconnected";
        return "remoteUnconfirmed";
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });
  const { wrapper } = queryWrapper();
  render(
    <ServerGate header={<header>独立顶栏</header>}>
      {() => <nav aria-label="主壳导航" />}
    </ServerGate>,
    { wrapper },
  );

  expect(screen.getByRole("status").textContent).toBe(
    i18n.t("server.gate.loading"),
  );
  expect(screen.queryByRole("banner")).toBeNull();
  expect(screen.queryByRole("navigation")).toBeNull();

  await act(async () => {
    rejectStatus({
      code: "backend.network.unreachable",
      params: {},
      traceId: "gate-err-trace",
    });
  });

  expect((await screen.findByRole("alert")).textContent).toContain(
    "gate-err-trace",
  );
  expect(screen.getByRole("banner").textContent).toBe("独立顶栏");
  expect(
    screen.getByRole("button", { name: i18n.t("server.gate.retry") }),
  ).toBeTruthy();

  const warningToast = vi.spyOn(toast, "warning");
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("server.gate.signOut") }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("server_logout", { input: {} }),
  );
  await screen.findByRole("heading", {
    name: i18n.t("server.connect.title"),
    level: 1,
  });
  expect(warningToast).toHaveBeenCalledWith(
    i18n.t("server.logout.unconfirmed"),
  );
  warningToast.mockRestore();
});

test.each([
  ["会话", null],
  ["会话 ID", { ...activeSession, sessionId: " " }],
  ["地址", { ...activeSession, serverUrl: "" }],
  ["会员 ID", { ...activeSession, user: { ...activeSession.user, id: " " } }],
] as const)(
  "已连接却缺少%s 时提示协议错误，阻断业务页面",
  async (_, session) => {
    mockIpc(
      () =>
        ({
          state: "connected",
          session,
          rememberedMobile: null,
          expiredReason: null,
          webviewOrigin: "http://tauri.localhost",
        }) satisfies ServerSessionStatus,
    );
    const { wrapper } = queryWrapper();
    render(
      <ServerGate header={null}>
        {() => <nav aria-label="主壳导航" />}
      </ServerGate>,
      { wrapper },
    );
    expect((await screen.findByRole("alert")).textContent).toBe(
      i18n.t("errors.backend.protocol.invalid"),
    );
    expect(screen.queryByRole("navigation")).toBeNull();
    expect(
      screen.getByRole("button", { name: i18n.t("server.gate.retry") }),
    ).toBeTruthy();
  },
);

test.each([
  [
    "同服换会员",
    { sessionId: "2", user: { ...activeSession.user, id: "u-2" } },
  ],
  [
    "同一会员 ID 换服",
    { sessionId: "2", serverUrl: "https://other.example.com" },
  ],
  ["同服同会员重登", { sessionId: "2" }],
] as const)("%s 时重建页面，不沿用业务草稿", async (_, change) => {
  const connected: ServerSessionStatus = {
    state: "connected",
    session: activeSession,
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
  mockIpc(() => connected);
  const draftKey = ["business", "draft"];
  const { client, wrapper } = queryWrapper();
  render(
    <ServerGate header={null}>
      {() => (
        <input
          aria-label="业务草稿"
          defaultValue={client.getQueryData<string>(draftKey)}
        />
      )}
    </ServerGate>,
    { wrapper },
  );
  const draft = await screen.findByLabelText("业务草稿");
  fireEvent.change(draft, { target: { value: "未保存修改" } });

  client.setQueryData(draftKey, "上次连接的草稿");
  await act(async () => {
    client.setQueryData(serverSessionKey, {
      ...connected,
      session: { ...activeSession, ...change },
    });
  });
  await waitFor(() =>
    expect(screen.getByLabelText("业务草稿")).not.toBe(draft),
  );
  expect(screen.getByLabelText("业务草稿")).toHaveProperty("value", "");
});

test("维护忙保留已连接子树，断连时仅保留基础缓存并移除业务缓存", async () => {
  let state: "connected" | "busy" | "disconnected" = "connected";
  mockIpc((command) => {
    if (command === "server_session_status") {
      if (state === "busy") {
        return Promise.reject({
          code: "app.operation.busy",
          params: {},
          traceId: "busy-trace",
        });
      }
      return (
        state === "connected"
          ? {
              state: "connected",
              session: activeSession,
              rememberedMobile: null,
              expiredReason: null,
              webviewOrigin: "http://tauri.localhost",
            }
          : {
              state: "disconnected",
              session: null,
              rememberedMobile: null,
              expiredReason: {
                kind: "tokenExpired",
                origin: null,
              },
              webviewOrigin: "http://tauri.localhost",
            }
      ) satisfies ServerSessionStatus;
    }
    throw new Error(`Unexpected command: ${command}`);
  });
  const { client, wrapper } = queryWrapper();
  render(
    <ServerGate header={<header>独立顶栏</header>}>
      {(session) => (
        <div>
          <p>{session.user.mobile}</p>
          <input aria-label="业务草稿" defaultValue="初始草稿" />
        </div>
      )}
    </ServerGate>,
    { wrapper },
  );

  const draft = await screen.findByLabelText("业务草稿");
  fireEvent.change(draft, { target: { value: "未保存修改" } });

  state = "busy";
  await act(() => client.refetchQueries({ queryKey: serverSessionKey }));
  expect(screen.getByLabelText("业务草稿")).toBe(draft);
  expect(draft).toHaveProperty("value", "未保存修改");

  client.setQueryData(["account", "auth"], { preserved: "auth" });
  client.setQueryData(["app", "settings"], { preserved: "settings" });
  client.setQueryData(["app", "modules"], { preserved: "modules" });
  client.setQueryData(["business", "records"], { stale: true });

  state = "disconnected";
  await act(() => client.refetchQueries({ queryKey: serverSessionKey }));
  await screen.findByRole("heading", {
    name: i18n.t("server.connect.title"),
    level: 1,
  });

  expect(client.getQueryData(["account", "auth"])).toEqual({
    preserved: "auth",
  });
  expect(client.getQueryData(["app", "settings"])).toEqual({
    preserved: "settings",
  });
  expect(client.getQueryData(["app", "modules"])).toEqual({
    preserved: "modules",
  });
  expect(client.getQueryData(serverSessionKey)).toBeDefined();
  expect(client.getQueryData(["business", "records"])).toBeUndefined();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((finish) => {
    resolve = finish;
  });
  return { promise, resolve };
}

test("退出登记时取消会员读取并禁止旧写回调更新界面", async () => {
  const { client, wrapper } = queryWrapper();
  const status = {
    state: "connected",
    session: activeSession,
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  } satisfies ServerSessionStatus;
  client.setQueryData(serverSessionKey, status);
  const logout = deferred<string>();
  const calls = mockIpc((command) => {
    if (command === "server_logout") return logout.promise;
    throw new Error(command);
  });
  const { result } = renderHook(() => useServerLogout(), { wrapper });
  const read = deferred<number>();
  const keys = [
    ["inbox", "scope", "unread"],
    ["announcement", "page"],
    ["profile", "info", "1"],
  ];
  const pending = keys.map((queryKey) =>
    client.prefetchQuery({ queryKey, queryFn: () => read.promise }),
  );
  const unrelated = client.prefetchQuery({
    queryKey: ["app", "settings"],
    queryFn: () => read.promise,
  });
  act(() => result.current.mutate({ sessionId: "1" }));
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(1));
  read.resolve(42);
  await Promise.all([...pending, unrelated]);
  for (const key of keys) expect(client.getQueryData(key)).toBeUndefined();
  expect(client.getQueryData(["app", "settings"])).toBe(42);
  expect(isCurrentServerSession(client, "1")).toBe(false);
  client.setQueryData(serverSessionKey, {
    ...status,
    session: { ...activeSession, sessionId: "2" },
  });
  expect(isCurrentServerSession(client, "2")).toBe(true);
  const invalidate = vi.spyOn(client, "invalidateQueries");
  logout.resolve("remoteConfirmed");
  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(invalidate).not.toHaveBeenCalled();
});

test("错误页重试连接时禁止同时退出登录", async () => {
  const { client, wrapper } = queryWrapper();
  const status = {
    state: "connected",
    session: activeSession,
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  } satisfies ServerSessionStatus;
  client.setQueryData(serverSessionKey, status);
  const retry = deferred<ServerSessionStatus>();
  let attempts = 0;
  const calls = mockIpc((command) => {
    if (command !== "server_session_status") throw new Error(command);
    attempts += 1;
    if (attempts === 1) {
      throw {
        code: "backend.network.unreachable",
        params: {},
        traceId: "retry",
      };
    }
    return retry.promise;
  });
  render(<ServerGate header={null}>{() => <nav />}</ServerGate>, { wrapper });
  await act(() => client.refetchQueries({ queryKey: serverSessionKey }));
  fireEvent.click(
    await screen.findByRole("button", { name: i18n.t("server.gate.retry") }),
  );
  const disconnect = screen.getByRole("button", {
    name: i18n.t("server.gate.signOut"),
  });
  await waitFor(() => expect(disconnect).toHaveProperty("disabled", true));
  fireEvent.click(disconnect);
  expect(calls).toHaveBeenCalledTimes(2);
  await act(async () => retry.resolve(status));
  expect(await screen.findByRole("navigation")).toBeTruthy();
});
