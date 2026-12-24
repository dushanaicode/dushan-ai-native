import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { expect, test } from "vitest";
import { queryWrapper } from "@/core/core.test-support";
import { i18n } from "@/core/i18n";
import type { AnnouncementItem } from "@/lib/generated/AnnouncementItem";
import type { AnnouncementPageResult } from "@/lib/generated/AnnouncementPageResult";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { AnnouncementPage } from "./announcement-page";

const sampleAnnouncement: AnnouncementItem = {
  id: "1024",
  title: "系统升级维护通知",
  content: "本周日 02:00 进行例行维护，预计持续 30 分钟。",
  status: 2,
  isTop: true,
  sort: 1,
  category: 1,
  publishTime: "2026-12-09T10:00:00Z",
  expireTime: null,
  publisher: "运营团队",
  createTime: "2026-12-09T09:00:00Z",
};

test("展示公告列表并支持按标题搜索与查看详情", async () => {
  const calls = mockIpc((command, payload) => {
    if (command === "announcement_page") {
      const { input } = payload as {
        input: { page: number; pageSize: number; title?: string };
      };
      const items =
        !input.title || sampleAnnouncement.title.includes(input.title)
          ? [sampleAnnouncement]
          : [];
      return {
        items,
        total: items.length,
      } satisfies AnnouncementPageResult;
    }
    if (command === "announcement_get") {
      return sampleAnnouncement;
    }
    throw new Error(`Unexpected command: ${command}`);
  });

  const { wrapper } = queryWrapper();
  render(<AnnouncementPage />, { wrapper });

  expect(await screen.findByText("系统升级维护通知")).toBeTruthy();
  expect(screen.getByText(i18n.t("announcement.pinned"))).toBeTruthy();
  const categoryBadge = screen.getByText(
    i18n.t("announcement.category.maintenance"),
  );
  expect(categoryBadge.className).toContain("whitespace-nowrap");
  expect(categoryBadge.closest("td")?.className).toContain("whitespace-nowrap");
  expect(
    screen.getByText(i18n.t("announcement.status.published")),
  ).toBeTruthy();
  expect(screen.getByText("运营团队")).toBeTruthy();

  fireEvent.change(screen.getByLabelText(i18n.t("announcement.searchLabel")), {
    target: { value: "维护" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("announcement.search") }),
  );
  await waitFor(() =>
    expect(calls).toHaveBeenCalledWith("announcement_page", {
      input: { page: 1, pageSize: 20, title: "维护" },
    }),
  );

  fireEvent.click(
    await screen.findByRole("button", {
      name: i18n.t("announcement.viewDetail"),
    }),
  );
  const dialog = await screen.findByRole("dialog");
  expect(
    await within(dialog).findByText(
      "本周日 02:00 进行例行维护，预计持续 30 分钟。",
    ),
  ).toBeTruthy();
  expect(calls).toHaveBeenCalledWith("announcement_get", {
    input: { id: "1024" },
  });
});

test("接口报错时显示 IPC 错误与追踪 ID，可重试", async () => {
  const calls = mockIpc((command) => {
    if (command === "announcement_page") {
      return Promise.reject({
        code: "backend.auth.permission_denied",
        params: {},
        traceId: "announcement-err-trace",
      });
    }
    throw new Error(`Unexpected command: ${command}`);
  });

  const { wrapper } = queryWrapper();
  render(<AnnouncementPage />, { wrapper });

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("announcement-err-trace");
  expect(alert.textContent).toContain(
    i18n.t("errors.backend.auth.permission_denied"),
  );
  fireEvent.click(
    screen.getByRole("button", { name: i18n.t("kit.error.retry") }),
  );
  await waitFor(() => expect(calls).toHaveBeenCalledTimes(2));
});

test("公告详情不存在时在弹窗内展示 IPC 错误与追踪 ID", async () => {
  mockIpc((command) => {
    if (command === "announcement_page") {
      return {
        items: [sampleAnnouncement],
        total: 1,
      } satisfies AnnouncementPageResult;
    }
    if (command === "announcement_get") {
      return Promise.reject({
        code: "backend.server.not_found",
        params: {},
        traceId: "announcement-detail-404",
      });
    }
    throw new Error(`Unexpected command: ${command}`);
  });

  const { wrapper } = queryWrapper();
  render(<AnnouncementPage />, { wrapper });

  fireEvent.click(
    await screen.findByRole("button", {
      name: i18n.t("announcement.viewDetail"),
    }),
  );
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText(/announcement-detail-404/);
});

test("公告详情按富文本渲染 HTML 正文，远程图片显示占位且链接不可点击", async () => {
  const richAnnouncement: AnnouncementItem = {
    ...sampleAnnouncement,
    id: "2048",
    title: "富文本发布公告",
    content:
      '<p>本次更新包含<strong>多项优化</strong>：</p><ul><li>修复显示问题</li></ul><img src="https://example.com/banner.png" alt="封面"><p><a href="https://example.com/changelog">更新说明</a></p><script>alert(1)</script>',
  };

  mockIpc((command) => {
    if (command === "announcement_page") {
      return {
        items: [richAnnouncement],
        total: 1,
      } satisfies AnnouncementPageResult;
    }
    if (command === "announcement_get") {
      return richAnnouncement;
    }
    throw new Error(`Unexpected command: ${command}`);
  });

  const { wrapper } = queryWrapper();
  render(<AnnouncementPage />, { wrapper });

  fireEvent.click(
    await screen.findByRole("button", {
      name: i18n.t("announcement.viewDetail"),
    }),
  );

  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("多项优化");
  expect(dialog.querySelector("strong")?.textContent).toBe("多项优化");
  expect(dialog.querySelector("li")?.textContent).toBe("修复显示问题");
  expect(dialog.querySelector("img,script,a")).toBeNull();
  expect(
    within(dialog).getByText(
      i18n.t("kit.richText.imagePlaceholderWithAlt", { alt: "封面" }),
    ),
  ).toBeTruthy();
  expect(dialog.textContent).toContain(
    "更新说明 (https://example.com/changelog)",
  );
});
