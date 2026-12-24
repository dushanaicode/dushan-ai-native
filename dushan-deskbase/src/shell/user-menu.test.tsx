import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, it, vi } from "vitest";
import {
  currentUser,
  mockAppIpc,
  queryWrapper,
} from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import { UserMenu } from "./user-menu";

it("账户由 props 注入；本机模式没有会话动作，语言通过同一设置 mutation 保存", async () => {
  const calls = mockAppIpc();
  render(
    <MemoryRouter>
      <UserMenu
        user={{ ...currentUser, displayName: "测试账户" }}
        profilePath="/account/profile"
      />
    </MemoryRouter>,
    { wrapper: queryWrapper().wrapper },
  );
  fireEvent.pointerDown(
    await screen.findByRole("button", { name: "测试账户" }),
    { button: 0, ctrlKey: false },
  );
  expect(
    await screen.findByRole("menuitem", { name: /个人资料/ }),
  ).toBeTruthy();
  expect(screen.queryByRole("menuitem", { name: /锁定/ })).toBeNull();
  fireEvent.click(screen.getByRole("menuitemradio", { name: "English" }));
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("app_settings_update", {
      input: { language: "en-US" },
    }),
  );
});
it("登录模式显示锁定与退出，缺少 profilePath 时不提供资料路由", async () => {
  mockAppIpc();
  render(
    <MemoryRouter>
      <UserMenu
        user={{ ...currentUser, displayName: "登录账户", mode: "login" }}
      />
    </MemoryRouter>,
    { wrapper: queryWrapper().wrapper },
  );
  fireEvent.pointerDown(
    await screen.findByRole("button", { name: "登录账户" }),
    { button: 0, ctrlKey: false },
  );
  expect(await screen.findByRole("menuitem", { name: /锁定/ })).toBeTruthy();
  expect(screen.getByRole("menuitem", { name: /退出/ })).toBeTruthy();
  expect(screen.queryByRole("menuitem", { name: /个人资料/ })).toBeNull();
});
const SAMPLE_AVATAR_DATA_URL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";

it("传入服务器会员时展示昵称、手机号与 data URL 头像，并在菜单中支持退出服务器登录", async () => {
  mockAppIpc();
  const onServerLogout = vi.fn();
  render(
    <MemoryRouter>
      <UserMenu
        user={currentUser}
        serverUser={{
          displayName: "爱丽丝",
          mobile: "13800138000",
          avatar: SAMPLE_AVATAR_DATA_URL,
        }}
        onServerLogout={onServerLogout}
      />
    </MemoryRouter>,
    { wrapper: queryWrapper().wrapper },
  );
  const trigger = await screen.findByRole("button", { name: "爱丽丝" });
  expect(trigger.textContent).toContain("爱丽丝");
  expect(
    trigger.querySelector(`img[src="${SAMPLE_AVATAR_DATA_URL}"]`),
  ).toBeTruthy();
  fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
  expect(await screen.findByText("13800138000")).toBeTruthy();
  fireEvent.click(screen.getByRole("menuitem", { name: "退出登录" }));
  expect(onServerLogout).toHaveBeenCalledTimes(1);
});

it("顶栏头像拒绝原始 http(s) 与非白名单 data URL，回退显示首字", async () => {
  mockAppIpc();
  const { rerender } = render(
    <MemoryRouter>
      <UserMenu
        user={currentUser}
        serverUser={{
          displayName: "爱丽丝",
          mobile: "13800138000",
          avatar: "https://example.com/avatar.png",
        }}
      />
    </MemoryRouter>,
    { wrapper: queryWrapper().wrapper },
  );
  const trigger = await screen.findByRole("button", { name: "爱丽丝" });
  expect(trigger.querySelector("img")).toBeNull();
  expect(trigger.textContent).toContain("爱");

  rerender(
    <MemoryRouter>
      <UserMenu
        user={currentUser}
        serverUser={{
          displayName: "爱丽丝",
          mobile: "13800138000",
          avatar: "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=",
        }}
      />
    </MemoryRouter>,
  );
  expect(trigger.querySelector("img")).toBeNull();
  expect(trigger.textContent).toContain("爱");
});

it("英文菜单用英文显示中文选项并保留用户昵称", async () => {
  mockAppIpc(undefined, { language: { value: "en-US", source: "default" } });
  await i18n.changeLanguage("en-US");
  try {
    render(
      <MemoryRouter>
        <UserMenu user={{ ...currentUser, displayName: "会员" }} />
      </MemoryRouter>,
      { wrapper: queryWrapper().wrapper },
    );
    fireEvent.pointerDown(await screen.findByRole("button", { name: "会员" }), {
      button: 0,
      ctrlKey: false,
    });
    expect(
      await screen.findByRole("menuitemradio", { name: "Simplified Chinese" }),
    ).toBeTruthy();
    expect(screen.queryByText("简体中文")).toBeNull();
  } finally {
    await i18n.changeLanguage("zh-CN");
  }
});
