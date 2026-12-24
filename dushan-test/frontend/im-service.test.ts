import type { Item, ServiceHistory, Serving } from '#/api/im/service';

import { createApp, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { expect, it, onTestFinished, vi } from 'vitest';

import { BusinessError } from '#/api/business-error';
import { SocketConnection } from '#/services/websocket/connection';
import ImServicePage from '#/views/im/service/index.vue';
import { mergeItems, useService } from '#/views/im/service/use-service';

const api = vi.hoisted(() => ({
  agents: vi.fn(),
  duty: vi.fn(),
  transition: vi.fn(),
  workbench: vi.fn(),
  reply: vi.fn(),
  serviceResult: vi.fn(),
}));
const getHistory = vi.hoisted(() => vi.fn());
vi.mock('#/api/request', () => ({ requestClient: { get: getHistory } }));
vi.mock('#/api/im/service', async (original) => ({
  ...(await original<typeof import('#/api/im/service')>()),
  ...api,
}));
vi.mock('#/locales', () => ({
  $t: (key: string, params: { number: string }) =>
    key === 'page.im.service.queue' ? `排队号 ${params.number}` : key,
}));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('#/services/realtime', () => ({
  readRealtimeConfig: () => ({ enabled: true, url: 'ws://localhost/ws' }),
}));
vi.mock('#/services/realtime-ports', () => ({ getWebSocketTicket: vi.fn() }));
vi.mock('vue-router', async (original) => ({
  ...(await original<typeof import('vue-router')>()),
  onBeforeRouteLeave: vi.fn(),
}));
let socket: {
  connect: () => Promise<void>;
  disconnect: () => void;
  state: { value: SocketConnection['status'] };
};
const listeners = new Map<string, (frame: { payload: unknown }) => void>();
vi.mock('#/services/websocket/connection', async () => {
  const { ref } = await import('vue');
  return {
    defaultSocketPolicy: {},
    classifySocketClose: vi.fn(),
    SocketConnection: class {
      connected!: () => Promise<void>;
      state = ref<SocketConnection['status']>('idle');
      get status() {
        return this.state.value;
      }
      constructor() {
        socket = {
          connect: () => this.connect(),
          disconnect: () => this.disconnect(),
          state: this.state,
        };
      }
      async connect() {
        this.state.value = 'open';
        await this.connected();
      }
      disconnect() {
        this.state.value = 'idle';
      }
      dispose() {
        this.disconnect();
      }
      on(type: string, callback: (frame: { payload: unknown }) => void) {
        listeners.set(type, callback);
      }
      onConnected(ready: () => Promise<void>) {
        this.connected = ready;
      }
    },
  };
});

const row: Serving = {
  conversationId: '12',
  memberNickname: '渡山',
  queueNo: '21',
  version: 2,
  roundNo: 1,
  state: 'serving',
  startKind: 'claim',
  lastSeq: '2',
};
const line: Item = {
  createdAt: '2026-01-01T00:00:00Z',
  eventType: 'claim',
  kind: 'system',
  fromName: null,
  toName: '渡山客服',
  id: '7',
  roundNo: 1,
  seq: '1',
};
const text: Item = {
  createdAt: '2026-01-01T00:00:01Z',
  senderDomain: 'member',
  senderName: null,
  id: '8',
  seq: '2',
  kind: 'text',
  text: '留言',
};
const history: ServiceHistory = {
  version: 2,
  lastSeq: '2',
  items: [line, text],
};
const board = {
  accepting: true,
  leaseVersion: 1,
  waiting: { items: [], total: 0 },
  serving: { items: [row], total: 1 },
};

async function mount() {
  vi.resetAllMocks();
  listeners.clear();
  api.serviceResult.mockResolvedValue(null);
  api.duty.mockResolvedValue(board);
  api.workbench.mockResolvedValue(board);
  getHistory.mockResolvedValue(history);
  const pinia = createPinia();
  setActivePinia(pinia);
  const store = useAccessStore(pinia);
  store.setAccessCodes(['im:service:serve']);
  let desk!: ReturnType<typeof useService>;
  const app = createApp({
    setup() {
      desk = useService();
      return () => null;
    },
  });
  app.use(pinia);
  app.mount(document.createElement('div'));
  onTestFinished(() => app.unmount());
  await vi.waitFor(() => expect(desk.board.value).toBeDefined());
  desk.select(row);
  await vi.waitFor(() => expect(desk.items.value).toEqual(history.items));
  desk.draft.value = '处理中';
  return { desk, store };
}

it('系统线和文字共享连续序号，重复页须核对种类与 ID，缺项不能推进水位', () => {
  expect(mergeItems([text], [line, text], true, '2')).toEqual([line, text]);
  expect(mergeItems([line], [line, text], false, '2')).toEqual([line, text]);
  expect(() => mergeItems([line], [{ ...text, seq: '1' }], false, '2')).toThrow(
    'IM_SEQUENCE',
  );
  expect(() => mergeItems([], [line], false, '2')).toThrow('IM_GAP');
  expect(() => mergeItems([line], [{ ...text, seq: '3' }], false, '3')).toThrow(
    'IM_SEQUENCE',
  );
  const high = '9007199254740993';
  expect(
    mergeItems(
      [],
      [
        { ...line, seq: '9007199254740992' },
        { ...text, seq: high },
      ],
      false,
      high,
    ),
  ).toHaveLength(2);
});

it('撤权清屏并丢弃没有响应取消的在途历史', async () => {
  const { desk, store } = await mount();
  let finish!: (page: ServiceHistory) => void;
  getHistory.mockReturnValueOnce(
    new Promise<ServiceHistory>((resolve) => {
      finish = resolve;
    }),
  );
  const old = desk.sync();
  store.setAccessCodes([]);
  expect(desk.items.value).toEqual([]);
  expect(desk.draft.value).toBe('');
  finish(history);
  await old;
  expect(desk.current.value).toBeUndefined();
  expect(desk.items.value).toEqual([]);
  expect(desk.connected.value).toBe(false);
});

it('锁屏清草稿，解锁后只从新快照恢复本人接待', async () => {
  const { desk, store } = await mount();
  store.lockScreen('lock');
  expect(desk.items.value).toEqual([]);
  expect(desk.draft.value).toBe('');
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [], total: 0 },
  });
  store.unlockScreen();
  await vi.waitFor(() => expect(desk.board.value?.serving.total).toBe(0));
  expect(desk.items.value).toEqual([]);
  expect(desk.current.value).toBeUndefined();
});

