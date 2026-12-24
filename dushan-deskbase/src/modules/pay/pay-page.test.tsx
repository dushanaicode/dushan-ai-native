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
import type { PayOrder } from "@/lib/generated/PayOrder";
import type { PaySubmitResult } from "@/lib/generated/PaySubmitResult";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { PayPage } from "./pay-page";

const connected = {
  state: "connected",
  session: {
    sessionId: "1",
    serverUrl: "https://example.org",
    user: {
      id: "4",
      nickname: "Alex",
      mobile: null,
      avatar: null,
      avatarDataUrl: null,
    },
    connectedAt: "2026-12-18T10:00:00Z",
    lastRefreshedAt: null,
    refreshCount: 0,
    deletionCancelled: false,
  },
  rememberedMobile: null,
  expiredReason: null,
  webviewOrigin: "http://tauri.localhost",
} satisfies ServerSessionStatus;
const expiresAt = new Date(Date.now() + 900000).toISOString().slice(0, -1);
const initial: PayOrder = {
  id: "9223372036854775805",
  subject: "课程报名",
  amountFen: 12345,
  currency: "CNY",
  state: "OPEN",
  expiresAt,
  paidAt: null,
  version: 1,
  products: ["MOCK"],
  attemptId: null,
  attemptState: null,
  product: null,
  canSubmit: true,
  canClose: true,
  reviewRequired: false,
  refundId: null,
};
const attemptId = "9223372036854775804";
const receipt = { attemptId, expiresAt, version: 2 };
const mock = {
  ...receipt,
  action: "MOCK",
  payload: `mockpay:${attemptId}`,
} satisfies PaySubmitResult;
const waiting: PayOrder = {
  ...initial,
  ...receipt,
  product: "MOCK",
  attemptState: "WAITING",
  canSubmit: false,
  products: [],
};
const paid: PayOrder = {
  ...waiting,
  version: 3,
  state: "PAID",
  attemptState: "PAID",
  paidAt: expiresAt,
  canClose: false,
};
const conflict = {
  code: "backend.server.error",
  params: { serverCode: "1006001001" },
  traceId: "test",
};

