import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { StrictMode } from "react";
import { expect, test, vi } from "vitest";
import { queryWrapper } from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import { serverSessionKey } from "@/core/server-session";
import { toast } from "@/kit";
import type { ServerSession } from "@/lib/generated/ServerSession";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { ConnectPage } from "./connect-page";
import { ServerGate } from "./server-gate";

const sampleSession: ServerSession = {
  sessionId: "1",
  serverUrl: "https://api.example.com",
  user: {
    id: "u-1",
    mobile: "13800138000",
    nickname: "爱丽丝",
    avatar: null,
    avatarDataUrl: null,
  },
  connectedAt: "2026-12-09T10:00:00Z",
  lastRefreshedAt: null,
  refreshCount: 0,
  deletionCancelled: false,
};

function disconnectedStatus(
  overrides: Partial<ServerSessionStatus> = {},
): ServerSessionStatus {
  return {
    state: "disconnected",
    session: null,
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
    ...overrides,
  };
}

function requiredLabel(key: string) {
  return `${i18n.t(key)}*`;
}

const remembered = {
  mobile: "13800138000",
};

function renderConnection(status: ServerSessionStatus) {
  const { client, wrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, status);
  const { unmount } = render(<ConnectPage status={status} />, { wrapper });
  const submit = screen.getByRole<HTMLButtonElement>("button", {
    name: i18n.t("server.connect.submit"),
  });
  return {
    client,
    unmount,
    mobile: screen.getByLabelText(requiredLabel("server.connect.mobile")),
    password: screen.getByLabelText(requiredLabel("server.connect.password")),
    submit,
  };
}

test("没有地址输入框，只回填手机号，失焦不请求，点击后直接登录并清空密码", async () => {
  const calls = mockIpc(() => sampleSession);
  const { mobile, password, submit, client } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  expect(screen.queryByLabelText(/服务器地址|Server address/)).toBeNull();
  expect(screen.getAllByRole("textbox")).toEqual([mobile]);
  expect(mobile).toHaveProperty("value", remembered.mobile);
  expect(password).toHaveProperty("value", "");
  expect(screen.queryByRole("slider")).toBeNull();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByRole("combobox")).toBeNull();

  fireEvent.blur(mobile);
  fireEvent.change(password, { target: { value: "secret-123" } });
  expect(calls).not.toHaveBeenCalled();
  fireEvent.click(submit);

  await waitFor(() => expect(password).toHaveProperty("value", ""));
  expect(calls.mock.calls).toEqual([
    ["server_login", { input: { ...remembered, password: "secret-123" } }],
  ]);
  expect(client.getQueryState(serverSessionKey)?.isInvalidated).toBe(true);
});

test.each(["密码", "短信"])("%s登录撤销注销申请后提示会员", async (mode) => {
  const success = vi.spyOn(toast, "success");
  mockIpc(() => ({ ...sampleSession, deletionCancelled: true }));
  const { password, submit } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  if (mode === "短信") {
    fireEvent.click(button("server.connect.smsLogin"));
    const code = screen.getByLabelText(requiredLabel("server.connect.code"));
    fireEvent.change(code, { target: { value: "0123" } });
  } else {
    fireEvent.change(password, { target: { value: "secret-123" } });
  }
  fireEvent.click(submit);
  await waitFor(() =>
    expect(success).toHaveBeenCalledWith(
      i18n.t("server.connect.deletionCancelled"),
    ),
  );
  success.mockRestore();
});

test("手机号回车交由表单提交，请求完成前不重复登录", async () => {
  let finish!: (session: ServerSession) => void;
  const pending = new Promise<ServerSession>((resolve) => {
    finish = resolve;
  });
  const calls = mockIpc(() => pending);
  const { mobile, password, submit } = renderConnection(disconnectedStatus());
  fireEvent.blur(mobile);
  fireEvent.change(mobile, { target: { value: "13800138000" } });
  fireEvent.change(password, { target: { value: " pass-456 " } });
  expect(fireEvent.keyDown(mobile, { key: "Enter" })).toBe(true);
  expect(calls).not.toHaveBeenCalled();

  const form = submit.form as HTMLFormElement;
  fireEvent.submit(form);
  expect(submit.disabled).toBe(true);
  expect(mobile).toHaveProperty("disabled", true);
  fireEvent.submit(form);
  fireEvent.click(submit);
  await act(async () => finish(sampleSession));
  expect(calls.mock.calls).toEqual([
    [
      "server_login",
      {
        input: {
          mobile: "13800138000",
          password: " pass-456 ",
        },
      },
    ],
  ]);
  expect(submit.disabled).toBe(false);
});