function mountPage() {
  const pinia = createPinia();
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes(['im:service:serve']);
  const app = createApp(ImServicePage);
  app.use(pinia);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return host;
}

it('断网等待时显示离线，网络恢复后显示正在连接', async () => {
  vi.resetAllMocks();
  api.workbench.mockResolvedValue(board);
  const network = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
  const start = vi
    .spyOn(SocketConnection.prototype, 'connect')
    .mockResolvedValueOnce(undefined);
  onTestFinished(() => {
    network.mockRestore();
    start.mockRestore();
  });
  const host = mountPage();
  const tag = () => host.querySelector('header .el-tag')?.textContent;
  expect(tag()).toBe('page.im.offline');
  network.mockReturnValue(true);
  window.dispatchEvent(new Event('online'));
  socket.state.value = 'ticket';
  await nextTick();
  expect(tag()).toBe('page.im.connecting');
  await socket.connect();
  expect(tag()).toBe('page.im.online');
  network.mockReturnValue(false);
  window.dispatchEvent(new Event('offline'));
  socket.state.value = 'idle';
  await nextTick();
  expect(tag()).toBe('page.im.offline');
  network.mockReturnValue(true);
  window.dispatchEvent(new Event('online'));
  socket.state.value = 'connecting';
  await nextTick();
  expect(tag()).toBe('page.im.connecting');
});

it('首次取票和握手不报断开，接待中断和重连如实显示', async () => {
  vi.resetAllMocks();
  api.workbench.mockResolvedValue(board);
  const start = vi
    .spyOn(SocketConnection.prototype, 'connect')
    .mockResolvedValueOnce(undefined);
  onTestFinished(() => start.mockRestore());
  const host = mountPage();
  const tag = () => host.querySelector('header .el-tag');
  for (const status of ['idle', 'ticket', 'connecting'] as const) {
    socket.state.value = status;
    await nextTick();
    expect(tag()?.textContent).toBe('page.im.connecting');
    expect(tag()?.classList.contains('el-tag--info')).toBe(true);
  }
  socket.state.value = 'backoff';
  await nextTick();
  expect(tag()?.textContent).toBe('page.im.disconnected');
  await socket.connect();
  expect(tag()?.textContent).toBe('page.im.online');
  expect(tag()?.classList.contains('el-tag--success')).toBe(true);
  for (const status of ['idle', 'ticket', 'connecting', 'exhausted'] as const) {
    socket.state.value = status;
    await nextTick();
    expect(tag()?.textContent).toBe('page.im.disconnected');
    expect(tag()?.classList.contains('el-tag--danger')).toBe(true);
  }
});

it('接待同名会员按本轮排队号区分，重名解除后恢复昵称', async () => {
  vi.resetAllMocks();
  const other = { ...row, conversationId: '13', queueNo: '22' };
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [row, other], total: 2 },
  });
  getHistory.mockResolvedValue(history);
  const host = mountPage();
  const buttons = () =>
    host.querySelectorAll<HTMLButtonElement>('aside button[aria-pressed]');
  await vi.waitFor(() => expect(buttons()).toHaveLength(2));
  expect(buttons()[0]!.textContent).toContain('渡山 · 排队号 21');
  expect(buttons()[1]!.textContent).toContain('渡山 · 排队号 22');
  buttons()[0]!.click();
  const title = () => host.querySelector('main h2')?.textContent;
  await vi.waitFor(() =>
    expect(title()).toBe('渡山 · 排队号 21 · page.im.service.round'),
  );
  api.workbench.mockResolvedValue(board);
  listeners.get('im-service-refresh')?.({ payload: {} });
  await vi.waitFor(() => expect(title()).toBe('渡山 · page.im.service.round'));
  expect(buttons()[0]!.textContent).not.toContain('排队号');
});

it('队列、接待和标题展示昵称，刷新昵称不清空草稿或展示会话编号', async () => {
  vi.resetAllMocks();
  const active = { ...row, conversationId: '790865011635163136' };
  const waiting = {
    conversationId: '790865011635163137',
    memberNickname: null,
    queueNo: '3',
    queuedAt: line.createdAt,
  };
  const value = {
    ...board,
    waiting: { items: [waiting], total: 1 },
    serving: { items: [active], total: 1 },
  };
  api.workbench.mockResolvedValue(value);
  getHistory.mockResolvedValue(history);
  const host = mountPage();
  await vi.waitFor(() => expect(host.textContent).toMatch(/渡山(?!客服)/));
  const list = host.querySelector('aside')!;
  expect(list.textContent).toContain('page.im.service.noNickname');
  expect(list.textContent).toContain('排队号 3 · page.im.service.minutes');
  list.querySelector<HTMLButtonElement>('button[aria-pressed]')!.click();
  const title = () => host.querySelector('main h2')?.textContent;
  await vi.waitFor(() => expect(title()).toBe('渡山 · page.im.service.round'));
  const input = host.querySelector('textarea')!;
  input.value = '草稿';
  input.dispatchEvent(new Event('input'));
  api.workbench.mockResolvedValue({
    ...value,
    serving: { items: [{ ...active, memberNickname: null }], total: 1 },
  });
  listeners.get('im-service-refresh')?.({ payload: {} });
  await vi.waitFor(() =>
    expect(title()).toBe(
      'page.im.service.noNickname · 排队号 21 · page.im.service.round',
    ),
  );
  expect(list.textContent).toContain('page.im.service.noNickname · 排队号 21');
  expect(host.querySelector('textarea')?.value).toBe('草稿');
  expect(host.textContent).not.toContain(active.conversationId);
  expect(host.textContent).not.toContain(waiting.conversationId);
});

