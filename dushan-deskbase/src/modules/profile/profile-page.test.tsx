import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { queryWrapper } from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import { serverSessionKey } from "@/core/server-session";
import { toast } from "@/kit";
import type { OnlineDevice } from "@/lib/generated/OnlineDevice";
import type { PasswordPolicy } from "@/lib/generated/PasswordPolicy";
import type { ProfileWriteResult } from "@/lib/generated/ProfileWriteResult";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import type { UserProfile } from "@/lib/generated/UserProfile";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { profileInfoKey } from "./profile-info-tab";
import { ProfilePage } from "./profile-page";

const SAMPLE_AVATAR_DATA_URL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
const UPLOADED_AVATAR_DATA_URL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==";

afterEach(() => {
  vi.restoreAllMocks();
});

function makeProfile(overrides: Partial<UserProfile> = {}): UserProfile {
  return {
    id: "1001",
    nickname: "爱丽丝",
    avatar: "https://cdn.example.com/avatar.png",
    avatarDataUrl: SAMPLE_AVATAR_DATA_URL,
    mobile: "13800138000",
    email: "alice@example.com",
    sex: 2,
    point: 320,
    experience: 1580,
    level: {
      id: "2",
      name: "黄金会员",
      level: 3,
      icon: null,
    },
    ...overrides,
  };
}

function requiredLabel(key: string) {
  return `${i18n.t(key)}*`;
}

function connectedSessionStatus(
  sessionId = "1",
  userId = "1001",
): ServerSessionStatus {
  return {
    state: "connected",
    session: {
      sessionId,
      serverUrl: "https://api.example.com",
      user: {
        id: userId,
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

function renderProfilePage(initialPath = "/profile", sessionId = "1") {
  const { client, wrapper: QueryWrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, connectedSessionStatus(sessionId));
  const result = render(
    <MemoryRouter initialEntries={[initialPath]}>
      <ProfilePage />
    </MemoryRouter>,
    { wrapper: QueryWrapper },
  );
  return { ...result, client };
}

function clickTab(name: string) {
  const tab = screen.getByRole("tab", { name });
  fireEvent.mouseDown(tab, { button: 0 });
  fireEvent.click(tab);
}

test("会员资料展示 data URL 头像与只读信息，无 data URL 时不把 http 链接放进 img", async () => {
  mockIpc((command) => {
    if (command === "profile_get") return makeProfile();
    throw new Error(`Unexpected command: ${command}`);
  });

  const first = renderProfilePage();
  const avatarImg = await screen.findByRole("img", { name: "爱丽丝" });
  expect(avatarImg.getAttribute("src")).toBe(SAMPLE_AVATAR_DATA_URL);
  expect(screen.getAllByText("13800138000").length).toBeGreaterThan(0);
  expect(screen.getByText("1001")).toBeTruthy();
  expect(screen.getByText("alice@example.com")).toBeTruthy();
  expect(
    screen.getByText(
      i18n.t("profile.info.levelValue", { name: "黄金会员", level: 3 }),
    ),
  ).toBeTruthy();
  expect(screen.getByText("320")).toBeTruthy();
  expect(screen.getByText("1580")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: i18n.t("profile.info.uploadAvatar") }),
  ).toBeTruthy();
  expect(
    screen.getByRole("button", { name: i18n.t("profile.info.clearAvatar") }),
  ).toBeTruthy();
  expect(screen.getByText(i18n.t("profile.info.avatarHint"))).toBeTruthy();
  first.unmount();

  mockIpc((command) => {
    if (command === "profile_get") {
      return makeProfile({
        avatar: null,
        avatarDataUrl: null,
      });
    }
    throw new Error(`Unexpected command: ${command}`);
  });

  renderProfilePage();
  await screen.findByText("1001");
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByText("爱")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: i18n.t("profile.info.clearAvatar") }),
  ).toHaveProperty("disabled", true);
});

test("上传头像走一次性文件令牌并刷新会话快照，取消选择与失败时正确处理", async () => {
  let pickedToken: string | null = null;
  let failUpload = false;
  const calls = mockIpc((command, payload) => {
    switch (command) {
      case "profile_get":
        return makeProfile();
      case "app_file_pick":
        if (!pickedToken) return null;
        return { token: pickedToken, fileName: "new.png", format: null };
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_avatar_upload": {
        if (failUpload) {
          return Promise.reject({
            code: "backend.file.type_not_allowed",
            params: {},
            traceId: "avatar-type-err",
          });
        }
        const input = (
          payload as { input: { sessionId: string; fileToken: string } }
        ).input;
        expect(input).toEqual({ sessionId: "1", fileToken: "tok-avatar-1" });
        return {
          status: "synced",
          profile: makeProfile({
            avatar: "/admin-api/infra/file/10/get/usage/avatar/new.png",
            avatarDataUrl: UPLOADED_AVATAR_DATA_URL,
          }),
        } satisfies ProfileWriteResult;
      }
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage();
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  const uploadButton = await screen.findByRole("button", {
    name: i18n.t("profile.info.uploadAvatar"),
  });

  // 取消选择时不触发上传
  fireEvent.click(uploadButton);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("app_file_pick", {
      input: {
        purpose: "store",
        extensions: ["png", "jpg", "jpeg", "gif", "webp"],
      },
    }),
  );
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_avatar_upload"),
  ).toHaveLength(0);

  // 选中图片后上传并立即刷新头像展示与会话缓存
  pickedToken = "tok-avatar-1";
  fireEvent.click(uploadButton);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_avatar_upload", {
      input: { sessionId: "1", fileToken: "tok-avatar-1" },
    }),
  );
  await waitFor(() => {
    const img = screen.getByRole("img", { name: "爱丽丝" });
    expect(img.getAttribute("src")).toBe(UPLOADED_AVATAR_DATA_URL);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey });
  });

  // 上传被拒时展示错误提示
  failUpload = true;
  fireEvent.click(uploadButton);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("avatar-type-err");
});

test("清空头像提交空字符串并同时失效资料与会话查询", async () => {
  let profile = makeProfile();
  const calls = mockIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "profile_update": {
        const input = (
          payload as { input: { sessionId: string; avatar?: string } }
        ).input;
        if (input.avatar === "") {
          profile = { ...profile, avatar: null, avatarDataUrl: null };
        }
        return {
          status: "synced",
          profile: { ...profile },
        } satisfies ProfileWriteResult;
      }
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage();
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  const clearButton = await screen.findByRole("button", {
    name: i18n.t("profile.info.clearAvatar"),
  });
  fireEvent.click(clearButton);

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_update", {
      input: { sessionId: "1", avatar: "" },
    }),
  );
  await waitFor(() => {
    expect(client.getQueryData(profileInfoKey("1"))).toEqual(profile);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey });
    expect(screen.queryByRole("img")).toBeNull();
  });
});