test("登录过程中卸载，完成后仍刷新全局会话且重挂后读到最新会话", async () => {
  let finishLogin!: (session: ServerSession) => void;
  const pendingLogin = new Promise<ServerSession>((resolve) => {
    finishLogin = resolve;
  });
  let hostStatus: ServerSessionStatus = disconnectedStatus({
    rememberedMobile: remembered.mobile,
  });
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_login":
        return pendingLogin;
      case "server_session_status":
        return hostStatus;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });
  const { client, wrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, hostStatus);
  const first = render(<ConnectPage status={hostStatus} />, { wrapper });
  const password = screen.getByLabelText(
    requiredLabel("server.connect.password"),
  );
  const submit = screen.getByRole<HTMLButtonElement>("button", {
    name: i18n.t("server.connect.submit"),
  });
  fireEvent.change(password, { target: { value: "secret-123" } });
  fireEvent.click(submit);
  expect(calls).toHaveBeenCalledTimes(1);

  first.unmount();
  hostStatus = {
    state: "connected",
    session: sampleSession,
    rememberedMobile: remembered.mobile,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
  await act(async () => finishLogin(sampleSession));
  expect(client.getQueryState(serverSessionKey)?.isInvalidated).toBe(true);

  render(
    <ServerGate header={null}>
      {(session) => <div data-testid="connected-user">{session.user.id}</div>}
    </ServerGate>,
    { wrapper },
  );
  expect((await screen.findByTestId("connected-user")).textContent).toBe("u-1");
});