it('下线确认绑定开窗时的代次，换班后只提交旧代次并要求重新确认', async () => {
  vi.resetAllMocks();
  listeners.clear();
  const original = {
    ...board,
    activeCount: 0,
    assignmentMode: 'claim',
    maxConcurrentPerAgent: 1,
    leaseVersion: 10,
    serving: { items: [], total: 0 },
  };
  api.duty.mockResolvedValue(original);
  api.workbench.mockResolvedValue(original);
  const host = mountPage();
  const button = (key: string) =>
    [...document.querySelectorAll('button')].find(
      (b) => b.textContent.trim() === 'page.im.service.' + key,
    );
  await vi.waitFor(() => expect(button('offline')).toBeDefined());
  button('offline')!.click();
  await vi.waitFor(() => expect(button('confirmOffline')).toBeDefined());
  api.workbench.mockResolvedValue({
    ...original,
    leaseVersion: 11,
    waiting: {
      total: 1,
      items: [
        {
          conversationId: '13',
          memberNickname: null,
          version: 1,
          queueNo: '27',
          queuedAt: line.createdAt,
        },
      ],
    },
  });
  listeners.get('im-service-refresh')?.({ payload: {} });
  await vi.waitFor(() => expect(button('take')).toBeDefined());
  api.duty.mockClear().mockRejectedValueOnce(business(1_005_003_003));
  button('confirmOffline')!.click();
  await vi.waitFor(() => expect(api.duty).toHaveBeenCalledTimes(1));
  expect(api.duty).toHaveBeenCalledWith('offline', 10, expect.anything());
  await vi.waitFor(() =>
    expect(host.textContent).toContain('page.im.service.shiftChanged'),
  );
  expect(button('take')!.disabled).toBe(false);
  expect(api.duty).toHaveBeenCalledTimes(1);
  await vi.waitFor(() => expect(button('confirmOffline')).toBeUndefined());
  button('offline')!.click();
  await vi.waitFor(() => expect(button('confirmOffline')).toBeDefined());
  api.workbench.mockResolvedValue({
    ...original,
    leaseVersion: 11,
    accepting: false,
  });
  button('confirmOffline')!.click();
  await vi.waitFor(() => expect(button('online')).toBeDefined());
  expect(api.duty).toHaveBeenLastCalledWith('offline', 11, expect.anything());
  expect(api.duty).toHaveBeenCalledTimes(2);
});

it('结果未知时不重发，一次空回执仍阻止重复操作', async () => {
  const { desk } = await mount();
  api.reply.mockRejectedValueOnce(new Error('timeout'));
  await desk.act('message', row);
  const [first] = desk.pending.value.values();
  const request = first.request;
  api.serviceResult.mockResolvedValueOnce(null);
  await desk.check();
  expect(desk.pending.value.get(request.requestId)?.request).toEqual(request);
  expect(desk.isPending('message', row)).toBe(true);
  await desk.act('message', row);
  expect(api.reply).toHaveBeenCalledTimes(1);
  api.serviceResult.mockResolvedValueOnce({ ...request, seq: '2' });
  await desk.check();
  expect(desk.pending.value.size).toBe(0);
  expect(desk.draft.value).toBe('');
});

it('翻到队列第二页再下线时回到首页，清除前一席位的详情', async () => {
  const { desk } = await mount();
  desk.page.value = 2;
  api.workbench.mockResolvedValue({
    ...board,
    accepting: false,
    serving: { items: [], total: 0 },
  });
  await desk.refresh();
  expect(desk.page.value).toBe(1);
  expect(desk.board.value?.accepting).toBe(false);
  expect(desk.items.value).toEqual([]);
  expect(desk.draft.value).toBe('');
});

function business(code: number) {
  return new BusinessError(
    { code, message: 'rejected', error: null, data: null },
    {},
  );
}

it('剩余 8 秒重连时立刻续原代次，后台断开和忙态也能续期，过期不自动上线', async () => {
  const { desk } = await mount();
  vi.useFakeTimers();
  onTestFinished(() => vi.useRealTimers());
  api.duty.mockClear();
  socket.disconnect();
  vi.setSystemTime(new Date('2026-12-20T00:01:22Z'));
  api.workbench.mockResolvedValue({
    ...board,
    leaseUntil: '2026-12-20T00:01:30Z',
  });
  await socket.connect();
  expect(api.duty).toHaveBeenCalledWith('heartbeat', 1, expect.anything());
  desk.busy.value = true;
  socket.disconnect();
  document.dispatchEvent(new Event('visibilitychange'));
  await vi.waitFor(() => expect(api.duty).toHaveBeenCalledTimes(2));
  desk.busy.value = false;
  api.duty.mockRejectedValueOnce(business(1_005_003_003));
  api.workbench.mockResolvedValueOnce(board).mockResolvedValue({
    ...board,
    accepting: false,
    serving: { items: [], total: 0 },
  });
  await socket.connect();
  expect(desk.board.value?.accepting).not.toBe(true);
  expect(api.duty.mock.calls.every(([action]) => action === 'heartbeat')).toBe(
    true,
  );
});

