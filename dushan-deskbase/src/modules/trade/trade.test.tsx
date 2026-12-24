import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { queryWrapper } from "@/core/core.test-support";
import { serverSessionKey } from "@/core/server-session";
import type { ServerSessionStatus } from "@/lib/generated/ServerSessionStatus";
import type { TradeCreateInput } from "@/lib/generated/TradeCreateInput";
import type { TradeOrderDetail } from "@/lib/generated/TradeOrderDetail";
import type { TradeProductDetail } from "@/lib/generated/TradeProductDetail";
import type { TradeRefundInput } from "@/lib/generated/TradeRefundInput";
import { mockIpc } from "@/lib/ipc/ipc.test-support";
import { OrdersPage } from "./orders";
import { ProductsPage } from "./products";
import { TradeReminder } from "./shared";

afterEach(() => localStorage.clear());
function connected(
  id: string,
  member = id,
  serverUrl = "https://example.org",
): ServerSessionStatus {
  return {
    state: "connected",
    session: {
      sessionId: id,
      serverUrl,
      user: {
        id: member,
        nickname: "Test",
        mobile: null,
        avatar: null,
        avatarDataUrl: null,
      },
      connectedAt: "2026-12-22T10:00:00Z",
      lastRefreshedAt: null,
      refreshCount: 0,
      deletionCancelled: false,
    },
    rememberedMobile: null,
    expiredReason: null,
    webviewOrigin: "http://tauri.localhost",
  };
}