test("编辑会员资料仅提交会话标识、昵称与性别，并展示受控错误文案", async () => {
  let profile = makeProfile();
  let failUpdate = false;
  const synthetic = "SYNTHETIC_PROFILE_SERVER_TEXT";
  const calls = mockIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "profile_update": {
        if (failUpdate) {
          return Promise.reject({
            code: "backend.server.error",
            params: { serverCode: "500", serverMessage: synthetic },
            traceId: "profile-save-err",
          });
        }
        const input = (
          payload as {
            input: {
              sessionId: string;
              nickname?: string;
              sex?: number;
            };
          }
        ).input;
        profile = {
          ...profile,
          nickname: input.nickname ?? profile.nickname,
          sex: input.sex ?? profile.sex,
        };
        return {
          status: "synced",
          profile: { ...profile },
        } satisfies ProfileWriteResult;
      }
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  renderProfilePage();
  const nicknameInput = await screen.findByLabelText(
    requiredLabel("profile.info.nickname"),
  );
  const saveButton = screen.getByRole("button", {
    name: i18n.t("profile.info.save"),
  });

  // 昵称为空时不发起请求
  fireEvent.change(nicknameInput, { target: { value: "   " } });
  fireEvent.click(saveButton);
  expect(
    await screen.findByText(i18n.t("profile.info.nicknameRequired")),
  ).toBeTruthy();
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_update"),
  ).toHaveLength(0);

  // 修改昵称并切换性别后保存（不覆盖头像字段）
  fireEvent.change(nicknameInput, { target: { value: "新爱丽丝" } });
  fireEvent.click(
    screen.getByRole("combobox", { name: i18n.t("profile.info.sex") }),
  );
  fireEvent.click(
    screen.getByRole("option", { name: i18n.t("profile.info.sexMale") }),
  );
  fireEvent.click(saveButton);

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_update", {
      input: {
        sessionId: "1",
        nickname: "新爱丽丝",
        sex: 1,
      },
    }),
  );
  await screen.findByText("新爱丽丝");
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_get"),
  ).toHaveLength(1);

  // 保存报错时仅展示受控错误文案，不渲染上游自由文本
  failUpdate = true;
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.info.nickname")),
    { target: { value: "触发报错昵称" } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.save") }),
  );
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(i18n.t("errors.backend.server.error"));
  expect(alert.textContent).toContain("profile-save-err");
  expect(alert.textContent).not.toContain(synthetic);
});

test("保存会员资料成功后更新会话作用域资料缓存并刷新 serverSessionKey", async () => {
  let profile = makeProfile();
  mockIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "profile_update": {
        const input = (payload as { input: { nickname?: string } }).input;
        profile = {
          ...profile,
          nickname: input.nickname ?? profile.nickname,
        };
        return {
          status: "synced",
          profile: { ...profile },
        } satisfies ProfileWriteResult;
      }
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage();
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  const nicknameInput = await screen.findByLabelText(
    requiredLabel("profile.info.nickname"),
  );
  fireEvent.change(nicknameInput, { target: { value: "同步顶栏昵称" } });
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.save") }),
  );

  await screen.findByText("同步顶栏昵称");
  await waitFor(() => {
    expect(client.getQueryData(profileInfoKey("1"))).toEqual(profile);
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey });
  });
});

test("修改密码支持发送短信验证码、遵循密码策略，成功后退出登录并刷新会话", async () => {
  const successToast = vi.spyOn(toast, "success");
  const policy: PasswordPolicy = { minLength: 8, maxBytes: 16 };
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_password_policy":
        return policy;
      case "profile_password_sms_send":
        return 6;
      case "profile_password_update":
        return null;
      case "server_logout":
        return "remoteConfirmed";
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password");
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  await screen.findByText(
    i18n.t("profile.password.policyHint", { minLength: 8, maxBytes: 16 }),
  );

  // 发送短信验证码后进入冷却
  const sendButton = screen.getByRole("button", {
    name: i18n.t("profile.password.smsSend"),
  });
  fireEvent.click(sendButton);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_password_sms_send", {
      input: { sessionId: "1" },
    }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: i18n.t("profile.password.smsCooldown", { seconds: 60 }),
      }),
    ).toHaveProperty("disabled", true),
  );

  const codeInput = screen.getByLabelText(
    requiredLabel("profile.password.smsCode"),
  );
  const newInput = screen.getByLabelText(
    requiredLabel("profile.password.newPassword"),
  );
  const confirmInput = screen.getByLabelText(
    requiredLabel("profile.password.confirmPassword"),
  );
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });

  // 验证码格式不正确
  fireEvent.change(codeInput, { target: { value: "12" } });
  fireEvent.change(newInput, { target: { value: "StrongPass9!" } });
  fireEvent.change(confirmInput, { target: { value: "StrongPass9!" } });
  fireEvent.click(submitButton);
  expect(screen.getByRole("alert").textContent).toBe(
    i18n.t("profile.password.codeInvalid"),
  );

  // 两次密码不一致
  fireEvent.change(codeInput, { target: { value: "123456" } });
  fireEvent.change(confirmInput, { target: { value: "OtherPass1!" } });
  fireEvent.click(submitButton);
  expect(screen.getByRole("alert").textContent).toBe(
    i18n.t("profile.password.mismatch"),
  );

  // 短于 minLength
  fireEvent.change(newInput, { target: { value: "short1!" } });
  fireEvent.change(confirmInput, { target: { value: "short1!" } });
  fireEvent.click(submitButton);
  expect(screen.getByRole("alert").textContent).toBe(
    i18n.t("profile.password.tooShort", { minLength: 8 }),
  );

  // 超过 maxBytes（8 个中文 = 24 字节 > 16）
  fireEvent.change(newInput, { target: { value: "密码测试超长了八" } });
  fireEvent.change(confirmInput, { target: { value: "密码测试超长了八" } });
  fireEvent.click(submitButton);
  expect(screen.getByRole("alert").textContent).toBe(
    i18n.t("profile.password.tooLong", { maxBytes: 16 }),
  );
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_password_update"),
  ).toHaveLength(0);

  // 合规提交后调用 profile_password_update、server_logout 并失效 serverSessionKey
  fireEvent.change(newInput, { target: { value: "StrongPass9!" } });
  fireEvent.change(confirmInput, { target: { value: "StrongPass9!" } });
  fireEvent.click(submitButton);

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_password_update", {
      input: { sessionId: "1", code: "123456", password: "StrongPass9!" },
    }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("server_logout", {
      input: { sessionId: "1" },
    }),
  );
  await waitFor(() =>
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey }),
  );
  expect(successToast).toHaveBeenCalledWith(
    i18n.t("profile.password.savedRelogin"),
  );
});