it('重连首个快照被刷新提示抢占时，用先返回的有效快照续租并清除断线提示', async () => {
  const { desk } = await mount();
  api.duty.mockClear();
  socket.disconnect();
  desk.notice.value = 'page.im.service.disconnected';
  let finish!: (value: typeof board) => void;
  api.workbench.mockReturnValueOnce(
    new Promise<typeof board>((resolve) => {
      finish = resolve;
    }),
  );
  const reconnect = socket.connect();
  listeners.get('im-service-refresh')?.({ payload: {} });
  await vi.waitFor(() => expect(desk.board.value?.accepting).toBe(true));
  finish(board);
  await reconnect;
  expect(api.duty).toHaveBeenCalledTimes(1);
  expect(api.duty).toHaveBeenCalledWith('heartbeat', 1, expect.anything());
  expect(desk.notice.value).toBe('');
});

it('同代旧心跳悬挂时重连立即续租，旧超时不能清除已成功的新快照', async () => {
  const { desk } = await mount();
  vi.useFakeTimers();
  onTestFinished(() => vi.useRealTimers());
  api.duty.mockClear();
  let timeout!: (reason: Error) => void;
  api.duty.mockReturnValueOnce(
    new Promise((_, reject) => {
      timeout = reject;
    }),
  );
  vi.setSystemTime(new Date('2026-12-20T00:01:21Z'));
  window.dispatchEvent(new Event('focus'));
  expect(api.duty).toHaveBeenCalledTimes(1);
  socket.disconnect();
  vi.setSystemTime(new Date('2026-12-20T00:01:22Z'));
  api.workbench.mockResolvedValue({
    ...board,
    leaseUntil: '2026-12-20T00:01:30Z',
  });
  await socket.connect();
  expect(api.duty).toHaveBeenCalledTimes(2);
  expect(api.duty).toHaveBeenLastCalledWith('heartbeat', 1, expect.anything());
  desk.draft.value = '重连后的新草稿';
  vi.setSystemTime(new Date('2026-12-20T00:01:31Z'));
  timeout(new Error('timeout'));
  await vi.advanceTimersByTimeAsync(0);
  expect(desk.board.value?.accepting).toBe(true);
  expect(desk.current.value).toEqual(row);
  expect(desk.draft.value).toBe('重连后的新草稿');
  expect(desk.notice.value).toBe('');
  api.duty.mockRejectedValueOnce(business(1_005_003_003));
  api.workbench.mockResolvedValue({
    ...board,
    accepting: false,
    serving: { items: [], total: 0 },
  });
  document.dispatchEvent(new Event('visibilitychange'));
  await vi.advanceTimersByTimeAsync(0);
  expect(desk.board.value?.accepting).not.toBe(true);
  expect(api.duty.mock.calls.map(([action]) => action)).toEqual([
    'heartbeat',
    'heartbeat',
    'heartbeat',
  ]);
});

it('实时通知中断五个可见周期，HTTP 仍核对席位、会话和原请求，能回复和下线', async () => {
  vi.useFakeTimers();
  onTestFinished(() => vi.useRealTimers());
  const { desk } = await mount();
  api.reply.mockRejectedValueOnce(business(1_012_027));
  await desk.act('message', row);
  const [[request]] = api.reply.mock.calls;
  socket.disconnect();
  expect(desk.items.value).toEqual([]);
  await vi.advanceTimersByTimeAsync(0);
  api.duty.mockClear();
  api.workbench.mockClear();
  getHistory.mockClear();
  api.serviceResult.mockClear();
  const next = { ...text, seq: '3', id: '9', text: '新问题' };
  getHistory
    .mockResolvedValueOnce({
      ...history,
      lastSeq: '3',
      items: [next],
    })
    .mockResolvedValue({ ...history, lastSeq: '3', items: [] });
  await vi.advanceTimersByTimeAsync(150_000);
  expect(desk.connected.value).toBe(false);
  expect(api.duty).toHaveBeenCalledTimes(5);
  expect(api.workbench).toHaveBeenCalledTimes(5);
  expect(getHistory).toHaveBeenCalledTimes(5);
  expect(api.serviceResult).toHaveBeenCalledTimes(5);
  expect(desk.items.value.at(-1)).toEqual(next);
  api.serviceResult.mockResolvedValueOnce({ ...request, seq: '3' });
  await desk.refresh();
  expect(api.serviceResult).toHaveBeenLastCalledWith(
    true,
    request.requestId,
    expect.anything(),
  );
  expect(desk.pending.value.size).toBe(0);
  expect(desk.blocked.value).toBe(false);
  desk.draft.value = '收到新问题';
  api.reply.mockImplementationOnce(async (body) => ({ ...body, seq: '4' }));
  getHistory.mockResolvedValueOnce({
    ...history,
    lastSeq: '4',
    items: [
      {
        ...text,
        id: '10',
        seq: '4',
        senderDomain: 'admin',
        senderName: '渡山客服',
      },
    ],
  });
  await desk.act('message', row);
  expect(api.reply).toHaveBeenCalledTimes(2);
  expect(desk.items.value.at(-1)?.seq).toBe('4');
  api.workbench.mockResolvedValueOnce({
    ...board,
    accepting: false,
    serving: { items: [], total: 0 },
  });
  await desk.shift('offline', 1);
  expect(api.duty).toHaveBeenLastCalledWith('offline', 1, expect.anything());
  expect(desk.board.value?.accepting).toBe(false);
  expect(desk.current.value).toBeUndefined();
});