function delayed<T>() {
  let resolve!: (result: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

async function mount(
  handle: (command: string) => unknown,
  order: PayOrder = initial,
) {
  const { client, wrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, connected);
  let first = true;
  const calls = mockIpc((command, args) => {
    if (command === "pay_order_page") {
      const { input } = args as { input: { sessionId: string } };
      return input.sessionId === "1"
        ? { items: [order], total: 1 }
        : { items: [], total: 0 };
    }
    if (command === "pay_order_get" && first) {
      first = false;
      return order;
    }
    return handle(command);
  });
  const rendered = render(
    <MemoryRouter>
      <PayPage />
    </MemoryRouter>,
    { wrapper },
  );
  await screen.findByText(order.subject);
  fireEvent.click(
    screen.getByRole("button", {
      name: i18n.t(order.canSubmit ? "pay.start" : "pay.details"),
    }),
  );
  await screen.findByText(
    order.canSubmit ? i18n.t("pay.choose") : i18n.t("pay.poll"),
  );
  const count = (name: string) =>
    calls.mock.calls.filter(([cmd]) => cmd === name).length;
  return { client, calls, count, unmount: rendered.unmount };
}
function click(key: string) {
  fireEvent.click(screen.getByRole("button", { name: i18n.t(key) }));
}
async function tick(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}
afterEach(() => {
  vi.useRealTimers();
});

test.each([
  ["MOCK", mock, "pay.mockHint"],
  [
    "WX_NATIVE",
    { ...receipt, action: "QR", payload: "weixin://test" },
    "pay.scan",
  ],
] as const)(
  "仅本地绘制 %s，过期销毁，保留查单",
  async (product, result, hint) => {
    const { client, calls } = await mount(
      () => ({
        ...result,
        expiresAt: new Date(Date.now() + 2000).toISOString().slice(0, -1),
      }),
      { ...initial, products: [product] },
    );
    expect(screen.getAllByText("¥123.45")).toHaveLength(2);
    expect(screen.queryByText(i18n.t("pay.product.ALI_PC"))).toBeNull();
    vi.useFakeTimers();
    await act(async () => click(`pay.product.${product}`));
    expect(screen.getByText(i18n.t(hint))).toBeTruthy();
    expect(screen.getByRole("img").getAttribute("src")).toMatch(
      /^data:image\/svg\+xml,/,
    );
    expect(
      JSON.stringify(client.getQueriesData({ queryKey: ["pay"] })),
    ).not.toContain(result.payload);
    expect(calls).toHaveBeenCalledWith("pay_order_submit", {
      input: { sessionId: "1", orderId: initial.id, product, version: 1 },
    });
    await tick(2001);
    expect(screen.queryByRole("img")).toBeNull();
    expect(screen.getByText(i18n.t("pay.paid"))).toBeTruthy();
  },
);

test("URL 连点只提交一次，打开浏览器不判成功", async () => {
  const result = delayed<PaySubmitResult>();
  const { count } = await mount(() => result.promise, {
    ...initial,
    products: ["ALI_PC"],
  });
  const button = screen.getByRole("button", {
    name: i18n.t("pay.product.ALI_PC"),
  });
  fireEvent.click(button);
  fireEvent.click(button);
  await act(async () => result.resolve({ ...receipt, action: "URL" }));
  expect(count("pay_order_submit")).toBe(1);
  expect(screen.getByText(i18n.t("pay.opened"))).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByRole("dialog")).toBeTruthy();
});

test("NONE 回读原单，五秒单路，手动与在途同步合并，支付后刷新列表", async () => {
  const sync = delayed<PayOrder>();
  const { calls, count } = await mount((command) => {
    if (command === "pay_order_submit") return { ...receipt, action: "NONE" };
    if (command === "pay_order_get") return waiting;
    return sync.promise;
  });
  vi.useFakeTimers();
  await act(async () => click("pay.product.MOCK"));
  expect(count("pay_order_get")).toBe(2);
  expect(screen.queryByRole("img")).toBeNull();
  await tick(4999);
  expect(count("pay_order_sync")).toBe(0);
  await tick(1);
  click("pay.paid");
  await tick(10000);
  expect(count("pay_order_sync")).toBe(1);
  expect(calls).toHaveBeenCalledWith("pay_order_sync", {
    input: { sessionId: "1", id: initial.id, version: 2 },
  });
  await act(async () => sync.resolve(paid));
  await tick(10000);
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(count("pay_order_page")).toBe(2);
  expect(count("pay_order_sync")).toBe(1);
  expect(screen.getByText(/课程报名 · ¥123.45 · 已支付/)).toBeTruthy();
});

test("版本冲突先 get，再按新版本查；需要复核不能显示成功", async () => {
  let attempts = 0;
  const { calls, count } = await mount((cmd) => {
    if (cmd === "pay_order_get") return { ...waiting, version: 8 };
    if (++attempts === 1) throw conflict;
    return { ...paid, reviewRequired: true, version: 9 };
  }, waiting);
  await act(async () => click("pay.paid"));
  expect(count("pay_order_get")).toBe(2);
  expect(count("pay_order_sync")).toBe(1);
  await act(async () => click("pay.paid"));
  expect(calls).toHaveBeenCalledWith("pay_order_sync", {
    input: { sessionId: "1", id: initial.id, version: 8 },
  });
  expect(screen.getByText(i18n.t("pay.review"))).toBeTruthy();
  expect(screen.getByRole("dialog")).toBeTruthy();
});

test.each(["pay.gateway.rejected", "pay.gateway.open_failed"])(
  "%s 保留查询入口，不重新打开",
  async (code) => {
    const { count } = await mount(
      (cmd) => {
        if (cmd === "pay_order_submit")
          throw { code, params: {}, traceId: "test" };
        return { ...waiting, product: "ALI_PC" };
      },
      { ...initial, products: ["ALI_PC"] },
    );
    click("pay.product.ALI_PC");
    await screen.findByText(i18n.t(`errors.${code}`));
    await act(async () => click("pay.paid"));
    expect(count("pay_order_sync")).toBe(1);
    expect(count("pay_order_submit")).toBe(1);
  },
);

test.each(["PAID", "CLOSED"] as const)(
  "二次确认后关单，CLOSING 继续查直到 %s",
  async (state) => {
    const { count } = await mount((cmd) => {
      if (cmd === "pay_order_close")
        return {
          ...waiting,
          state: "CLOSING",
          canClose: false,
          attemptState: "CLOSING",
          version: 3,
        };
      return state === "PAID"
        ? paid
        : {
            ...waiting,
            state: "CLOSED",
            canClose: false,
            attemptState: "CLOSED",
            version: 4,
          };
    }, waiting);
    click("pay.cancel");
    expect(count("pay_order_close")).toBe(0);
    vi.useFakeTimers();
    await act(async () => click("pay.confirmCancel"));
    expect(count("pay_order_close")).toBe(1);
    expect(screen.getByText(i18n.t("pay.state.CLOSING"))).toBeTruthy();
    await tick(5000);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      screen.getByText(new RegExp(i18n.t(`pay.state.${state}`))),
    ).toBeTruthy();
  },
);