const product: TradeProductDetail = {
  id: "101",
  name: "版画",
  image: null,
  categoryName: "海报",
  description: null,
  minPriceFen: 200,
  maxPriceFen: 300,
  inStock: true,
  spuVersion: 3,
  fulfillmentType: "EXPRESS",
  skus: [
    {
      id: "201",
      specs: [{ propertyName: "尺寸", valueName: "S" }],
      priceFen: 200,
      inStock: false,
    },
    {
      id: "202",
      specs: [{ propertyName: "尺寸", valueName: "M" }],
      priceFen: 300,
      inStock: true,
    },
  ],
};
const order: TradeOrderDetail = {
  id: "301",
  payOrderId: "801",
  orderNo: "A1".repeat(16),
  version: 7,
  payVersion: 9,
  amountFen: 600,
  unitPriceFen: 300,
  quantity: 2,
  currency: "CNY",
  productName: "版画",
  specText: "尺寸 / M",
  fulfillmentType: "EXPRESS",
  receiver: { name: "甲", mobile: "0000", fullAddress: "虚构地址" },
  deliveryTarget: null,
  deliveryNote: null,
  createTime: "2026-12-22T10:00:00",
  expiresAt: "2026-12-22T10:15:00",
  state: "WAIT_PAY",
  payState: "OPEN",
  reviewRequired: false,
  refundState: null,
  paidAt: null,
  cancelledAt: null,
  completedAt: null,
  shippedAt: null,
  autoReceiveAt: null,
  carrier: null,
  trackingNo: null,
  refunds: [],
  canPay: true,
  canCancel: true,
  canReceive: false,
  canApplyRefund: false,
};
const timeout = {
  code: "backend.network.timeout",
  params: {},
  traceId: "timeout",
};
function Target() {
  return <p>{JSON.stringify(useLocation().state)}</p>;
}
function open(detail = false, session = connected("1")) {
  const { client, wrapper } = queryWrapper();
  client.setQueryData(serverSessionKey, session);
  render(
    <MemoryRouter
      initialEntries={[
        detail
          ? {
              pathname: "/trade/orders",
              state: { sessionId: "1", id: order.id },
            }
          : "/trade",
      ]}
    >
      <TradeReminder />
      <Link to="/pay">切走</Link>
      <Link to="/trade">逛商城</Link>
      <Routes>
        <Route path="/trade" element={<ProductsPage />} />
        <Route path="/trade/orders" element={<OrdersPage />} />
        <Route path="/pay" element={<Target />} />
      </Routes>
    </MemoryRouter>,
    { wrapper },
  );
  return client;
}
function button(name: string | RegExp) {
  return screen.getByRole("button", { name });
}
function fill(label: RegExp, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}
async function purchase() {
  fireEvent.click(await screen.findByText("查看商品"));
  await screen.findByText("选择规格");
  expect(button(/尺寸 · S/).hasAttribute("disabled")).toBe(true);
  fill(/数量/, "2");
  fill(/收件人/, "甲");
  fill(/联系电话/, "0000");
  fill(/完整收货地址/, "虚构地址");
}
function products(command: string) {
  if (command === "trade_product_page") return { items: [product], total: 1 };
  if (command === "trade_product_get") return product;
  throw Error(command);
}
test("丢失建单回包先按原号查，查询失败仍锁定，查空只重放原确认", async () => {
  const writes: TradeCreateInput[] = [];
  let reads = 0;
  mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") {
      const { input } = args as { input: TradeCreateInput };
      writes.push(input);
      if (writes.length === 1) throw timeout;
      return { ...order, orderNo: input.requestKey };
    }
    if (cmd === "trade_order_page") {
      expect(args).toEqual({
        input: {
          sessionId: "1",
          page: 1,
          pageSize: 1,
          orderNo: writes[0].requestKey,
        },
      });
      if (++reads === 1) throw timeout;
      return { items: [], total: 0 };
    }
    if (cmd === "trade_order_get") return order;
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  const check = await screen.findByText("核对");
  expect(writes).toHaveLength(1);
  expect(writes[0]).toEqual({
    sessionId: "1",
    spuId: "101",
    skuId: "202",
    spuVersion: 3,
    quantity: 2,
    expectedUnitPriceFen: 300,
    requestKey: expect.stringMatching(/^[A-F0-9]{32}$/),
    fulfillmentType: "EXPRESS",
    receiver: order.receiver,
    deliveryTarget: null,
  });
  expect(button("确认下单并付款").hasAttribute("disabled")).toBe(true);
  fireEvent.click(check);
  const retry = await screen.findByText("重发");
  expect(writes).toHaveLength(1);
  fireEvent.click(retry);
  await screen.findByText('{"sessionId":"1","payOrderId":"801"}');
  expect(reads).toBe(3);
  expect(writes).toEqual([writes[0], writes[0]]);
});
test("已生效申请丢回包，从详情认领原申请；驳回后用新的键", async () => {
  const writes: TradeRefundInput[] = [];
  const completed = {
    ...order,
    paidAt: order.createTime,
    state: "COMPLETED",
    payState: "PAID",
    canPay: false,
    canCancel: false,
    canApplyRefund: true,
  };
  mockIpc((cmd, args) => {
    if (cmd === "trade_refund_apply") {
      writes.push((args as { input: TradeRefundInput }).input);
      throw timeout;
    }
    if (cmd !== "trade_order_get") throw Error(cmd);
    if (!writes.length) return completed;
    const refused = writes.length === 1;
    const current = writes[writes.length - 1];
    return {
      ...completed,
      version: 9,
      canApplyRefund: refused,
      refunds: [
        {
          id: "5",
          bizRefundNo: current.applyKey,
          state: refused ? "REJECTED" : "REQUESTED",
          reason: current.reason,
          amountFen: 600,
          createTime: order.createTime,
          reviewedAt: refused ? order.createTime : null,
          reviewNote: refused ? "未退回" : null,
          payRefundState: null,
          refundedAt: null,
        },
      ],
    };
  });
  open(true);
  await screen.findByText("已完成");
  for (const reason of ["申请全退", "已经退回"]) {
    fireEvent.click(button("申请退款"));
    fill(/退款原因/, reason);
    fireEvent.click(button("提交申请"));
    await screen.findByText(
      reason === "申请全退" ? /驳回理由 · 未退回/ : "退款待审核",
    );
  }
  expect(writes).toHaveLength(2);
  expect(writes[0]).toMatchObject({
    version: 7,
    orderId: "301",
    reason: "申请全退",
    applyKey: expect.stringMatching(/^[A-F0-9]{32}$/),
  });
  expect(writes[1].version).toBe(9);
  expect(writes[1].applyKey).not.toBe(writes[0].applyKey);
});
test("到账未派发不显示付款和收货；刷新按服务端开关和时间显示", async () => {
  let data = { ...order, payState: "PAID", canPay: false, canCancel: false };
  mockIpc((cmd) => {
    if (cmd === "trade_order_get") return data;
    throw Error(cmd);
  });
  open(true);
  await screen.findByText("付款确认中");
  for (const name of ["去付款", "取消订单", "确认收货", "申请退款"])
    expect(screen.queryByRole("button", { name })).toBeNull();
  data = {
    ...data,
    state: "SHIPPED",
    paidAt: order.createTime,
    canReceive: true,
    autoReceiveAt: "2028-03-15T12:00:00",
  };
  fireEvent.click(button("刷新"));
  await screen.findByText(/2028.*自动确认收货/);
  expect(button("确认收货")).toBeTruthy();
});
test("换号时销毁地址并忽略迟到的下单响应", async () => {
  let resolve!: (result: TradeOrderDetail) => void;
  const late = new Promise<TradeOrderDetail>((done) => {
    resolve = done;
  });
  const calls = mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") return late;
    if (
      cmd === "trade_product_page" &&
      (args as { input: { sessionId: string } }).input.sessionId === "2"
    )
      return { items: [], total: 0 };
    return products(cmd);
  });
  const client = open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await waitFor(() =>
    expect(calls.mock.calls.some(([cmd]) => cmd === "trade_order_create")).toBe(
      true,
    ),
  );
  act(() => {
    client.setQueryData(serverSessionKey, connected("2"));
  });
  await screen.findByText("暂无可售商品");
  await act(async () => resolve(order));
  expect(screen.queryByDisplayValue("虚构地址")).toBeNull();
  expect(screen.queryByText("查看原单")).toBeNull();
  expect(calls.mock.calls.some(([cmd]) => cmd === "trade_order_get")).toBe(
    false,
  );
});