it('断线中 HTTP 失败仍清屏，重新核对成功后撤下失败提示，锁屏继续隔离', async () => {
  const { desk, store } = await mount();
  api.workbench.mockRejectedValueOnce(new Error('timeout'));
  socket.disconnect();
  await vi.waitFor(() =>
    expect(desk.notice.value).toBe('page.im.service.loadFailed'),
  );
  expect(desk.blocked.value).toBe(true);
  expect(desk.items.value).toEqual([]);
  await desk.refresh();
  expect(desk.notice.value).toBe('');
  expect(desk.current.value).toEqual(row);
  expect(desk.connected.value).toBe(false);
  desk.draft.value = '恢复后写入的草稿';
  store.lockScreen('lock');
  expect(desk.board.value).toBeUndefined();
  expect(desk.draft.value).toBe('');
  expect(desk.items.value).toEqual([]);
});

it.each(['席位', '当前历史'])(
  '%s 持续失败时只按原周期重查，同代恢复才续租',
  async (source) => {
    vi.useFakeTimers();
    onTestFinished(() => vi.useRealTimers());
    const { desk } = await mount();
    api.duty.mockClear();
    api.workbench.mockClear();
    const failing = source === '席位' ? api.workbench : getHistory;
    failing.mockRejectedValue(new Error('timeout'));
    socket.disconnect();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(api.workbench).toHaveBeenCalledTimes(3);
    expect(api.duty).not.toHaveBeenCalled();
    expect(desk.board.value).toBeUndefined();
    failing.mockResolvedValue(source === '席位' ? board : history);
    await desk.refresh();
    expect(api.duty).toHaveBeenCalledTimes(1);
    expect(api.duty).toHaveBeenCalledWith('heartbeat', 1, expect.anything());
    expect(desk.items.value).toEqual(history.items);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(api.duty).toHaveBeenCalledTimes(2);
  },
);

it.each(['不操作', '重选当前会话', '再次刷新'])(
  '同代快照恢复后历史仍在途，%s，原租约到期前只补续一次',
  async (action) => {
    vi.useFakeTimers();
    onTestFinished(() => vi.useRealTimers());
    const start = Date.now();
    const at = (seconds: number) =>
      vi.advanceTimersByTimeAsync(start + seconds * 1000 - Date.now());
    const { desk } = await mount();
    let expires = start + 90_000;
    api.duty.mockImplementation(async () => {
      if (Date.now() >= expires) throw business(1_005_003_003);
      expires = Date.now() + 90_000;
      return board;
    });
    await at(10);
    window.dispatchEvent(new Event('focus'));
    await at(12);
    expect(expires).toBe(start + 100_000);
    api.duty.mockClear();
    api.workbench.mockRejectedValue(new Error('timeout'));
    socket.disconnect();
    await at(70);
    expect(desk.board.value).toBeUndefined();

    api.workbench.mockImplementation(async () =>
      Date.now() < expires
        ? { ...board, leaseUntil: new Date(expires).toISOString() }
        : { ...board, accepting: false, serving: { items: [], total: 0 } },
    );
    const holdHistory = () => {
      let finish!: (page: ServiceHistory) => void;
      getHistory.mockReturnValueOnce(
        new Promise<ServiceHistory>((resolve) => {
          finish = resolve;
        }),
      );
      return () => finish(history);
    };
    getHistory.mockClear();
    const first = holdHistory();
    await at(91);
    expect(desk.loading.value).toBe(true);
    expect(desk.current.value).toEqual(row);
    if (action === '重选当前会话') {
      const next = holdHistory();
      desk.select(row);
      expect(getHistory.mock.calls[0]![1].signal.aborted).toBe(true);
      first();
      await vi.advanceTimersByTimeAsync(0);
      expect(desk.items.value).toEqual([]);
      expect(api.duty).not.toHaveBeenCalled();
      next();
    } else {
      if (action === '再次刷新') {
        const latest = {
          ...board,
          activeCount: 1,
          leaseUntil: new Date(expires).toISOString(),
        };
        api.workbench.mockResolvedValueOnce(latest);
        const finished = vi.fn();
        void desk.refresh().then(finished);
        await vi.advanceTimersByTimeAsync(0);
        expect(desk.board.value).toEqual(latest);
        expect(finished).not.toHaveBeenCalled();
        expect(getHistory).toHaveBeenCalledTimes(1);
      }
      expect(api.duty).not.toHaveBeenCalled();
      first();
    }
    await at(100);
    expect(desk.items.value).toEqual(history.items);
    expect(api.duty).toHaveBeenCalledTimes(1);
    expect(api.duty).toHaveBeenCalledWith('heartbeat', 1, expect.anything());
    expect(expires).toBe(start + 181_000);
    await at(121);
    expect(desk.board.value?.accepting).toBe(true);
    expect(desk.current.value).toEqual(row);
  },
);

it('快照连续失败 150 秒后席位已过期，不续租也不自动上线', async () => {
  vi.useFakeTimers();
  onTestFinished(() => vi.useRealTimers());
  const { desk } = await mount();
  api.duty.mockClear();
  api.workbench.mockClear();
  api.workbench.mockRejectedValue(new Error('timeout'));
  socket.disconnect();
  await vi.advanceTimersByTimeAsync(150_000);
  expect(api.workbench).toHaveBeenCalledTimes(6);
  expect(api.duty).not.toHaveBeenCalled();
  api.workbench.mockResolvedValue({
    ...board,
    accepting: false,
    serving: { items: [], total: 0 },
  });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(api.duty).not.toHaveBeenCalled();
  expect(desk.board.value?.accepting).toBe(false);
});