test("切换会员后旧支付响应不能写回或恢复轮询", async () => {
  const submit = delayed<PaySubmitResult>();
  const { client, count } = await mount(() => submit.promise);
  click("pay.product.MOCK");
  act(() => {
    client.setQueryData(serverSessionKey, {
      ...connected,
      session: {
        ...connected.session,
        sessionId: "2",
        user: { ...connected.session.user, id: "5" },
      },
    });
  });
  await screen.findByText(i18n.t("pay.empty"));
  await act(async () => submit.resolve(mock));
  await waitFor(() =>
    expect(client.getQueryData(["pay", "1", 1])).toBeUndefined(),
  );
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.queryByText(initial.subject)).toBeNull();
  expect(count("pay_order_sync")).toBe(0);
});

test("手动同步失败保留确认中，离开页面撤销计时，不隐式取消", async () => {
  const { count, unmount } = await mount(() => {
    throw { code: "backend.network.timeout", params: {}, traceId: "test" };
  }, waiting);
  vi.useFakeTimers();
  await act(async () => click("pay.paid"));
  expect(count("pay_order_sync")).toBe(1);
  expect(screen.getByText(i18n.t("pay.poll"))).toBeTruthy();
  unmount();
  await tick(10000);
  expect(count("pay_order_sync")).toBe(1);
  expect(count("pay_order_close")).toBe(0);
});

test("冲突后详情暂不可用时，先恢复版本，不能按旧版本继续写", async () => {
  let reads = 0;
  const { count } = await mount((command) => {
    if (command === "pay_order_sync") throw conflict;
    if (++reads === 1)
      throw { code: "backend.network.timeout", params: {}, traceId: "test" };
    return { ...paid, state: "REFUNDED", refundId: "7" };
  }, waiting);
  vi.useFakeTimers();
  await act(async () => click("pay.paid"));
  await tick(5000);
  expect(count("pay_order_get")).toBe(3);
  expect(count("pay_order_sync")).toBe(1);
  expect(screen.getByText(i18n.t("pay.state.REFUNDED"))).toBeTruthy();
  await tick(5000);
  expect(count("pay_order_sync")).toBe(1);
});

test("断开连接清除付款码、订单缓存和轮询，旧的已支付响应不落回界面", async () => {
  const sync = delayed<PayOrder>();
  const { client, count } = await mount((cmd) =>
    cmd === "pay_order_submit" ? mock : sync.promise,
  );
  await act(async () => click("pay.product.MOCK"));
  expect(screen.getByRole("img")).toBeTruthy();
  click("pay.paid");
  act(() => {
    client.setQueryData(serverSessionKey, {
      ...connected,
      state: "disconnected",
      session: null,
    });
  });
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  await act(async () => sync.resolve(paid));
  await waitFor(() =>
    expect(client.getQueryData(["pay", "1", 1])).toBeUndefined(),
  );
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.queryByText(/已支付/)).toBeNull();
  expect(count("pay_order_page")).toBe(1);
});

test("取消仍在确认时退出收银台，保留按本人详情重查的入口", async () => {
  const closing = {
    ...waiting,
    version: 3,
    state: "CLOSING",
    canClose: false,
    attemptState: "CLOSING",
  };
  const { count } = await mount(
    (cmd) =>
      cmd === "pay_order_close"
        ? closing
        : { ...closing, state: "CLOSED", attemptState: "CLOSED", version: 4 },
    waiting,
  );
  click("pay.cancel");
  await act(async () => click("pay.confirmCancel"));
  click("kit.close");
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(screen.getByText(/课程报名 · ¥123.45 · 取消确认中/)).toBeTruthy();
  fireEvent.click(
    within(screen.getByRole("status")).getByRole("button", {
      name: i18n.t("pay.details"),
    }),
  );
  await screen.findByText(/课程报名 · ¥123.45 · 订单已关闭/);
  expect(count("pay_order_get")).toBe(2);
  expect(count("pay_order_close")).toBe(1);
});

test.each([
  { sessionId: "1", payOrderId: "01" },
  { sessionId: "1", payOrderId: "9223372036854775808" },
  { sessionId: "2", payOrderId: "1" },
])("拒绝无效或跨会话支付目标 %o", async (state) => {
  const { client, wrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, connected);
  const calls = mockIpc();
  render(
    <MemoryRouter initialEntries={[{ pathname: "/pay", state }]}>
      <PayPage />
    </MemoryRouter>,
    { wrapper },
  );
  expect(await screen.findByText(i18n.t("pay.invalidTarget"))).toBeTruthy();
  expect(calls).not.toHaveBeenCalled();
});