test("服务端无密码策略接口时不阻断改密，服务端拒收验证码时仅展示受控错误文案", async () => {
  const synthetic = "SYNTHETIC_SMS_ERROR_TEXT";
  const calls = mockIpc((command) => {
    switch (command) {
      case "profile_password_policy":
        return null;
      case "profile_password_update":
        return Promise.reject({
          code: "backend.auth.sms_code_invalid",
          params: { serverCode: "1002014006", serverMessage: synthetic },
          traceId: "pw-err-trace",
        });
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  renderProfilePage("/profile?tab=password");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));

  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "654321" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.newPassword")),
    { target: { value: "NewPass9!" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.confirmPassword")),
    { target: { value: "NewPass9!" } },
  );
  fireEvent.click(submitButton);

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(
    i18n.t("errors.backend.auth.sms_code_invalid"),
  );
  expect(alert.textContent).toContain("pw-err-trace");
  expect(alert.textContent).not.toContain(synthetic);
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "server_logout"),
  ).toHaveLength(0);
});

test("发送改密短信或提交改密遇到会话过期时失效 serverSessionKey", async () => {
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_password_policy":
        return null;
      case "profile_password_sms_send":
        return Promise.reject({
          code: "backend.auth.session_expired",
          params: {},
          traceId: "pw-sms-expired",
        });
      case "profile_password_update":
        return Promise.reject({
          code: "backend.auth.session_expired",
          params: {},
          traceId: "pw-update-expired",
        });
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.password.smsSend") }),
  );
  await screen.findByText(/pw-sms-expired/);
  expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey });

  invalidateSpy.mockClear();

  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "654321" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.newPassword")),
    { target: { value: "NewPass9!" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.confirmPassword")),
    { target: { value: "NewPass9!" } },
  );
  fireEvent.click(submitButton);

  await screen.findByText(/pw-update-expired/);
  expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey });
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "server_logout"),
  ).toHaveLength(0);
});

test("切换语言后按业务码翻译已加载的积分流水，保留自定义和历史标题", async () => {
  const calls = mockIpc((command) => {
    switch (command) {
      case "profile_get":
        return makeProfile();
      case "profile_levels":
        return [];
      case "profile_sign_in_summary":
        return { continuousDay: 1, todaySignIn: true };
      case "profile_point_page": {
        const items = [
          { bizType: 1, isDefaultTitle: true, title: "签到" },
          { bizType: 2, isDefaultTitle: true, title: "管理员修改" },
          { bizType: 1, isDefaultTitle: false, title: "活动签到加分" },
          { bizType: 2, isDefaultTitle: false, title: "签到" },
          { bizType: 99, isDefaultTitle: false, title: "历史奖励" },
        ].map((item, index) => ({
          ...item,
          id: String(index + 1),
          point: 6,
          createTime: "2026-12-09T08:00:00Z",
        }));
        return { items, total: items.length };
      }
      default:
        throw new Error(command);
    }
  });
  renderProfilePage("/profile?tab=points");
  expect(await screen.findAllByText("签到")).toHaveLength(2);
  try {
    await act(async () => {
      await i18n.changeLanguage("en-US");
    });
    expect(await screen.findByText("Check-in")).toBeTruthy();
    expect(screen.getByText("Admin adjustment")).toBeTruthy();
    expect(screen.getByText("活动签到加分")).toBeTruthy();
    expect(screen.getByText("签到")).toBeTruthy();
    expect(screen.getByText("历史奖励")).toBeTruthy();
    expect(
      calls.mock.calls.filter(([cmd]) => cmd === "profile_point_page"),
    ).toHaveLength(1);
  } finally {
    await act(async () => {
      await i18n.changeLanguage("zh-CN");
    });
  }
  expect(await screen.findAllByText("签到")).toHaveLength(2);
});

test("积分按后端标题和正负数分页，签到后回到首页并刷新等级进度、余额和连续天数", async () => {
  let signed = false;
  const calls = mockIpc((command, payload) => {
    switch (command) {
      case "profile_get":
        return signed
          ? makeProfile({ point: 326, experience: 1588 })
          : makeProfile();
      case "profile_levels":
        return [
          { level: 3, experience: 1500 },
          { level: 5, experience: 1600 },
        ];
      case "profile_point_page": {
        const { page } = (payload as { input: { page: number } }).input;
        const item =
          page === 2
            ? {
                bizType: 21,
                isDefaultTitle: true,
                title: "积分过期",
                point: -7,
              }
            : signed
              ? { bizType: 1, isDefaultTitle: true, title: "签到", point: 6 }
              : {
                  bizType: 2,
                  isDefaultTitle: true,
                  title: "管理员修改",
                  point: 10,
                };
        return {
          items: [{ ...item, id: "1", createTime: "2026-12-09T08:00:00Z" }],
          total: 11,
        };
      }
      case "profile_sign_in_summary":
        return { continuousDay: signed ? 2 : 1, todaySignIn: signed };
      case "profile_sign_in":
        signed = true;
        return { day: 2, point: 6, experience: 8 };
      default:
        throw new Error(command);
    }
  });
  renderProfilePage();
  await screen.findByText("1001");
  clickTab(i18n.t("profile.tabs.points"));
  expect(await screen.findByText("管理员修改")).toBeTruthy();
  expect(screen.getByText("+10")).toBeTruthy();
  expect(
    screen.getByText(i18n.t("profile.points.remaining", { amount: 20 })),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("kit.pagination.next") }),
  );
  expect(await screen.findByText("-7")).toBeTruthy();
  expect(screen.getByText("积分过期")).toBeTruthy();
  expect(calls).toHaveBeenCalledWith("profile_point_page", {
    input: { page: 2, pageSize: 10 },
  });
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.points.sign") }),
  );
  expect(
    await screen.findByText(
      i18n.t("profile.points.reward", { points: 6, experience: 8 }),
    ),
  ).toBeTruthy();
  expect(screen.getByText("326")).toBeTruthy();
  expect(screen.getByText("1588")).toBeTruthy();
  expect(screen.getByText("+6")).toBeTruthy();
  expect(
    screen.getByText(i18n.t("profile.points.remaining", { amount: 12 })),
  ).toBeTruthy();
  expect(
    screen.getByText(i18n.t("profile.points.streak", { count: 2 })),
  ).toBeTruthy();
  const done = screen.getByRole("button", {
    name: i18n.t("profile.points.signed"),
  });
  expect(done).toHaveProperty("disabled", true);
  fireEvent.click(done);
  expect(calls).toHaveBeenCalledWith("profile_sign_in", {
    input: { sessionId: "1" },
  });
  expect(
    calls.mock.calls.filter(([name]) => name === "profile_sign_in"),
  ).toHaveLength(1);
});