it('快照失败后换了租约，不用旧代的恢复机会续新代', async () => {
  const { desk } = await mount();
  api.duty.mockClear();
  api.workbench.mockRejectedValueOnce(new Error('timeout'));
  await desk.refresh();
  api.workbench.mockResolvedValue({ ...board, leaseVersion: 2 });
  await desk.refresh();
  expect(desk.board.value?.leaseVersion).toBe(2);
  expect(api.duty).not.toHaveBeenCalled();
});

it('断连后仅首个有效 HTTP 快照替换断连前的同代悬挂心跳', async () => {
  vi.useFakeTimers();
  onTestFinished(() => vi.useRealTimers());
  const { desk } = await mount();
  api.duty.mockClear();
  let rejectOld!: (reason: Error) => void;
  let finish!: () => void;
  api.duty
    .mockReturnValueOnce(
      new Promise((_, reject) => {
        rejectOld = reject;
      }),
    )
    .mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finish = resolve;
      }),
    );
  vi.setSystemTime(new Date('2026-12-20T00:01:21Z'));
  window.dispatchEvent(new Event('focus'));
  const old = api.duty.mock.calls[0]![2].signal;
  vi.setSystemTime(new Date('2026-12-20T00:01:22Z'));
  socket.disconnect();
  await vi.advanceTimersByTimeAsync(0);
  expect(desk.connected.value).toBe(false);
  expect(api.duty).toHaveBeenCalledTimes(2);
  expect(old.aborted).toBe(true);
  expect(api.duty).toHaveBeenLastCalledWith('heartbeat', 1, expect.anything());
  const replacement = api.duty.mock.calls[1]![2].signal;
  await desk.refresh();
  rejectOld(new Error('timeout'));
  await vi.advanceTimersByTimeAsync(0);
  window.dispatchEvent(new Event('focus'));
  await vi.advanceTimersByTimeAsync(0);
  expect(replacement.aborted).toBe(false);
  expect(api.duty).toHaveBeenCalledTimes(2);
  finish();
  await vi.advanceTimersByTimeAsync(0);
  expect(desk.current.value).toEqual(row);
  expect(desk.notice.value).toBe('');
});

it('原号领取待核对，仅换租约且主库仍确认原版本在队时放行', async () => {
  const { desk } = await mount();
  const head = { ...row, state: 'waiting', version: 1 };
  const waiting = {
    ...board,
    serving: { items: [], total: 0 },
    waiting: { items: [head], total: 1 },
  };
  api.workbench.mockResolvedValue(waiting);
  await desk.refresh();
  api.transition.mockRejectedValueOnce(new Error('timeout'));
  await desk.act('claim', head);
  const [[, original]] = api.transition.mock.calls;
  await desk.act('claim', head);
  expect(api.transition).toHaveBeenCalledTimes(1);
  api.workbench.mockResolvedValue({ ...waiting, accepting: false });
  await desk.shift('offline', 1);
  api.workbench.mockResolvedValue({
    ...waiting,
    leaseVersion: 2,
    waiting: { items: [], total: 0 },
  });
  await desk.shift('online', 1);
  await desk.act('claim', head);
  expect(api.transition).toHaveBeenCalledTimes(1);
  api.workbench.mockResolvedValue({ ...waiting, leaseVersion: 2 });
  await desk.refresh();
  expect(desk.isPending('claim', head)).toBe(false);
  api.transition.mockImplementationOnce(async (action, request) => ({
    ...request,
    action,
    version: 2,
  }));
  api.workbench.mockResolvedValue({ ...board, leaseVersion: 2 });
  await desk.act('claim', head);
  expect(api.transition).toHaveBeenCalledTimes(2);
  const [, retry] = api.transition.mock.calls[1]!;
  expect(retry.leaseVersion).toBe(2);
  expect(retry.requestId).not.toBe(original.requestId);
  expect(desk.pending.value.has(original.requestId)).toBe(true);
  await desk.check();
  expect(api.serviceResult).toHaveBeenLastCalledWith(
    false,
    original.requestId,
    expect.anything(),
  );
});

it('只更换租约不能解除普通文字的原号防重', async () => {
  const { desk } = await mount();
  api.reply.mockRejectedValueOnce(new Error('timeout'));
  await desk.act('message', row);
  api.workbench.mockResolvedValue({ ...board, leaseVersion: 2 });
  await desk.refresh();
  await desk.act('message', row);
  expect(api.reply).toHaveBeenCalledTimes(1);
  expect(desk.isPending('message', row)).toBe(true);
});

it.each([
  { seq: 'bad' },
  { kind: 'other' },
  { eventType: 'other' },
  { eventType: 'claim', toName: null },
  { eventType: 'auto', toName: ' ' },
  { fromName: null },
  { toName: null },
  { kind: 'text', text: '回复', senderDomain: 'admin', senderName: null },
])('历史第 4 项异常时拒绝整页，下次仍从 2 开始补拉 %#', async (bad) => {
  const { desk } = await mount();
  const third = { ...text, id: '9', seq: '3' };
  const fifth = { ...text, id: '11', seq: '5' };
  const fourth = {
    ...line,
    id: '10',
    seq: '4',
    eventType: 'transfer',
    fromName: '渡山客服一号',
  };
  getHistory.mockResolvedValueOnce({
    ...history,
    lastSeq: '5',
    items: [third, { ...fourth, ...bad }, fifth],
  });
  await desk.sync();
  expect(desk.notice.value).toBe('page.im.service.historyInvalid');
  expect(desk.items.value).toEqual(history.items);
  getHistory.mockResolvedValueOnce({
    ...history,
    lastSeq: '5',
    items: [third, fourth, fifth],
  });
  await desk.refresh();
  expect(
    getHistory.mock.calls.slice(-2).map(([, config]) => config.params.afterSeq),
  ).toEqual(['2', '2']);
  expect(desk.items.value).toEqual([...history.items, third, fourth, fifth]);
  expect(desk.notice.value).toBe('');
});

