import { createApp, h, KeepAlive, nextTick, ref } from 'vue';

import { useAccessStore, useUserStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { setupI18n } from '#/locales';
import enAi from '#/locales/langs/en-US/ai.json';
import Home from '#/views/home/index.vue';

const api = vi.hoisted(() => ({
  ask: vi.fn(),
  push: vi.fn(),
  orders: vi.fn(),
  refunds: vi.fn(),
  approvals: vi.fn(),
  customers: vi.fn(),
  messages: vi.fn(),
  realtime: vi.fn(),
  capture: vi.fn(),
  subscribe: vi.fn(),
}));
vi.mock('#/api/trade', () => ({
  getOrderPage: api.orders,
  getRefundPage: api.refunds,
}));
vi.mock('#/api/bpm', () => ({ getTodoPage: api.approvals }));
vi.mock('#/api/crm/customer', () => ({ getCustomerPage: api.customers }));
vi.mock('#/api/system/notification/notice-message', () => ({
  getUnreadNoticeMessageCount: api.messages,
}));
vi.mock('#/services/realtime', () => ({ useRealtime: api.realtime }));
vi.mock('#/services/session/runtime', () => ({ getSession: () => api }));
vi.mock('vue-router', async (original) => ({
  ...(await original<typeof import('vue-router')>()),
  useRouter: () => ({ push: api.push }),
}));

const owner = { token: 'active', generation: 'one' };
const permissions = [
  'ai:chat:query',
  'ai:chat:send',
  'trade:order:query',
  'trade:refund:query',
  'crm:customer:query',
  'crm:receivable:query',
  'bpm:task:todo',
  'member:user:query',
  'system:user:query',
];

beforeEach(() => {
  vi.resetAllMocks();
  api.capture.mockReturnValue(owner);
  api.subscribe.mockReturnValue(vi.fn());
  api.orders.mockResolvedValue({ items: [{}], total: 18 });
  api.refunds.mockResolvedValue({ items: [], total: 0 });
  api.approvals.mockResolvedValue({ items: [{}], total: 23 });
  api.customers.mockResolvedValue({ items: [{}], total: 37 });
  api.messages.mockResolvedValue(6);
});

async function mount(codes = permissions) {
  const visible = ref(true);
  const root = document.createElement('div');
  const app = createApp(() =>
    h(KeepAlive, () => (visible.value ? h(Home) : null)),
  );
  const pinia = createPinia();
  app.use(pinia);
  useAccessStore(pinia).setAccessCodes(codes);
  useUserStore(pinia).setUserInfo({
    userId: '42',
    username: 'lin',
    realName: '渡山',
    avatar: '',
  });
  app.provide('aiChatPanel', ref({ ask: api.ask }));
  await setupI18n(app);
  document.body.append(root);
  app.mount(root);
  onTestFinished(() => {
    app.unmount();
    root.remove();
  });
  const button = (name: string) =>
    [...root.querySelectorAll('button')].find((el) =>
      el.textContent!.includes(name),
    )!;
  await nextTick();
  return { root, button, visible };
}

it('只读各自的总数，保留真实的零，点卡片进入对应页面', async () => {
  const { root, button } = await mount();
  const first = { page: 1, pageSize: 1 };
  const config = expect.objectContaining({ __session: owner });
  expect(api.orders).toHaveBeenCalledWith(
    { ...first, state: 'TO_FULFILL' },
    config,
  );
  expect(api.refunds).toHaveBeenCalledWith(
    { ...first, state: 'REQUESTED' },
    config,
  );
  expect(api.approvals).toHaveBeenCalledWith(first, config);
  expect(api.customers).toHaveBeenCalledWith(
    { ...first, due: 'pending' },
    config,
  );
  await vi.waitFor(() =>
    expect(root.querySelectorAll('.el-statistic')).toHaveLength(5),
  );
  for (const [label, count, path] of [
    [
      '待处理的订单',
      '18',
      {
        path: '/trade/order',
        query: { state: 'TO_FULFILL', pageKey: '/trade/order' },
      },
    ],
    [
      '待审核的退款',
      '0',
      {
        path: '/trade/refund',
        query: { state: 'REQUESTED', pageKey: '/trade/refund' },
      },
    ],
    [
      '待我审批',
      '23',
      {
        path: '/bpm/todo',
        query: { todo: 'all', pageKey: '/bpm/todo' },
      },
    ],
    [
      '待跟进的客户',
      '37',
      {
        path: '/crm/customer',
        query: { due: 'pending', pageKey: '/crm/customer' },
      },
    ],
    [
      '未读站内信',
      '6',
      {
        path: '/my-notice-message',
        query: { readStatus: 'false', pageKey: '/my-notice-message' },
      },
    ],
  ] as const) {
    expect(button(label).querySelector('.el-statistic')!.textContent).toBe(
      count,
    );
    button(label).click();
    expect(api.push).toHaveBeenLastCalledWith(path);
  }
});

it('缺少组合权限时不请求退款和审批，不展示未授权问题', async () => {
  const { root, button } = await mount([
    'ai:chat:query',
    'ai:chat:send',
    'crm:receivable:query',
    'bpm:task:todo',
    'trade:refund:query',
  ]);
  expect(root.textContent).not.toMatch(
    /待审核|待处理的订单|待我审批|待跟进|会员|员工|付了款/,
  );
  for (const load of [api.orders, api.refunds, api.approvals, api.customers])
    expect(load).not.toHaveBeenCalled();
  expect(root.textContent).not.toMatch(/应收款没收|等我审批/);
  expect(button('未读站内信')).toBeDefined();
});

it.each(['ai:chat:query', 'ai:chat:send'])(
  '只有 %s 时不显示首页提问区',
  async (code) => {
    const { root } = await mount([code, 'trade:order:query']);
    expect(root.querySelector('textarea')).toBeNull();
    expect(root.textContent).not.toMatch(/有什么要办的|发送|付了款/);
  },
);

it('实时通知只在共享计数首次加载成功后显示，全部已读和新推送同步更新', async () => {
  const count = ref(6);
  const refreshUnread = vi.fn().mockResolvedValue(undefined);
  api.realtime.mockReturnValue({
    notifications: {
      refreshUnread,
      get unreadCount() {
        return count.value;
      },
    },
  });
  const { button } = await mount([]);
  const card = button('未读');
  await vi.waitFor(() => expect(card.textContent).toContain('6'));
  count.value = 0;
  await nextTick();
  expect(card.textContent).toContain('0');
  count.value = 2;
  await nextTick();
  expect(card.textContent).toContain('2');
  expect(refreshUnread).toHaveBeenCalledOnce();
  expect(api.messages).not.toHaveBeenCalled();
});

it('实时未读数首次查询失败时可重试，不显示初始的零', async () => {
  const refreshUnread = vi
    .fn()
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValue(undefined);
  api.realtime.mockReturnValue({
    notifications: { refreshUnread, unreadCount: 0 },
  });
  const { button } = await mount([]);
  const card = button('未读');
  await vi.waitFor(() => expect(card.textContent).toContain('加载失败'));
  card.click();
  await vi.waitFor(() => expect(card.textContent).toContain('0'));
  expect(refreshUnread).toHaveBeenCalledTimes(2);
  expect(api.messages).not.toHaveBeenCalled();
});

it('无 AI 查询权限时不渲染提问区，员工可查看本人的未读数', async () => {
  const { root, button } = await mount(['system:user:query']);
  expect(root.querySelector('textarea')).toBeNull();
  expect(root.textContent).not.toMatch(/有什么要办的|发送|员工/);
  expect(button('未读站内信')).toBeDefined();
  expect(api.messages).toHaveBeenCalledOnce();
});

it('慢请求与失败互不影响，点击只重试失败项', async () => {
  const slow = Promise.withResolvers<{ total: number }>();
  api.orders.mockReturnValueOnce(slow.promise);
  api.refunds.mockRejectedValueOnce(new Error('offline'));
  const { root, button } = await mount();
  await vi.waitFor(() =>
    expect(button('待审核').textContent).toContain('加载失败'),
  );
  expect(button('待处理的订单').querySelector('.el-skeleton')).not.toBeNull();
  expect(button('待审核').querySelector('.el-statistic')).toBeNull();
  expect(button('待我审批').textContent).toContain('23');
  button('待审核').click();
  await vi.waitFor(() => expect(button('待审核').textContent).toContain('0'));
  expect(api.push).not.toHaveBeenCalled();
  expect(api.refunds).toHaveBeenCalledTimes(2);
  expect(api.approvals).toHaveBeenCalledOnce();
  slow.resolve({ total: 12 });
  await vi.waitFor(() => expect(root.textContent).toContain('12'));
});

it('首次只加载一次，重新激活刷新，旧请求不能覆盖新总数', async () => {
  const old = Promise.withResolvers<number>();
  api.messages.mockReturnValueOnce(old.promise);
  const { button, visible } = await mount([]);
  expect(api.messages).toHaveBeenCalledOnce();
  visible.value = false;
  await nextTick();
  visible.value = true;
  await vi.waitFor(() => expect(button('未读').textContent).toContain('6'));
  old.resolve(99);
  await nextTick();
  await nextTick();
  expect(api.messages).toHaveBeenCalledTimes(2);
  expect(button('未读').textContent).not.toContain('99');
});

it('会话换代时中止请求并移除旧用户的首页', async () => {
  const { root } = await mount();
  const next = { token: 'other', generation: 'two' };
  api.capture.mockReturnValue(next);
  api.subscribe.mock.calls[0][0](next, owner);
  await nextTick();
  expect(api.messages.mock.calls[0][0].aborted).toBe(true);
  expect(root.textContent).toBe('');
});

it('回车发送，忽略空白、输入法确认和 Shift+回车，按钮和示例直接提问', async () => {
  const { root, button } = await mount();
  const input = root.querySelector('textarea')!;
  const enter = (options: KeyboardEventInit) =>
    input.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'Enter',
        bubbles: true,
        cancelable: true,
        ...options,
      }),
    );
  async function fill(text: string) {
    input.value = text;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();
  }
  expect(input.maxLength).toBe(4000);
  await fill('   ');
  expect(button('发送').disabled).toBe(true);
  enter({});
  await fill('  查订单  ');
  expect(enter({ isComposing: true })).toBe(true);
  expect(enter({ shiftKey: true })).toBe(true);
  expect(api.ask).not.toHaveBeenCalled();
  expect(enter({})).toBe(false);
  await nextTick();
  expect(input.value).toBe('  查订单  ');
  expect(api.ask).toHaveBeenCalledExactlyOnceWith(
    '查订单',
    expect.any(Function),
  );
  api.ask.mock.calls[0][1]();
  await nextTick();
  expect(input.value).toBe('');
  await fill('查客户');
  button('发送').click();
  expect(api.ask).toHaveBeenLastCalledWith('查客户', expect.any(Function));
  await fill('另一个问题');
  api.ask.mock.calls[1][1]();
  await nextTick();
  expect(input.value).toBe('另一个问题');
  for (const example of [
    '还有哪些应收款没收？一共多少钱？',
    '有没有等我审批的？',
    '最近注册的会员有哪些？',
    '现在一共有多少名员工？',
  ]) {
    button(example).click();
    expect(api.ask).toHaveBeenLastCalledWith(example, expect.any(Function));
  }
  expect(api.ask).toHaveBeenCalledTimes(6);
});