test.each([
  ["资料", true, false, false],
  ["流水", false, true, false],
  ["资料和流水", true, true, false],
  ["资料（服务端已签）", true, false, true],
  ["流水（服务端已签）", false, true, true],
  ["资料和流水（服务端已签）", true, true, true],
] as const)(
  "签到后忽略迟到的%s首查",
  async (_, delayInfo, delayPoints, alreadySigned) => {
    let release!: () => void;
    const pending = new Promise<void>((resolve) => {
      release = resolve;
    });
    let signed = false;
    const calls = mockIpc(async (command) => {
      const before = !signed;
      switch (command) {
        case "profile_get":
          if (before && delayInfo) await pending;
          return before
            ? makeProfile({ point: 42, experience: 10 })
            : makeProfile({ point: 48, experience: 18 });
        case "profile_levels":
          return [];
        case "profile_point_page": {
          if (before && delayPoints) await pending;
          const item = before
            ? {
                point: 37,
                bizType: 2,
                isDefaultTitle: true,
                title: "管理员修改",
              }
            : { point: 6, bizType: 1, isDefaultTitle: true, title: "签到" };
          return {
            items: [{ ...item, id: "1", createTime: "2026-12-09T08:00:00Z" }],
            total: 1,
          };
        }
        case "profile_sign_in_summary":
          return { continuousDay: signed ? 1 : 0, todaySignIn: signed };
        case "profile_sign_in":
          signed = true;
          if (alreadySigned) {
            return Promise.reject({
              code: "backend.server.error",
              params: { serverCode: "1003010000" },
              traceId: "today",
            });
          }
          return { day: 1, point: 6, experience: 8 };
        default:
          throw new Error(command);
      }
    });
    renderProfilePage("/profile?tab=points");
    await screen.findByText(i18n.t("profile.points.streak", { count: 0 }));
    fireEvent.click(
      screen.getByRole("button", { name: i18n.t("profile.points.sign") }),
    );
    await screen.findByText(i18n.t("profile.points.streak", { count: 1 }));
    await act(async () => {
      release();
      await pending;
    });
    await screen.findByRole("button", {
      name: i18n.t("profile.points.signed"),
    });
    for (const command of ["profile_get", "profile_point_page"]) {
      expect(
        calls.mock.calls.filter(([name]) => name === command),
      ).toHaveLength(2);
    }
    expect(screen.getByText("48")).toBeTruthy();
    expect(screen.getByText("18")).toBeTruthy();
    expect(screen.getByText("+6")).toBeTruthy();
    expect(screen.queryByText("+37")).toBeNull();
  },
);

test.each([
  ["未达首级", null, [{ level: 2, experience: 10 }], 2],
  ["无启用等级", null, [], null],
  ["已达最高级", makeProfile().level, [{ level: 3, experience: 1500 }], null],
] as const)(
  "%s时按启用等级显示经验差额",
  async (_, level, levels, remaining) => {
    mockIpc((command) => {
      switch (command) {
        case "profile_get":
          return makeProfile({ level, experience: level ? 1580 : 8 });
        case "profile_levels":
          return levels;
        case "profile_point_page":
          return { items: [], total: 0 };
        case "profile_sign_in_summary":
          return { continuousDay: 1, todaySignIn: true };
        default:
          throw new Error(command);
      }
    });
    const { client } = renderProfilePage("/profile?tab=points");
    await screen.findByText("320");
    await waitFor(() => expect(client.isFetching()).toBe(0));
    if (remaining === null) {
      expect(screen.queryByText(/离下一级/)).toBeNull();
    } else {
      expect(
        await screen.findByText(
          i18n.t("profile.points.remaining", { amount: remaining }),
        ),
      ).toBeTruthy();
    }
  },
);

test("无下一等级时不显示差额，其他设备已签到后重新读取统计且不显示本次奖励", async () => {
  let signed = false;
  mockIpc((command) => {
    switch (command) {
      case "profile_get":
        return makeProfile({ point: 0 });
      case "profile_levels":
        return [{ level: 3, experience: 1500 }];
      case "profile_point_page":
        return { items: [], total: 0 };
      case "profile_sign_in_summary":
        return { continuousDay: signed ? 1 : 0, todaySignIn: signed };
      case "profile_sign_in":
        signed = true;
        return Promise.reject({
          code: "backend.server.error",
          params: { serverCode: "1003010000" },
          traceId: "today",
        });
      default:
        throw new Error(command);
    }
  });
  renderProfilePage("/profile?tab=points");
  expect(await screen.findByText(i18n.t("profile.points.empty"))).toBeTruthy();
  expect(screen.getByText("0")).toBeTruthy();
  expect(screen.queryByText(/离下一级/)).toBeNull();
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.points.sign") }),
  );
  expect(
    await screen.findByRole("button", {
      name: i18n.t("profile.points.signed"),
    }),
  ).toHaveProperty("disabled", true);
  expect(
    screen.getByText(i18n.t("profile.points.streak", { count: 1 })),
  ).toBeTruthy();
  expect(screen.queryByText(/本次获得/)).toBeNull();
});

test("离线时仅显示一条失败提示，重试只重读数据，不会执行签到", async () => {
  let offline = true;
  const calls = mockIpc((command) => {
    if (offline) {
      return Promise.reject({
        code: "backend.network.unreachable",
        params: {},
        traceId: "offline",
      });
    }
    switch (command) {
      case "profile_get":
        return makeProfile();
      case "profile_levels":
        return [];
      case "profile_point_page":
        return { items: [], total: 0 };
      case "profile_sign_in_summary":
        return { continuousDay: 0, todaySignIn: false };
      default:
        throw new Error(command);
    }
  });
  renderProfilePage("/profile?tab=points");
  await screen.findByRole("alert");
  expect(
    screen.getByRole("button", { name: i18n.t("profile.points.sign") }),
  ).toHaveProperty("disabled", true);
  offline = false;
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.common.retry") }),
  );
  await screen.findByText("320");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(calls.mock.calls.some(([name]) => name === "profile_sign_in")).toBe(
    false,
  );
});

test("登录设备标记本机，无逐台操作，确认后只发一次批量退出并刷新", async () => {
  const devices: OnlineDevice[] = [
    {
      tokenId: "9001",
      deviceName: "Windows 桌面端",
      ipAddress: "127.0.0.1",
      loginLocation: "本地",
      browser: "Edge",
      os: "Windows 11",
      loginTime: "2026-12-10T08:00:00Z",
      online: true,
      isCurrent: true,
    },
    {
      tokenId: "9002",
      deviceName: "Chrome 浏览器",
      ipAddress: "10.0.0.8",
      loginLocation: "上海",
      browser: "Chrome",
      os: "macOS",
      loginTime: "2026-12-10T07:30:00Z",
      online: true,
      isCurrent: false,
    },
    {
      tokenId: "9003",
      deviceName: "手机",
      ipAddress: null,
      loginLocation: null,
      browser: null,
      os: null,
      loginTime: null,
      online: true,
      isCurrent: false,
    },
  ];
  let signedOut = false;
  const calls = mockIpc((command) => {
    if (command === "profile_online_devices") {
      return signedOut ? devices.slice(0, 1) : devices;
    }
    if (command === "profile_kickout_other_devices") {
      signedOut = true;
      return null;
    }
    throw new Error(command);
  });
  renderProfilePage("/profile?tab=devices");
  expect(await screen.findByText("Windows 桌面端")).toBeTruthy();
  expect(screen.getByText("Chrome / macOS")).toBeTruthy();
  expect(screen.getByText("10.0.0.8")).toBeTruthy();
  expect(screen.getByText("手机")).toBeTruthy();
  expect(
    within(screen.getByRole("row", { name: /Windows 桌面端/ })).getByText(
      i18n.t("profile.devices.currentBadge"),
    ),
  ).toBeTruthy();
  for (const row of screen.getAllByRole("row")) {
    expect(within(row).queryByRole("button")).toBeNull();
  }

  const signOut = screen.getByRole("button", {
    name: i18n.t("profile.devices.signOutOthers"),
  });
  fireEvent.click(signOut);
  const dialog = await screen.findByRole("alertdialog");
  fireEvent.click(
    within(dialog).getByRole("button", { name: i18n.t("kit.cancel") }),
  );
  expect(signedOut).toBe(false);
  fireEvent.click(signOut);
  fireEvent.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: i18n.t("profile.devices.confirmSignOut"),
    }),
  );
  await waitFor(() => expect(screen.queryByText("手机")).toBeNull());
  expect(screen.getByText("Windows 桌面端")).toBeTruthy();
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_kickout_other_devices"),
  ).toEqual([["profile_kickout_other_devices", { input: { sessionId: "1" } }]]);
  // 即便只有本机一行，也可能还存在与本机同组的会话。
  expect(signOut).toHaveProperty("disabled", false);
});