it('旧领取 v1 不重发，同一队首 v4 可领取，旧核对失败和成功均保留新草稿', async () => {
  const { desk } = await mount();
  const first = {
    conversationId: row.conversationId,
    memberNickname: row.memberNickname,
    queueNo: row.queueNo,
    version: 1,
    roundNo: 1,
  };
  api.workbench.mockResolvedValueOnce({
    ...board,
    waiting: { items: [first], total: 1 },
    serving: { items: [], total: 0 },
  });
  await desk.refresh();
  api.transition.mockRejectedValueOnce(business(1_012_027));
  await desk.act('claim', first);
  const [[, old]] = api.transition.mock.calls;
  expect(desk.board.value?.serving.items).toEqual([row]);
  await desk.act('claim', first);
  expect(api.transition).toHaveBeenCalledTimes(1);
  api.transition.mockImplementationOnce(async (action, request) => ({
    ...request,
    action,
    version: 3,
  }));
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [], total: 0 },
  });
  await desk.act('end', row);
  const head = { ...first, version: 4, roundNo: 2 };
  api.workbench.mockResolvedValue({
    ...board,
    waiting: { items: [head], total: 1 },
    serving: { items: [], total: 0 },
  });
  await desk.refresh();
  expect(desk.isPending('claim', first)).toBe(true);
  expect(desk.isPending('claim', head)).toBe(false);
  let rejectCheck!: (reason: BusinessError) => void;
  api.serviceResult.mockReturnValueOnce(
    new Promise((_, reject) => {
      rejectCheck = reject;
    }),
  );
  const checking = desk.check();
  const active = { ...row, version: 5, roundNo: 2 };
  api.transition.mockImplementationOnce(async (action, request) => ({
    ...request,
    action,
    version: 5,
  }));
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [active], total: 1 },
  });
  getHistory.mockResolvedValue({ ...history, version: 5 });
  await desk.act('claim', head);
  expect(
    api.transition.mock.calls.map(([action, req]) => [
      action,
      req.expectedVersion,
    ]),
  ).toEqual([
    ['claim', 1],
    ['end', 2],
    ['claim', 4],
  ]);
  desk.draft.value = '第二轮草稿';
  desk.notice.value = 'page.im.service.messageOk';
  rejectCheck(business(1_005_001_001));
  await checking;
  expect(desk.pending.value.has(old.requestId)).toBe(true);
  expect(desk.current.value).toEqual(active);
  expect(desk.notice.value).toBe('page.im.service.messageOk');
  expect(desk.draft.value).toBe('第二轮草稿');
  api.serviceResult.mockResolvedValueOnce({
    ...old,
    action: 'claim',
    version: 2,
  });
  await desk.check();
  expect(api.serviceResult).toHaveBeenLastCalledWith(
    false,
    old.requestId,
    expect.anything(),
  );
  expect(desk.pending.value.size).toBe(0);
  expect(desk.notice.value).toBe('page.im.service.messageOk');
  expect(desk.draft.value).toBe('第二轮草稿');
});

it.each(['claim', 'end', 'message'] as const)(
  '数据库提交结果未知保留 %s 的原号并查对应回执',
  async (action) => {
    const { desk } = await mount();
    const call = action === 'message' ? api.reply : api.transition;
    call.mockRejectedValueOnce(business(1_012_027));
    await desk.act(action, row);
    const op = call.mock.calls[0]?.[action === 'message' ? 0 : 1];
    await desk.check();
    expect(api.serviceResult).toHaveBeenCalledWith(
      action === 'message',
      op.requestId,
      expect.anything(),
    );
    await desk.act(action, row);
    expect(call).toHaveBeenCalledTimes(1);
    api.serviceResult.mockResolvedValueOnce({ ...op, seq: '2', action });
    await desk.check();
    expect(desk.pending.value.size).toBe(0);
  },
);

it('明确版本冲突不进入待核对，不能从冲突操作自动改领下一人', async () => {
  const { desk } = await mount();
  api.transition.mockRejectedValueOnce(business(1_005_003_000));
  await desk.act('claim', row);
  await desk.check();
  expect(api.serviceResult).not.toHaveBeenCalled();
  expect(api.transition).toHaveBeenCalledTimes(1);
});

it('连续五次空回执只限制原会话的重复回复，其他会话可以继续回复、切换和下线', async () => {
  const { desk } = await mount();
  const second = { ...row, conversationId: '13' };
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [row, second], total: 2 },
  });
  api.reply.mockRejectedValueOnce(new Error('timeout'));
  await desk.act('message', row);
  for (let n = 0; n < 5; n++) await desk.check();
  expect(api.serviceResult).toHaveBeenCalledTimes(5);
  const original = api.reply.mock.calls[0]?.[0].requestId;
  expect(
    api.serviceResult.mock.calls.every(([, rid]) => rid === original),
  ).toBe(true);
  desk.select(second);
  expect(desk.current.value?.conversationId).toBe('13');
  desk.draft.value = '给第二位会员回复';
  api.reply.mockImplementationOnce(async (request) => ({
    ...request,
    seq: '2',
  }));
  await desk.act('message', second);
  expect(api.reply).toHaveBeenCalledTimes(2);
  expect(desk.pending.value.size).toBe(1);
  desk.draft.value = '新草稿';
  api.serviceResult.mockResolvedValueOnce({
    requestId: original,
    conversationId: row.conversationId,
    seq: '2',
  });
  await desk.check();
  expect(desk.draft.value).toBe('新草稿');
  expect(desk.current.value?.conversationId).toBe('13');
  api.reply.mockRejectedValueOnce(new Error('timeout'));
  await desk.act('message', second);
  await desk.shift('offline', 1);
  expect(api.duty).toHaveBeenCalledWith('offline', 1, expect.anything());
});