test("卸载后旧登录迟到完成时只按世代重读宿主，不复活旧身份且不被过期状态覆盖", async () => {
  let finishLoginA!: (session: ServerSession) => void;
  const pendingLoginA = new Promise<ServerSession>((resolve) => {
    finishLoginA = resolve;
  });
  let finishStaleStatus!: (status: ServerSessionStatus) => void;
  const pendingStaleStatus = new Promise<ServerSessionStatus>((resolve) => {
    finishStaleStatus = resolve;
  });
  const latestSession: ServerSession = {
    ...sampleSession,
    sessionId: "2",
    user: { ...sampleSession.user, id: "u-2", nickname: "鲍勃" },
  };
  let statusCalls = 0;
  mockIpc((command) => {
    switch (command) {
      case "server_login":
        return pendingLoginA;
      case "server_session_status":
        statusCalls += 1;
        if (statusCalls === 1) return pendingStaleStatus;
        return {
          state: "connected",
          session: latestSession,
          rememberedMobile: remembered.mobile,
          expiredReason: null,
          webviewOrigin: "http://tauri.localhost",
        } satisfies ServerSessionStatus;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client, wrapper } = queryWrapper();
  const initialDisconnected = disconnectedStatus({
    rememberedMobile: remembered.mobile,
  });
  client.setQueryData(serverSessionKey, initialDisconnected);
  const view = render(<ConnectPage status={initialDisconnected} />, {
    wrapper,
  });
  fireEvent.change(
    screen.getByLabelText(requiredLabel("server.connect.password")),
    { target: { value: "secret-123" } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("server.connect.submit") }),
  );
  view.unmount();

  // 挂起一个旧世代的 server_session_status 读取，再让旧登录完成。
  render(
    <ServerGate header={null}>
      {(session) => (
        <div data-testid="connected-session">
          {session.sessionId}:{session.user.id}
        </div>
      )}
    </ServerGate>,
    { wrapper },
  );
  void client.refetchQueries({ queryKey: serverSessionKey });
  await waitFor(() => expect(statusCalls).toBe(1));

  await act(async () => finishLoginA(sampleSession));
  await act(async () => finishStaleStatus(initialDisconnected));

  await waitFor(() =>
    expect(screen.getByTestId("connected-session").textContent).toBe("2:u-2"),
  );
});

test.each([
  ["", "pass-456", "server.connect.credentialsRequired"],
  ["13800138000", "", "server.connect.credentialsRequired"],
  ["12345", "pass-456", "server.connect.mobileInvalid"],
])("本地拦截无效输入，不发起请求（用例 %#）", (phone, secret, error) => {
  const calls = mockIpc();
  const { mobile, password, submit } = renderConnection(disconnectedStatus());
  fireEvent.change(mobile, { target: { value: phone } });
  fireEvent.change(password, { target: { value: secret } });
  fireEvent.click(submit);
  expect(screen.getByRole("alert").textContent).toBe(i18n.t(error));
  expect(calls).not.toHaveBeenCalled();
});

const captchaRequired = {
  code: "backend.auth.captcha_required",
  params: { serverCode: "1003003002" },
  traceId: "captcha-trace",
};
const puzzle = {
  challengeId: "challenge",
  image: "background",
  piece: "piece",
  pieceWidth: 48,
};

function button(key: string) {
  return screen.getByRole<HTMLButtonElement>("button", { name: i18n.t(key) });
}

test("登录错误仅展示受控本地文案与 traceId，不渲染上游自由文本", async () => {
  const synthetic = "SYNTHETIC_SERVER_TEXT_8848";
  mockIpc((command) => {
    switch (command) {
      case "server_login":
        return Promise.reject({
          code: "backend.auth.invalid_credentials",
          params: {
            serverCode: "1003003000",
            serverMessage: synthetic,
            serverErrorFields: JSON.stringify([
              { field: "mobile", message: synthetic },
            ]),
          },
          traceId: "login-err-trace",
        });
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });
  const { password, submit } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  fireEvent.change(password, { target: { value: "wrong-pass" } });
  fireEvent.click(submit);

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(
    i18n.t("errors.backend.auth.invalid_credentials"),
  );
  expect(alert.textContent).toContain("login-err-trace");
  expect(alert.textContent).not.toContain(synthetic);
  expect(password).toHaveProperty("value", "wrong-pass");
});

test("服务端通用错误仅展示受控错误文案，不拼接上游字段文本", async () => {
  const synthetic = "SYNTHETIC_FIELD_DETAIL_422";
  mockIpc((command) => {
    switch (command) {
      case "server_login":
        return Promise.reject({
          code: "backend.server.error",
          params: {
            serverCode: "422",
            serverMessage: synthetic,
            serverErrorFields: JSON.stringify([
              { field: "mobile", message: synthetic },
            ]),
          },
          traceId: "validation-err-trace",
        });
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });
  const { password, submit } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  fireEvent.change(password, { target: { value: "pass1234" } });
  fireEvent.click(submit);

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(i18n.t("errors.backend.server.error"));
  expect(alert.textContent).toContain("validation-err-trace");
  expect(alert.textContent).not.toContain(synthetic);
});

test("会话过期（tokenExpired）和来源被拒（originDenied）仅展示受控提示", () => {
  mockIpc();
  const { wrapper } = queryWrapper();
  const expired = disconnectedStatus({
    expiredReason: {
      kind: "tokenExpired",
      origin: null,
    },
  });
  const first = render(<ConnectPage status={expired} />, { wrapper });
  const expiredAlert = screen.getByRole("alert");
  expect(expiredAlert.textContent).toContain(
    i18n.t("server.connect.sessionExpired"),
  );
  first.unmount();

  const originDenied = disconnectedStatus({
    webviewOrigin: "http://tauri.localhost",
    expiredReason: {
      kind: "originDenied",
      origin: "tauri://localhost",
    },
  });
  render(<ConnectPage status={originDenied} />, { wrapper });
  const deniedAlert = screen.getByRole("alert");
  expect(deniedAlert.textContent).toContain("tauri://localhost");
  expect(deniedAlert.textContent).toContain("system.allowed_origins");
});

test("拖错保留当前拼图，拖对后仅给密码登录附上一次性凭证", async () => {
  const calls = mockIpc();
  calls
    .mockRejectedValueOnce(captchaRequired)
    .mockResolvedValueOnce(puzzle)
    .mockRejectedValueOnce({
      code: "backend.auth.captcha_incorrect",
      params: {},
      traceId: "wrong",
    })
    .mockResolvedValueOnce("proof")
    .mockResolvedValueOnce(sampleSession);
  const { password, submit, client } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  fireEvent.change(password, { target: { value: "secret" } });
  fireEvent.click(submit);
  const slider = await screen.findByRole("slider");
  fireEvent.change(slider, { target: { value: "30" } });
  fireEvent.pointerUp(slider);
  await screen.findByText(i18n.t("errors.backend.auth.captcha_incorrect"));
  expect(slider).toHaveProperty("value", "0");
  fireEvent.change(slider, { target: { value: "143" } });
  fireEvent.pointerUp(slider);
  await waitFor(() =>
    expect(client.getQueryState(serverSessionKey)?.isInvalidated).toBe(true),
  );
  expect(calls.mock.calls.slice(1)).toEqual([
    ["server_captcha_get", { input: { purpose: "login" } }],
    ...[30, 143].map((x) => [
      "server_captcha_check",
      {
        input: {
          purpose: "login",
          challengeId: puzzle.challengeId,
          x,
        },
      },
    ]),
    [
      "server_login",
      { input: { ...remembered, password: "secret", verification: "proof" } },
    ],
  ]);
  expect(password).toHaveProperty("value", "");
});

test("取消正在验证的滑块后即使迟到的校验成功也不发送短信", async () => {
  let finish!: (value: string) => void;
  const pending = new Promise<string>((resolve) => {
    finish = resolve;
  });
  const calls = mockIpc();
  calls
    .mockRejectedValueOnce(captchaRequired)
    .mockResolvedValueOnce(puzzle)
    .mockReturnValueOnce(pending);
  renderConnection(disconnectedStatus({ rememberedMobile: remembered.mobile }));
  fireEvent.click(button("server.connect.smsLogin"));
  fireEvent.click(button("server.connect.send"));
  const slider = await screen.findByRole("slider");
  fireEvent.pointerUp(slider);
  fireEvent.click(button("kit.close"));
  await act(async () => finish("late"));
  expect(calls).toHaveBeenCalledTimes(3);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(button("server.connect.send").disabled).toBe(false);
});

test("登录短信先验证拼图，倒计时阻止重发，错码不刷新，成功刷新会话并清空短信码", async () => {
  const calls = mockIpc();
  calls
    .mockRejectedValueOnce(captchaRequired)
    .mockResolvedValueOnce(puzzle)
    .mockResolvedValueOnce("proof")
    .mockResolvedValueOnce(4)
    .mockRejectedValueOnce({
      code: "backend.auth.sms_code_invalid",
      params: {},
      traceId: "sms",
    })
    .mockResolvedValueOnce(sampleSession);
  const { submit, client } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  fireEvent.click(button("server.connect.smsLogin"));
  const send = button("server.connect.send");
  fireEvent.click(send);
  fireEvent.pointerUp(await screen.findByRole("slider"));
  await waitFor(() => expect(send.textContent).toMatch(/\d/));
  expect(send.disabled).toBe(true);
  fireEvent.click(send);
  expect(calls).toHaveBeenCalledTimes(4);
  expect(calls).toHaveBeenLastCalledWith("server_sms_send", {
    input: { ...remembered, purpose: "login", verification: "proof" },
  });
  const code = screen.getByLabelText(requiredLabel("server.connect.code"));
  fireEvent.change(code, { target: { value: "9999" } });
  fireEvent.click(submit);
  await screen.findByText(i18n.t("errors.backend.auth.sms_code_invalid"));
  expect(client.getQueryState(serverSessionKey)?.isInvalidated).toBe(false);
  fireEvent.change(code, { target: { value: "0123" } });
  fireEvent.click(submit);
  await waitFor(() => expect(code).toHaveProperty("value", ""));
  expect(calls).toHaveBeenLastCalledWith("server_sms_login", {
    input: { ...remembered, code: "0123" },
  });
  expect(client.getQueryState(serverSessionKey)?.isInvalidated).toBe(true);
});

test("重置使用独立用途，成功后回到密码登录且不建立会话", async () => {
  const calls = mockIpc();
  calls
    .mockRejectedValueOnce(captchaRequired)
    .mockResolvedValueOnce(puzzle)
    .mockResolvedValueOnce("proof")
    .mockResolvedValueOnce(4)
    .mockResolvedValueOnce(null);
  const { client } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  fireEvent.click(button("server.connect.forgot"));
  fireEvent.click(button("server.connect.send"));
  const slider = await screen.findByRole("slider");
  fireEvent.keyDown(slider, { key: "Enter" });
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(4));
  expect(calls).toHaveBeenNthCalledWith(2, "server_captcha_get", {
    input: { purpose: "password_reset" },
  });
  expect(calls).toHaveBeenLastCalledWith("server_sms_send", {
    input: { ...remembered, purpose: "password_reset", verification: "proof" },
  });
  fireEvent.change(
    screen.getByLabelText(requiredLabel("server.connect.code")),
    { target: { value: "0123" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("server.connect.newPassword")),
    { target: { value: "new-secret" } },
  );
  fireEvent.click(button("server.connect.reset"));
  await screen.findByText(i18n.t("server.connect.resetDone"));
  expect(calls).toHaveBeenLastCalledWith("server_password_reset", {
    input: { ...remembered, code: "0123", password: "new-secret" },
  });
  expect(
    screen.getByLabelText(requiredLabel("server.connect.password")),
  ).toHaveProperty("value", "");
  expect(client.getQueryState(serverSessionKey)?.isInvalidated).toBe(false);
});

test("换号或切换登录方式清空验证码和新密码", () => {
  const calls = mockIpc();
  const { mobile } = renderConnection(
    disconnectedStatus({ rememberedMobile: remembered.mobile }),
  );
  fireEvent.click(button("server.connect.forgot"));
  const code = screen.getByLabelText(requiredLabel("server.connect.code"));
  const password = screen.getByLabelText(
    requiredLabel("server.connect.newPassword"),
  );
  fireEvent.change(code, { target: { value: "0123" } });
  fireEvent.change(mobile, { target: { value: "13900000000" } });
  expect(code).toHaveProperty("value", "");
  fireEvent.change(password, { target: { value: "other" } });
  fireEvent.click(button("server.connect.passwordLogin"));
  expect(
    screen.getByLabelText(requiredLabel("server.connect.password")),
  ).toHaveProperty("value", "");
  expect(calls).not.toHaveBeenCalled();
});

test("StrictMode 重挂只取一次拼图，过期后换图使用新挑战", async () => {
  const calls = mockIpc();
  calls
    .mockRejectedValueOnce(captchaRequired)
    .mockResolvedValueOnce(puzzle)
    .mockRejectedValueOnce({
      code: "backend.auth.captcha_expired",
      params: {},
      traceId: "expired",
    })
    .mockResolvedValueOnce({ ...puzzle, challengeId: "fresh" })
    .mockResolvedValueOnce("proof")
    .mockResolvedValueOnce(sampleSession);
  const { wrapper } = queryWrapper();
  render(
    <StrictMode>
      <ConnectPage
        status={disconnectedStatus({ rememberedMobile: remembered.mobile })}
      />
    </StrictMode>,
    { wrapper },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("server.connect.password")),
    { target: { value: "secret" } },
  );
  fireEvent.click(button("server.connect.submit"));
  const slider = await screen.findByRole("slider");
  expect(calls).toHaveBeenCalledTimes(2);
  fireEvent.pointerUp(slider);
  await screen.findByText(i18n.t("errors.backend.auth.captcha_expired"));
  expect(slider).toHaveProperty("disabled", true);
  fireEvent.click(button("server.captcha.refresh"));
  fireEvent.pointerUp(await screen.findByRole("slider"));
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(6));
  expect(calls).toHaveBeenNthCalledWith(5, "server_captcha_check", {
    input: {
      purpose: "login",
      challengeId: "fresh",
      x: 0,
    },
  });
});