test("批量退出失败不报成功，切换会话时取消尚未确认的操作", async () => {
  const success = vi.spyOn(toast, "success");
  const calls = mockIpc((command) => {
    if (command === "profile_online_devices") return [];
    if (command === "profile_kickout_other_devices") {
      return Promise.reject({
        code: "backend.network.unreachable",
        params: {},
        traceId: "offline",
      });
    }
    throw new Error(command);
  });
  const { client } = renderProfilePage("/profile?tab=devices");
  const signOut = screen.getByRole("button", {
    name: i18n.t("profile.devices.signOutOthers"),
  });
  await waitFor(() => expect(signOut).toHaveProperty("disabled", false));
  fireEvent.click(signOut);
  fireEvent.click(
    within(await screen.findByRole("alertdialog")).getByRole("button", {
      name: i18n.t("profile.devices.confirmSignOut"),
    }),
  );
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(success).not.toHaveBeenCalled();
  fireEvent.click(signOut);
  expect(await screen.findByRole("alertdialog")).toBeTruthy();
  act(() => {
    client.setQueryData(serverSessionKey, connectedSessionStatus("2"));
  });
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_kickout_other_devices"),
  ).toHaveLength(1);
});

test("选档期间发生换人或同人重登时不发起头像上传，也不污染新会话缓存", async () => {
  let resolvePick!: (
    picked: { token: string; fileName: string; format: null } | null,
  ) => void;
  const pickPromise = new Promise<{
    token: string;
    fileName: string;
    format: null;
  } | null>((resolve) => {
    resolvePick = resolve;
  });
  const session2Profile = makeProfile({
    id: "2002",
    nickname: "鲍勃",
    avatarDataUrl: SAMPLE_AVATAR_DATA_URL,
  });
  let activeProfile = makeProfile();
  const calls = mockIpc((command) => {
    switch (command) {
      case "profile_get":
        return activeProfile;
      case "app_file_pick":
        return pickPromise;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile", "1");
  const uploadButton = await screen.findByRole("button", {
    name: i18n.t("profile.info.uploadAvatar"),
  });
  fireEvent.click(uploadButton);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("app_file_pick", {
      input: {
        purpose: "store",
        extensions: ["png", "jpg", "jpeg", "gif", "webp"],
      },
    }),
  );

  // 选档对话尚未返回时，切换会话到 sessionId = "2"
  activeProfile = session2Profile;
  client.setQueryData(profileInfoKey("2"), session2Profile);
  await act(async () => {
    client.setQueryData(serverSessionKey, connectedSessionStatus("2", "2002"));
  });

  await act(async () => {
    resolvePick({ token: "tok-stale", fileName: "old.png", format: null });
  });

  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_avatar_upload"),
  ).toHaveLength(0);
  expect(client.getQueryData(profileInfoKey("2"))).toEqual(session2Profile);
});

test("头像上传返回前会话已切换时不写回新会话缓存且不触发会话刷新", async () => {
  let resolveUpload!: (result: ProfileWriteResult) => void;
  const uploadPromise = new Promise<ProfileWriteResult>((resolve) => {
    resolveUpload = resolve;
  });
  const session2Profile = makeProfile({
    id: "1001",
    nickname: "重登后的新资料",
    avatarDataUrl: SAMPLE_AVATAR_DATA_URL,
  });
  let activeProfile = makeProfile();
  mockIpc((command) => {
    switch (command) {
      case "profile_get":
        return activeProfile;
      case "app_file_pick":
        return { token: "tok-avatar-race", fileName: "a.png", format: null };
      case "profile_avatar_upload":
        return uploadPromise;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile", "1");
  const uploadButton = await screen.findByRole("button", {
    name: i18n.t("profile.info.uploadAvatar"),
  });
  fireEvent.click(uploadButton);
  await waitFor(() =>
    expect(
      screen.getByRole("button", {
        name: i18n.t("profile.info.uploadingAvatar"),
      }),
    ).toHaveProperty("disabled", true),
  );

  // 同人重登后切换到 sessionId = "2"
  activeProfile = session2Profile;
  client.setQueryData(profileInfoKey("2"), session2Profile);
  await act(async () => {
    client.setQueryData(serverSessionKey, connectedSessionStatus("2", "1001"));
  });
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  await act(async () => {
    resolveUpload({
      status: "synced",
      profile: makeProfile({
        nickname: "旧会话上传结果",
        avatarDataUrl: UPLOADED_AVATAR_DATA_URL,
      }),
    });
  });

  expect(client.getQueryData(profileInfoKey("2"))).toEqual(session2Profile);
  expect(invalidateSpy).not.toHaveBeenCalled();
});

test("改密请求返回前会话已切换时不误退新会话", async () => {
  let resolveUpdate!: () => void;
  const updatePromise = new Promise<null>((resolve) => {
    resolveUpdate = () => resolve(null);
  });
  const calls = mockIpc((command) => {
    switch (command) {
      case "profile_password_policy":
        return null;
      case "profile_password_update":
        return updatePromise;
      case "server_logout":
        return "remoteConfirmed";
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password", "1");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "123456" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.newPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.confirmPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.click(submitButton);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_password_update", {
      input: { sessionId: "1", code: "123456", password: "StrongPass9!" },
    }),
  );

  await act(async () => {
    client.setQueryData(serverSessionKey, connectedSessionStatus("2", "2002"));
  });
  await act(async () => {
    resolveUpdate();
  });

  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "server_logout"),
  ).toHaveLength(0);
});

test("密码策略加载中或失败时禁用提交并支持重试，绝不当成无策略放行", async () => {
  let resolvePolicy!: (value: { minLength: number; maxBytes: number }) => void;
  let attempt = 0;
  const calls = mockIpc((command) => {
    if (command === "profile_password_policy") {
      attempt += 1;
      if (attempt === 1) {
        return new Promise((resolve) => {
          resolvePolicy = resolve;
        });
      }
      if (attempt === 2) {
        return Promise.reject({
          code: "backend.network.unreachable",
          params: {},
          traceId: "policy-fail-trace",
        });
      }
      return { minLength: 10, maxBytes: 72 };
    }
    throw new Error(`Unexpected command: ${command}`);
  });

  renderProfilePage("/profile?tab=password");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  expect(
    screen.getByText(i18n.t("profile.password.policyLoading")),
  ).toBeTruthy();
  expect(submitButton).toHaveProperty("disabled", true);

  await act(async () => {
    resolvePolicy({ minLength: 8, maxBytes: 72 });
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));

  // 第二次挂载模拟策略请求失败：必须显式展示错误和重试按钮，并保持禁用提交。
  const { client } = renderProfilePage("/profile?tab=password", "2");
  const alerts = await screen.findAllByRole("alert");
  expect(
    alerts.some((node) => node.textContent?.includes("policy-fail-trace")),
  ).toBe(true);
  const submitButtons = screen.getAllByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  expect(submitButtons[submitButtons.length - 1]).toHaveProperty(
    "disabled",
    true,
  );

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.common.retry") }),
  );
  await screen.findByText(
    i18n.t("profile.password.policyHint", { minLength: 10, maxBytes: 72 }),
  );
  expect(submitButtons[submitButtons.length - 1]).toHaveProperty(
    "disabled",
    false,
  );
  expect(client).toBeTruthy();
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_password_update"),
  ).toHaveLength(0);
});

test("改密成功后退出清理失败时明确提示本地清理未完成，并仍刷新会话状态", async () => {
  const errorToast = vi.spyOn(toast, "error");
  const successToast = vi.spyOn(toast, "success");
  const calls = mockIpc((command) => {
    switch (command) {
      case "profile_password_policy":
        return null;
      case "profile_password_update":
        return null;
      case "server_logout":
        return Promise.reject({
          code: "server.logout.secret_cleanup_failed",
          params: {},
          traceId: "pw-logout-cleanup",
        });
      case "server_session_status":
        return {
          state: "disconnected",
          session: null,
          rememberedMobile: null,
          expiredReason: null,
          webviewOrigin: "http://tauri.localhost",
        };
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password", "1");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "123456" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.newPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.confirmPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.click(submitButton);

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("server_logout", {
      input: { sessionId: "1" },
    }),
  );
  await waitFor(() =>
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey }),
  );
  expect(successToast).not.toHaveBeenCalled();
  expect(errorToast).toHaveBeenCalledTimes(1);
  const [message, options] = errorToast.mock.calls[0];
  expect(String(message)).toContain("本机退出清理");
  expect(String(options?.description)).toContain("pw-logout-cleanup");
});

test("改密后旧会话退出收到 session_expired 且已切换新会话时不刷新或干扰新会话", async () => {
  let rejectLogout!: (error: unknown) => void;
  const logoutPromise = new Promise<null>((_, reject) => {
    rejectLogout = reject;
  });
  const errorToast = vi.spyOn(toast, "error");
  const successToast = vi.spyOn(toast, "success");
  const calls = mockIpc((command) => {
    switch (command) {
      case "profile_password_policy":
        return null;
      case "profile_password_update":
        return null;
      case "server_logout":
        return logoutPromise;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password", "1");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));

  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "123456" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.newPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.confirmPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.click(submitButton);

  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("server_logout", {
      input: { sessionId: "1" },
    }),
  );

  // server_logout 在途时已切到新会话 2；旧回调返回 session_expired 不得刷新会话 2 也不得报清理故障。
  await act(async () => {
    client.setQueryData(serverSessionKey, connectedSessionStatus("2", "1001"));
  });
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");
  await act(async () => {
    rejectLogout({
      code: "backend.auth.session_expired",
      params: {},
      traceId: "stale-pw-logout",
    });
  });

  expect(invalidateSpy).not.toHaveBeenCalled();
  expect(errorToast).not.toHaveBeenCalled();
  expect(successToast).not.toHaveBeenCalled();
});

test("性别未设置时保持未选态，仅修改昵称或性别时只提交变更字段，无改动时禁用保存", async () => {
  let profile = makeProfile({ nickname: null, sex: null });
  const calls = mockIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "profile_update": {
        const input = (
          payload as {
            input: { sessionId: string; nickname?: string; sex?: number };
          }
        ).input;
        profile = {
          ...profile,
          nickname: input.nickname ?? profile.nickname,
          sex: input.sex ?? profile.sex,
        };
        return {
          status: "synced",
          profile: { ...profile },
        } satisfies ProfileWriteResult;
      }
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  renderProfilePage();
  await screen.findByLabelText(requiredLabel("profile.info.nickname"));
  const sexCombobox = screen.getByRole("combobox", {
    name: i18n.t("profile.info.sex"),
  });
  const saveButton = screen.getByRole("button", {
    name: i18n.t("profile.info.save"),
  });
  expect(saveButton).toHaveProperty("disabled", true);
  expect(sexCombobox.textContent).not.toContain(
    i18n.t("profile.info.sexUnknown"),
  );

  // 仅修改性别（此时原昵称为 null）只提交 sex，不要求补填昵称
  fireEvent.click(sexCombobox);
  fireEvent.click(
    screen.getByRole("option", { name: i18n.t("profile.info.sexMale") }),
  );
  fireEvent.click(saveButton);
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_update", {
      input: {
        sessionId: "1",
        sex: 1,
      },
    }),
  );

  // 再仅修改昵称时只提交 nickname，不顺带提交 sex
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.info.nickname")),
    { target: { value: "增量昵称" } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.save") }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("profile_update", {
      input: {
        sessionId: "1",
        nickname: "增量昵称",
      },
    }),
  );
});