it('旧空页返回前到达新水位时从同一游标继续补拉，刷新其他会话也保留草稿', async () => {
  const { desk } = await mount();
  let finish!: (page: ServiceHistory) => void;
  getHistory
    .mockReturnValueOnce(
      new Promise<ServiceHistory>((resolve) => {
        finish = resolve;
      }),
    )
    .mockResolvedValueOnce({
      ...history,
      lastSeq: '3',
      items: [{ ...text, id: '9', seq: '3' }],
    });
  const old = desk.sync();
  listeners.get('im-service-message')?.({
    payload: { conversationId: row.conversationId, seq: '3' },
  });
  finish({ ...history, items: [] });
  await old;
  expect(
    getHistory.mock.calls.slice(-2).map(([, config]) => config.params.afterSeq),
  ).toEqual(['2', '2']);
  expect(desk.items.value.map((item) => item.seq)).toEqual(['1', '2', '3']);
  expect(desk.draft.value).toBe('处理中');
  getHistory.mockResolvedValueOnce({
    ...history,
    lastSeq: '3',
    items: [],
  });
  listeners.get('im-service-refresh')?.({ payload: {} });
  await vi.waitFor(() => expect(api.workbench).toHaveBeenCalledTimes(2));
  expect(desk.draft.value).toBe('处理中');
  expect(desk.board.value).toBeDefined();
});

it('若本页水位高于已加载末项却未推进，明确报缺口并停止拉取', async () => {
  const { desk } = await mount();
  getHistory.mockResolvedValueOnce({
    ...history,
    lastSeq: '3',
    items: [],
  });
  await desk.sync();
  expect(desk.notice.value).toBe('page.im.service.loadFailed');
  expect(getHistory).toHaveBeenCalledTimes(2);
});

it('已选目标在提交前满员，保留原接待和草稿，不会改转其他客服', async () => {
  const { desk } = await mount();
  const target = { agentId: '21', name: '渡山客服一号', remaining: 1 };
  api.agents.mockResolvedValueOnce([target]);
  await desk.loadAgents();
  expect(desk.choices.value).toEqual([target]);
  api.transition.mockRejectedValueOnce(business(1_005_003_002));
  await desk.act({ targetAgentId: target.agentId }, row);
  expect(api.transition).toHaveBeenCalledWith(
    'transfer',
    expect.objectContaining({
      targetAgentId: '21',
      leaseVersion: 1,
      conversationId: row.conversationId,
      expectedVersion: row.version,
    }),
    expect.anything(),
  );
  expect(api.transition).toHaveBeenCalledTimes(1);
  expect(desk.pending.value.size).toBe(0);
  expect(desk.draft.value).toBe('处理中');
  expect(desk.items.value).toEqual(history.items);
  expect(desk.notice.value).toBe('rejected');
});

it('转接结果未知保留原号，补查成功即使漏收刷新帧也清屏', async () => {
  const { desk } = await mount();
  api.transition.mockRejectedValueOnce(business(1_012_027));
  await desk.act({ targetAgentId: '21' }, row);
  const request = api.transition.mock.calls[0]?.[1];
  await desk.act({ targetAgentId: '22' }, row);
  expect(api.transition).toHaveBeenCalledTimes(1);
  await desk.check();
  expect(desk.pending.value.has(request.requestId)).toBe(true);
  api.serviceResult.mockResolvedValueOnce({
    requestId: request.requestId,
    version: 3,
    conversationId: row.conversationId,
    action: 'transfer',
  });
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [], total: 0 },
  });
  await desk.check();
  expect(api.serviceResult).toHaveBeenCalledWith(
    false,
    request.requestId,
    expect.anything(),
  );
  expect(desk.pending.value.size).toBe(0);
  expect(desk.current.value).toBeUndefined();
  expect(desk.draft.value).toBe('');
  expect(desk.items.value).toEqual([]);
});

it('转出后旧窗口刷新清屏，在途候选不能重开弹窗，其他接待仍可选', async () => {
  const { desk } = await mount();
  let resolve!: (value: unknown[]) => void;
  api.agents.mockReturnValueOnce(
    new Promise((done) => {
      resolve = done;
    }),
  );
  const pending = desk.loadAgents();
  const another = { ...row, conversationId: '13', startKind: 'auto' };
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [another], total: 1 },
  });
  await desk.refresh();
  resolve([{ agentId: '21', remaining: 1, name: '渡山客服一号' }]);
  await pending;
  expect(desk.choices.value).toBeUndefined();
  expect(desk.draft.value).toBe('');
  expect(desk.current.value).toBeUndefined();
  expect(desk.items.value).toEqual([]);
  expect(desk.board.value?.serving.items).toEqual([another]);
  expect(desk.notice.value).toBe('page.im.service.incoming');
});

it('新转入替换上一条结束提示，重复快照不会覆盖后续提示', async () => {
  const { desk } = await mount();
  desk.notice.value = 'page.im.service.endOk';
  const handoff = { ...row, version: 4, startKind: 'transfer' };
  api.workbench.mockResolvedValue({
    ...board,
    serving: { items: [handoff], total: 1 },
  });
  getHistory.mockResolvedValue({ ...history, version: 4 });
  await desk.refresh();
  expect(desk.notice.value).toBe('page.im.service.incoming');
  expect(desk.draft.value).toBe('');
  desk.notice.value = 'page.im.service.messageOk';
  await desk.refresh();
  expect(desk.notice.value).toBe('page.im.service.messageOk');
});