test("原号已有交易时不重复创建，重新读取详情后只打开仍可付的订单", async () => {
  let original = "";
  const calls = mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") {
      original = (args as { input: TradeCreateInput }).input.requestKey;
      throw timeout;
    }
    if (cmd === "trade_order_page") {
      expect((args as { input: { orderNo: string } }).input.orderNo).toBe(
        original,
      );
      return { items: [{ ...order, orderNo: original }], total: 1 };
    }
    if (cmd === "trade_order_get")
      return {
        ...order,
        orderNo: original,
        payState: "PAID",
        canCancel: false,
        canPay: false,
      };
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await screen.findByText("付款确认中");
  expect(
    calls.mock.calls.filter(([cmd]) => cmd === "trade_order_create"),
  ).toHaveLength(1);
  expect(screen.queryByText(/payOrderId/)).toBeNull();
});

test("数量草稿非法或失焦时不能沿用旧数量，下单值与当前合计一致", async () => {
  const writes: TradeCreateInput[] = [];
  mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") {
      writes.push((args as { input: TradeCreateInput }).input);
      return order;
    }
    if (cmd === "trade_order_get") return order;
    return products(cmd);
  });
  open();
  await purchase();
  const submit = button("确认下单并付款");
  const input = screen.getByLabelText<HTMLInputElement>(/数量/);
  fill(/数量/, "7");
  expect(screen.getByText("¥21.00")).toBeTruthy();
  for (const draft of [
    "２",
    "1.",
    "2.5",
    "1e1",
    "0x10",
    "-1",
    " 2",
    "",
    "0",
    "100",
  ]) {
    fill(/数量/, draft);
    expect(submit.hasAttribute("disabled")).toBe(true);
    expect(screen.getByText("—")).toBeTruthy();
    expect(screen.getByText(/请输入.*1.*99.*整数/)).toBeTruthy();
    fireEvent.blur(input);
    expect(input.value).toBe(draft);
    fireEvent.click(submit);
  }
  expect(writes).toHaveLength(0);
  fill(/数量/, "99");
  expect(screen.getByText("¥297.00")).toBeTruthy();
  expect(submit.hasAttribute("disabled")).toBe(false);
  fireEvent.click(submit);
  await screen.findByText(/payOrderId/);
  expect(writes.map((w) => w.quantity)).toEqual([99]);
});