test("资料或头像已提交但后续刷新失败时明确提示已提交，重试刷新仅拉取不重复写入", async () => {
  let profile = makeProfile();
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "app_file_pick":
        return { token: "tok-refresh-fail", fileName: "new.png", format: null };
      case "profile_update":
        profile = { ...profile, nickname: "服务端已写入昵称" };
        return {
          status: "refreshFailed",
          error: {
            code: "backend.network.unreachable",
            params: {},
            traceId: "update-refresh-fail",
          },
        } satisfies ProfileWriteResult;
      case "profile_avatar_upload":
        profile = {
          ...profile,
          avatar: "/admin-api/infra/file/10/get/new.png",
          avatarDataUrl: UPLOADED_AVATAR_DATA_URL,
        };
        return {
          status: "refreshFailed",
          error: {
            code: "backend.server.error",
            params: { serverCode: "503" },
            traceId: "avatar-refresh-fail",
          },
        } satisfies ProfileWriteResult;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  renderProfilePage();
  const nicknameInput = await screen.findByLabelText(
    requiredLabel("profile.info.nickname"),
  );
  fireEvent.change(nicknameInput, { target: { value: "服务端已写入昵称" } });
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.save") }),
  );

  expect(
    await screen.findByText(i18n.t("profile.info.savedRefreshFailed")),
  ).toBeTruthy();
  expect(screen.getByText(/update-refresh-fail/)).toBeTruthy();

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.retryRefresh") }),
  );
  await screen.findByText("服务端已写入昵称");
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_update"),
  ).toHaveLength(1);
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_get"),
  ).toHaveLength(2);

  // 头像上传已提交但刷新失败：重试刷新不重传文件也不重发 profile_avatar_upload
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.uploadAvatar") }),
  );
  expect(
    await screen.findByText(i18n.t("profile.info.avatarUploadedRefreshFailed")),
  ).toBeTruthy();
  expect(screen.getByText(/avatar-refresh-fail/)).toBeTruthy();

  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.retryRefresh") }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("img", { name: "服务端已写入昵称" }).getAttribute("src"),
    ).toBe(UPLOADED_AVATAR_DATA_URL),
  );
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "profile_avatar_upload"),
  ).toHaveLength(1);
});