it('审批示例随待办权限显示，不依赖订单权限', async () => {
  const withoutOrders = await mount(
    permissions.filter((code) => code !== 'trade:order:query'),
  );
  expect(withoutOrders.root.textContent).toContain('有没有等我审批的？');
  const withoutTodos = await mount(
    permissions.filter((code) => code !== 'bpm:task:todo'),
  );
  expect(withoutTodos.root.textContent).not.toContain('有没有等我审批的？');
});

it('只有客户权限时不推荐应收和审批，其他示例仍按各自权限显示', async () => {
  const { root } = await mount(
    permissions.filter((code) => code !== 'crm:receivable:query'),
  );
  expect(root.textContent).not.toMatch(/应收款没收|等我审批/);
  expect(root.textContent).toContain('最近注册的会员有哪些？');
  expect(root.textContent).toContain('现在一共有多少名员工？');
});

it('英文示例明确询问应收款和待我审批的事项', () => {
  expect(enAi.home).toMatchObject({
    approvals: 'Is anything waiting for my approval?',
    receivables: "Which receivables are still unpaid, and what's the total?",
  });
});

it('按本地日期和小时边界问候员工', async () => {
  vi.useFakeTimers({ toFake: ['Date'] });
  onTestFinished(() => vi.useRealTimers());
  vi.setSystemTime(new Date(2026, 11, 23, 4, 59));
  const { root, visible } = await mount([]);
  expect(root.textContent).toContain('星期三');
  expect(root.textContent).toContain('晚上好，渡山');
  for (const [hour, label] of [
    [5, '早上好'],
    [11, '中午好'],
    [13, '下午好'],
    [18, '晚上好'],
  ] as const) {
    visible.value = false;
    await nextTick();
    vi.setSystemTime(new Date(2026, 11, 23, hour));
    visible.value = true;
    await nextTick();
    await nextTick();
    expect(root.textContent).toContain(label + '，渡山');
  }
});