test.each(["履约", "复核", "错误", "离页"])(
  "待付款 OPEN 每五秒刷新，%s 后停止",
  async (end) => {
    let reads = 0;
    mockIpc((cmd) => {
      if (cmd !== "trade_order_get") throw Error(cmd);
      if (++reads === 1) return order;
      if (end === "错误") throw timeout;
      return {
        ...order,
        state: end === "履约" ? "TO_FULFILL" : "WAIT_PAY",
        payState: "PAID",
        reviewRequired: end === "复核",
        canPay: false,
        canCancel: false,
      };
    });
    vi.useFakeTimers();
    const tick = async (ms: number) => {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(ms);
      });
    };
    try {
      open(true);
      await tick(4999);
      expect(button("去付款")).toBeTruthy();
      expect(reads).toBe(1);
      await tick(20);
      expect(reads).toBe(2);
      if (end === "离页") {
        expect(screen.getByText("付款确认中")).toBeTruthy();
        fireEvent.click(screen.getByText("切走"));
      }
      if (end === "履约") expect(screen.getByText("待履约")).toBeTruthy();
      if (end === "复核") expect(screen.getByText("等待付款复核")).toBeTruthy();
      expect(screen.queryByRole("button", { name: "去付款" })).toBeNull();
      await tick(11000);
      expect(reads).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  },
);

test.each(["返回列表", "离页后按原号查到"])(
  "%s，建单后只提示原单，本人看过才清除",
  async (mode) => {
    let finish!: () => void;
    const hold = new Promise<void>((resolve) => {
      finish = resolve;
    });
    let key = "";
    let reads = 0;
    mockIpc(async (cmd, args) => {
      if (cmd === "trade_order_create") {
        key = (args as { input: TradeCreateInput }).input.requestKey;
        await hold;
        if (mode === "离页后按原号查到") throw timeout;
        return { ...order, orderNo: key };
      }
      if (cmd === "trade_order_page")
        return { items: [{ ...order, orderNo: key }], total: 1 };
      if (cmd === "trade_order_get") {
        expect(args).toEqual({ input: { sessionId: "1", id: order.id } });
        reads++;
        return order;
      }
      return products(cmd);
    });
    const client = open();
    await purchase();
    fireEvent.click(button("确认下单并付款"));
    await waitFor(() => expect(key).not.toBe(""));
    if (mode === "返回列表") fireEvent.click(button("商品"));
    else fireEvent.click(screen.getByText("切走"));
    await act(async () => finish());
    await waitFor(() => expect(client.isMutating()).toBe(0));
    if (mode !== "返回列表") {
      expect(screen.getByText("null")).toBeTruthy();
      fireEvent.click(screen.getByText("逛商城"));
    }
    await screen.findByText("查看商品");
    expect(reads).toBe(0);
    expect(
      JSON.stringify(client.getQueriesData({ queryKey: ["trade"] })),
    ).not.toContain("虚构地址");
    fireEvent.click(await screen.findByText("查看原单"));
    await screen.findByText("待付款");
    expect(reads).toBe(1);
    fireEvent.click(screen.getByText("逛商城"));
    await screen.findByText("查看商品");
    expect(screen.queryByText("查看原单")).toBeNull();
  },
);

test("申请退款被资金复核明确拒绝，刷新原单并释放申请锁", async () => {
  let rejected = false;
  mockIpc((cmd) => {
    if (cmd === "trade_refund_apply") {
      rejected = true;
      throw {
        code: "backend.server.error",
        params: { serverCode: "1008004001" },
        traceId: "test",
      };
    }
    if (cmd !== "trade_order_get") throw Error(cmd);
    return {
      ...order,
      state: "COMPLETED",
      payState: "PAID",
      canPay: false,
      canCancel: false,
      canApplyRefund: !rejected,
      reviewRequired: rejected,
    };
  });
  open(true);
  fireEvent.click(await screen.findByText("申请退款"));
  fill(/退款原因/, "整单已退回");
  fireEvent.click(button("提交申请"));
  await screen.findByText(/资金记录待复核/);
  expect(screen.queryByText("核对")).toBeNull();
  await screen.findByText("等待付款复核");
  expect(screen.queryByText("申请退款")).toBeNull();
});