test("会员资料存在非法性别枚举或空会员编号时立即抛错", async () => {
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
          <p data-testid="caught">{this.state.error.message}</p>
        ) : (
          this.props.children
        );
      }
    }

    mockIpc((command) => {
      if (command === "profile_get") {
        return makeProfile({ id: "   ", nickname: null, mobile: null });
      }
      throw new Error(`Unexpected command: ${command}`);
    });
    const first = queryWrapper();
    first.client.setQueryData(serverSessionKey, connectedSessionStatus("1"));
    const firstView = render(
      <MemoryRouter initialEntries={["/profile"]}>
        <CatchBoundary>
          <ProfilePage />
        </CatchBoundary>
      </MemoryRouter>,
      { wrapper: first.wrapper },
    );
    expect(await screen.findByTestId("caught")).toHaveProperty(
      "textContent",
      "Profile id is empty",
    );
    firstView.unmount();

    mockIpc((command) => {
      if (command === "profile_get") {
        return makeProfile({ sex: 9 });
      }
      throw new Error(`Unexpected command: ${command}`);
    });
    const second = queryWrapper();
    second.client.setQueryData(serverSessionKey, connectedSessionStatus("1"));
    render(
      <MemoryRouter initialEntries={["/profile"]}>
        <CatchBoundary>
          <ProfilePage />
        </CatchBoundary>
      </MemoryRouter>,
      { wrapper: second.wrapper },
    );
    expect(await screen.findByTestId("caught")).toHaveProperty(
      "textContent",
      "Invalid profile sex: 9",
    );
  } finally {
    errorSpy.mockRestore();
  }
});

test("头像刷新失败告警在表单保存同步成功后立即清除，清空头像重试刷新提示已清空", async () => {
  const successToast = vi.spyOn(toast, "success");
  let profile = makeProfile();
  let clearAvatarMode: "synced" | "refreshFailed" = "refreshFailed";
  mockIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "app_file_pick":
        return { token: "tok-cross-card", fileName: "new.png", format: null };
      case "profile_avatar_upload":
        profile = {
          ...profile,
          avatar: "/admin-api/infra/file/10/get/cross.png",
          avatarDataUrl: UPLOADED_AVATAR_DATA_URL,
        };
        return {
          status: "refreshFailed",
          error: {
            code: "backend.server.error",
            params: {},
            traceId: "cross-card-avatar-fail",
          },
        } satisfies ProfileWriteResult;
      case "profile_update": {
        const input = (
          payload as {
            input: { sessionId: string; nickname?: string; avatar?: string };
          }
        ).input;
        if (input.avatar === "") {
          profile = { ...profile, avatar: null, avatarDataUrl: null };
          if (clearAvatarMode === "refreshFailed") {
            return {
              status: "refreshFailed",
              error: {
                code: "backend.network.unreachable",
                params: {},
                traceId: "clear-avatar-refresh-fail",
              },
            } satisfies ProfileWriteResult;
          }
          return {
            status: "synced",
            profile: { ...profile },
          } satisfies ProfileWriteResult;
        }
        profile = {
          ...profile,
          nickname: input.nickname ?? profile.nickname,
        };
        return {
          status: "synced",
          profile: { ...profile },
        } satisfies ProfileWriteResult;
      }
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  renderProfilePage();
  const uploadButton = await screen.findByRole("button", {
    name: i18n.t("profile.info.uploadAvatar"),
  });
  fireEvent.click(uploadButton);
  expect(
    await screen.findByText(i18n.t("profile.info.avatarUploadedRefreshFailed")),
  ).toBeTruthy();

  // 在表单卡片保存昵称并 Synced 后，顶部头像刷新失败告警必须联动清除。
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.info.nickname")),
    { target: { value: "跨卡同步昵称" } },
  );
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.save") }),
  );
  await screen.findByText("跨卡同步昵称");
  expect(
    screen.queryByText(i18n.t("profile.info.avatarUploadedRefreshFailed")),
  ).toBeNull();

  // 清空头像返回 RefreshFailed 后点击重试刷新，应弹出“头像已清空”提示并清除告警。
  clearAvatarMode = "refreshFailed";
  successToast.mockClear();
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.clearAvatar") }),
  );
  expect(
    await screen.findByText(i18n.t("profile.info.avatarClearedRefreshFailed")),
  ).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.retryRefresh") }),
  );
  await waitFor(() =>
    expect(
      screen.queryByText(i18n.t("profile.info.avatarClearedRefreshFailed")),
    ).toBeNull(),
  );
  expect(successToast).toHaveBeenCalledWith(
    i18n.t("profile.info.avatarCleared"),
  );
});