test("已发货单退款中保留自动收货时间字段，但不承诺自动收货", async () => {
  mockIpc((cmd) => {
    if (cmd !== "trade_order_get") throw Error(cmd);
    return {
      ...order,
      state: "SHIPPED",
      payState: "PAID",
      canPay: false,
      canCancel: false,
      autoReceiveAt: "2028-03-15T12:00:00",
      refundState: "REQUESTED",
    };
  });
  open(true);
  await screen.findByText("退款待审核");
  expect(screen.queryByText(/自动确认收货/)).toBeNull();
});

function savedNumbers() {
  return Array.from({ length: localStorage.length }, (_, i) => {
    const key = localStorage.key(i);
    if (key === null) throw Error("missing key");
    return [key, localStorage.getItem(key)];
  })
    .flat()
    .join(" ");
}

const empty = { items: [], total: 0 };
const serverError = (serverCode: string) => ({
  code: "backend.server.error",
  params: { serverCode },
  traceId: "test",
});

test("先存原号再发出，换服务器或会员不可见，重登查到原单只提示", async () => {
  let key = "";
  let before = "";
  const sessions: string[] = [];
  mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") {
      key = (args as { input: TradeCreateInput }).input.requestKey;
      before = savedNumbers();
      throw timeout;
    }
    if (cmd === "trade_order_page") {
      const { input } = args as {
        input: { sessionId: string; orderNo: string };
      };
      sessions.push(input.sessionId);
      if (input.sessionId === "1") throw timeout;
      return { items: [{ ...order, orderNo: input.orderNo }], total: 1 };
    }
    if (cmd === "trade_order_get") return order;
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await waitFor(() => expect(sessions).toEqual(["1"]));
  expect(before).toContain(key);
  expect(before.replace(key, "")).not.toMatch(
    /虚构地址|版画|甲|:0000 |skuId|quantity|sessionId|example.org/,
  );
  for (const other of [
    connected("2"),
    connected("3", "1", "https://other.example"),
  ]) {
    cleanup();
    open(false, other);
    await screen.findByText("查看商品");
    expect(screen.queryByText(/上次提交|待核对/)).toBeNull();
    expect(savedNumbers()).toBe(before);
  }
  cleanup();
  open(false, connected("4", "1"));
  fireEvent.click(await screen.findByText("查看原单"));
  await screen.findByText("待付款");
  expect(sessions).toEqual(["1", "4"]);
  expect(savedNumbers()).not.toContain(key);
});