test("点击上传头像取消选择或上传失败时保留原刷新失败提示，仅上传并刷新成功后清除", async () => {
  const successToast = vi.spyOn(toast, "success");
  let profile = makeProfile();
  let pickCount = 0;
  let uploadCount = 0;
  let pickMode: "cancel" | "pick" = "cancel";
  let uploadMode: "fail" | "synced" = "fail";

  mockIpc((command, payload) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_get":
        return { ...profile };
      case "profile_update": {
        const input = (
          payload as { input: { sessionId: string; nickname?: string } }
        ).input;
        profile = {
          ...profile,
          nickname: input.nickname ?? profile.nickname,
        };
        return {
          status: "refreshFailed",
          error: {
            code: "backend.server.error",
            params: {},
            traceId: "save-refresh-fail-keep",
          },
        } satisfies ProfileWriteResult;
      }
      case "app_file_pick":
        pickCount += 1;
        if (pickMode === "cancel") {
          return null;
        }
        return {
          token: `tok-avatar-${pickCount}`,
          fileName: "new.png",
          format: null,
        };
      case "profile_avatar_upload":
        uploadCount += 1;
        if (uploadMode === "fail") {
          return Promise.reject({
            code: "backend.file.type_not_allowed",
            params: {},
            traceId: "avatar-upload-rejected",
          });
        }
        profile = {
          ...profile,
          avatar: "/admin-api/infra/file/10/get/final.png",
          avatarDataUrl: UPLOADED_AVATAR_DATA_URL,
        };
        return {
          status: "synced",
          profile: { ...profile },
        } satisfies ProfileWriteResult;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  renderProfilePage();
  const nicknameInput = await screen.findByLabelText(
    requiredLabel("profile.info.nickname"),
  );
  fireEvent.change(nicknameInput, { target: { value: "保留告警昵称" } });
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.info.save") }),
  );
  expect(
    await screen.findByText(i18n.t("profile.info.savedRefreshFailed")),
  ).toBeTruthy();
  expect(screen.getByText(/save-refresh-fail-keep/)).toBeTruthy();

  // 1. 点击“上传头像”并在文件选择器中取消：未发起写入，原刷新失败提示必须保留。
  const uploadButton = screen.getByRole("button", {
    name: i18n.t("profile.info.uploadAvatar"),
  });
  pickMode = "cancel";
  fireEvent.click(uploadButton);
  await waitFor(() => expect(pickCount).toBe(1), { timeout: 2000 });
  expect(uploadCount).toBe(0);
  expect(
    screen.getByText(i18n.t("profile.info.savedRefreshFailed")),
  ).toBeTruthy();
  expect(screen.getByText(/save-refresh-fail-keep/)).toBeTruthy();

  // 2. 选择文件但上传失败：展示上传错误，同时仍保留原刷新失败提示。
  pickMode = "pick";
  uploadMode = "fail";
  fireEvent.click(uploadButton);
  expect(
    await screen.findByText(i18n.t("errors.backend.file.type_not_allowed")),
  ).toBeTruthy();
  expect(uploadCount).toBe(1);
  expect(
    screen.getByText(i18n.t("profile.info.savedRefreshFailed")),
  ).toBeTruthy();
  expect(screen.getByText(/save-refresh-fail-keep/)).toBeTruthy();

  // 3. 再次上传并刷新成功（Synced）：清除原刷新失败提示并弹出成功提示。
  uploadMode = "synced";
  successToast.mockClear();
  fireEvent.click(uploadButton);
  await waitFor(
    () =>
      expect(
        screen.queryByText(i18n.t("profile.info.savedRefreshFailed")),
      ).toBeNull(),
    { timeout: 2000 },
  );
  expect(uploadCount).toBe(2);
  expect(successToast).toHaveBeenCalledWith(
    i18n.t("profile.info.avatarUploaded"),
  );
});

test("点击发送改密短信后同步切换会话时，IPC 仍携带发起时的原会话标识", async () => {
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_password_policy":
        return null;
      case "profile_password_sms_send":
        return 6;
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password", "1");
  const sendButton = await screen.findByRole("button", {
    name: i18n.t("profile.password.smsSend"),
  });

  await act(async () => {
    fireEvent.click(sendButton);
    client.setQueryData(serverSessionKey, connectedSessionStatus("2", "2002"));
    await Promise.resolve();
  });

  await waitFor(() =>
    expect(
      calls.mock.calls.filter(([cmd]) => cmd === "profile_password_sms_send"),
    ).toHaveLength(1),
  );
  const sent = calls.mock.calls.filter(
    ([cmd]) => cmd === "profile_password_sms_send",
  );
  expect(sent[0][1]).toEqual({ input: { sessionId: "1" } });
});

test("改密后本机退出清理完成但远端未确认时弹出未确认提醒并刷新会话", async () => {
  const successToast = vi.spyOn(toast, "success");
  const warningToast = vi.spyOn(toast, "warning");
  mockIpc((command) => {
    switch (command) {
      case "profile_password_policy":
        return null;
      case "profile_password_update":
        return null;
      case "server_logout":
        return "remoteUnconfirmed";
      case "server_session_status":
        return {
          state: "disconnected",
          session: null,
          rememberedMobile: null,
          expiredReason: null,
          webviewOrigin: "http://tauri.localhost",
        };
      default:
        throw new Error(`Unexpected command: ${command}`);
    }
  });

  const { client } = renderProfilePage("/profile?tab=password", "1");
  const submitButton = screen.getByRole("button", {
    name: i18n.t("profile.password.submit"),
  });
  await waitFor(() => expect(submitButton).toHaveProperty("disabled", false));
  const invalidateSpy = vi.spyOn(client, "invalidateQueries");

  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "123456" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.newPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.confirmPassword")),
    { target: { value: "StrongPass9!" } },
  );
  fireEvent.click(submitButton);

  await waitFor(() =>
    expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: serverSessionKey }),
  );
  expect(successToast).not.toHaveBeenCalled();
  expect(warningToast).toHaveBeenCalledWith(
    i18n.t("profile.password.savedReloginRemoteUnconfirmed"),
  );
});

test("注销短信投递被拒绝时显示错误，发送按钮不进入倒计时", async () => {
  const success = vi.spyOn(toast, "success");
  mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_deletion_sms_send":
        return Promise.reject({
          code: "backend.server.error",
          params: { serverCode: "503" },
          traceId: "deletion-sms-rejected",
        });
      default:
        throw new Error(command);
    }
  });
  renderProfilePage("/profile?tab=deletion");
  const name = i18n.t("profile.password.smsSend");
  fireEvent.click(await screen.findByRole("button", { name }));
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(i18n.t("errors.backend.server.error"));
  expect(screen.getByRole("button", { name })).toHaveProperty(
    "disabled",
    false,
  );
  expect(success).not.toHaveBeenCalled();
});

test("注销使用当前会话发送短信并在确认后退出", async () => {
  const success = vi.spyOn(toast, "success");
  const calls = mockIpc((command) => {
    switch (command) {
      case "server_session_status":
        return connectedSessionStatus("1");
      case "profile_deletion_sms_send":
        return 6;
      case "profile_deletion_request":
        return null;
      case "server_logout":
        return "remoteConfirmed";
      default:
        throw new Error(command);
    }
  });
  renderProfilePage("/profile?tab=deletion");
  const confirm = await screen.findByRole("button", {
    name: i18n.t("profile.deletion.confirm"),
  });
  expect(confirm).toHaveProperty("disabled", true);
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("profile.password.smsSend") }),
  );
  expect(
    await screen.findByRole("button", {
      name: i18n.t("profile.password.smsCooldown", { seconds: 60 }),
    }),
  ).toHaveProperty("disabled", true);
  expect(calls).toHaveBeenCalledWith("profile_deletion_sms_send", {
    input: { sessionId: "1" },
  });
  fireEvent.change(
    screen.getByLabelText(requiredLabel("profile.password.smsCode")),
    { target: { value: "123456" } },
  );
  fireEvent.click(confirm);
  await waitFor(() =>
    expect(success).toHaveBeenCalledWith(i18n.t("profile.deletion.submitted")),
  );
  expect(calls).toHaveBeenCalledWith("profile_deletion_request", {
    input: { sessionId: "1", code: "123456" },
  });
  expect(calls).toHaveBeenCalledWith("server_logout", {
    input: { sessionId: "1" },
  });
});