test("重启只剩编号，查空不重发，确认清除后才移除", async () => {
  let writes = 0;
  mockIpc((cmd) => {
    if (cmd === "trade_order_create") {
      writes++;
      throw timeout;
    }
    if (cmd === "trade_order_page") return empty;
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await screen.findByText("核对");
  cleanup();
  open(false, connected("2", "1"));
  await screen.findByText("上次提交未查到结果");
  expect(screen.queryByText("重发")).toBeNull();
  fireEvent.click(button("清除记录"));
  expect(localStorage.length).toBe(1);
  fireEvent.click(button("确认清除"));
  await waitFor(() => expect(localStorage.length).toBe(0));
  expect(writes).toBe(1);
});

test("同规格提示并拦截，暂放后其他规格独立下单，核对只读", async () => {
  const skus = [
    ...product.skus,
    {
      ...product.skus[1],
      id: "203",
      specs: [{ propertyName: "尺寸", valueName: "L" }],
    },
  ];
  const writes: TradeCreateInput[] = [];
  mockIpc((cmd, args) => {
    if (cmd === "trade_product_get") return { ...product, skus };
    if (cmd === "trade_order_create") {
      writes.push((args as { input: TradeCreateInput }).input);
      throw timeout;
    }
    if (cmd === "trade_order_page") return empty;
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await screen.findByText(/该规格有一笔未核对的订单/);
  expect(screen.getByText(/版画.*尺寸 · M.*¥6\.00/)).toBeTruthy();
  fireEvent.click(button("先放一放"));
  expect(button("确认下单并付款").hasAttribute("disabled")).toBe(true);
  fireEvent.click(button(/尺寸 · L/));
  expect(button("确认下单并付款").hasAttribute("disabled")).toBe(false);
  fireEvent.click(button("确认下单并付款"));
  await waitFor(() =>
    expect(writes.map((i) => i.skuId)).toEqual(["202", "203"]),
  );
  expect(localStorage.length).toBe(2);
  fireEvent.click(button(/尺寸 · M/));
  fireEvent.click(button("继续核对"));
  fireEvent.click(button("核对"));
  await screen.findByText("重发");
  expect(writes).toHaveLength(2);
});

test("重发被明确拒绝仍核对并保留原号，晚到的首次成功可找回", async () => {
  let reads = 0;
  const writes: TradeCreateInput[] = [];
  mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") {
      writes.push((args as { input: TradeCreateInput }).input);
      if (writes.length === 1) throw timeout;
      throw serverError("1008002001");
    }
    if (cmd === "trade_order_page") {
      if (++reads < 5) return empty;
      return { items: [{ ...order, orderNo: writes[0].requestKey }], total: 1 };
    }
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  fireEvent.click(await screen.findByText("核对"));
  fireEvent.click(await screen.findByText("重发"));
  await waitFor(() => expect(reads).toBe(4));
  expect(writes).toEqual([writes[0], writes[0]]);
  expect(savedNumbers()).toContain(writes[0].requestKey);
  expect(screen.queryByText("重发")).toBeNull();
  fireEvent.click(button("核对"));
  await screen.findByText("查看原单");
  expect(localStorage.length).toBe(0);
});

test("待核对退款只在所属订单可操作，换会话仅凭两个编号核实", async () => {
  let applyKey = "";
  const reads: string[] = [];
  const done = {
    ...order,
    state: "COMPLETED",
    payState: "PAID",
    canPay: false,
    canCancel: false,
    canApplyRefund: true,
  };
  mockIpc((cmd, args) => {
    if (cmd === "trade_refund_apply") {
      applyKey = (args as { input: TradeRefundInput }).input.applyKey;
      throw timeout;
    }
    if (cmd === "trade_order_page")
      return {
        items: [{ ...done, id: "302", productName: "另一单" }],
        total: 1,
      };
    if (cmd === "trade_order_get") {
      const { id, sessionId } = (
        args as { input: { id: string; sessionId: string } }
      ).input;
      reads.push(`${sessionId}-${id}`);
      if (sessionId === "2")
        return { ...done, refunds: [{ bizRefundNo: applyKey }] };
      return { ...done, id };
    }
    return products(cmd);
  });
  open(true);
  fireEvent.click(await screen.findByText("申请退款"));
  fill(/退款原因/, "不应保存的理由");
  fireEvent.click(button("提交申请"));
  await screen.findByText("核对");
  expect(savedNumbers()).toContain("301");
  expect(applyKey).toMatch(/^[0-9A-F]{32}$/);
  expect(savedNumbers()).toContain(applyKey);
  expect(savedNumbers()).not.toMatch(/不应保存|版画|reason|虚构地址/);
  fireEvent.click(button("我的订单"));
  await screen.findByText("另一单");
  expect(screen.getByText("查看所属订单")).toBeTruthy();
  expect(screen.queryByText("核对")).toBeNull();
  fireEvent.click(button("订单详情"));
  await screen.findByText("已完成");
  expect(button("申请退款").hasAttribute("disabled")).toBe(false);
  expect(screen.queryByText("核对")).toBeNull();
  cleanup();
  open(false, connected("2", "1"));
  await screen.findByText("已找到退款申请");
  expect(reads).toContain("2-301");
  expect(localStorage.length).toBe(0);
});

test.each([
  serverError("502"),
  serverError("1006005003"),
  serverError("1008004000"),
  { code: "backend.auth.permission_denied", params: {}, traceId: "test" },
  { code: "backend.server.rate_limited", params: {}, traceId: "test" },
  { code: "app.input.invalid", params: { path: "quantity" }, traceId: "test" },
])("初次明确拒绝不核对，释放原号 %j", async (error) => {
  let reads = 0;
  mockIpc((cmd) => {
    if (cmd === "trade_order_create") throw error;
    if (cmd === "trade_order_page") {
      reads++;
      return empty;
    }
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await screen.findByRole("alert");
  expect(reads).toBe(0);
  expect(localStorage.length).toBe(0);
  expect(button("确认下单并付款").hasAttribute("disabled")).toBe(false);
});

test.each([
  serverError("903"),
  serverError("1008001003"),
  { ...timeout, code: "backend.server.error" },
  { ...timeout, code: "backend.protocol.invalid" },
])("网关、未知提交与协议错误保留原号 %j", async (error) => {
  mockIpc((cmd) => {
    if (cmd === "trade_order_create") throw error;
    if (cmd === "trade_order_page") return empty;
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  await screen.findByText("核对");
  expect(localStorage.length).toBe(1);
  expect(screen.queryByText("重发")).toBeNull();
});

test("核对查空后首单到账，重发前再查一次，只打开原单入口", async () => {
  let reads = 0;
  let writes = 0;
  mockIpc((cmd, args) => {
    if (cmd === "trade_order_create") {
      writes++;
      throw timeout;
    }
    if (cmd === "trade_order_page") {
      const { orderNo } = (args as { input: { orderNo: string } }).input;
      if (++reads < 3) return empty;
      return { items: [{ ...order, orderNo }], total: 1 };
    }
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  fireEvent.click(await screen.findByText("核对"));
  fireEvent.click(await screen.findByText("重发"));
  await screen.findByText("查看原单");
  expect(writes).toBe(1);
  expect(localStorage.length).toBe(0);
});

test("核对返回矛盾分页不能按查空处理，不能重发或清除", async () => {
  mockIpc((cmd) => {
    if (cmd === "trade_order_create") throw timeout;
    if (cmd === "trade_order_page") return { items: [], total: 1 };
    return products(cmd);
  });
  open();
  await purchase();
  fireEvent.click(button("确认下单并付款"));
  fireEvent.click(await screen.findByText("核对"));
  await screen.findByText(/服务器返回的数据格式异常/);
  expect(localStorage.length).toBe(1);
  expect(screen.queryByText("重发")).toBeNull();
  expect(screen.queryByText("清除记录")).toBeNull();
});

test("无法在本机保存编号时不发出建单请求", async () => {
  const calls = mockIpc(products);
  open();
  await purchase();
  vi.stubGlobal("localStorage", {
    setItem() {
      throw new DOMException("Storage full", "QuotaExceededError");
    },
  });
  try {
    fireEvent.click(button("确认下单并付款"));
    await screen.findByText(/无法读写本机待核对编号/);
  } finally {
    vi.unstubAllGlobals();
  }
  expect(calls.mock.calls.some(([cmd]) => cmd === "trade_order_create")).toBe(
    false,
  );
});

test("读取待核对编号失败不影响已有订单的付款和取消", async () => {
  vi.stubGlobal("localStorage", {
    get length() {
      throw new DOMException("Disabled", "SecurityError");
    },
  });
  try {
    mockIpc((cmd) => {
      if (cmd === "trade_order_get") return order;
      throw Error(cmd);
    });
    open(true);
    await screen.findByText(/无法读写本机待核对编号/);
    await screen.findByText("待付款");
    expect(button("去付款").hasAttribute("disabled")).toBe(false);
    expect(button("取消订单").hasAttribute("disabled")).toBe(false);
  } finally {
    vi.unstubAllGlobals();
  }
});
