import { createApp, h, KeepAlive, nextTick, ref } from 'vue';

import { AxiosHeaders } from '@vben/request';
import { useAccessStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { nativeResponseInterceptor } from '../../dushan-frontend/apps/web-ele/src/api/response';
import { SessionCoordinator } from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import { useWebSocketTest } from '../../dushan-frontend/apps/web-ele/src/views/infra/webSocket/composables/use-websocket-test';

const stubs = vi.hoisted(() => ({
  session: vi.fn(),
  ticket: vi.fn(),
  status: vi.fn(),
  users: vi.fn(),
  broadcast: vi.fn(),
  sendToUser: vi.fn(),
  success: vi.fn(),
  warning: vi.fn(),
  queryOnly: false,
}));
vi.mock('#/services/session/runtime', () => ({ getSession: stubs.session }));
vi.mock('#/services/realtime-ports', () => ({
  getWebSocketTicket: stubs.ticket,
}));
vi.mock('#/api/infra/websocket', () => ({
  getWebSocketStatus: stubs.status,
  broadcastWebSocketMessage: stubs.broadcast,
  sendWebSocketMessageToUser: stubs.sendToUser,
}));
vi.mock('#/api/system/user', () => ({
  getSimpleUserList: stubs.users,
}));
vi.mock('#/api/error-feedback', () => ({ notifyError: vi.fn() }));
vi.mock('element-plus', () => ({
  ElMessage: {
    error: vi.fn(),
    info: vi.fn(),
    success: stubs.success,
    warning: stubs.warning,
  },
  ElNotification: vi.fn(),
}));

class TestSocket extends EventTarget {
  static instances: TestSocket[] = [];
  closed = false;
  constructor(readonly url: string) {
    super();
    TestSocket.instances.push(this);
    queueMicrotask(() => {
      this.dispatchEvent(new Event('open'));
      this.receive({
        type: 'connect',
        payload: { audience: new URL(url).searchParams.get('audience') },
      });
    });
  }
  receive(message: object) {
    this.dispatchEvent(
      new MessageEvent('message', {
        data: JSON.stringify({ timestamp: Date.now(), ...message }),
      }),
    );
  }
  send(body: string) {
    const message = JSON.parse(body);
    if (message.type === 'ping')
      this.receive({ type: 'pong', requestId: message.requestId });
    else {
      expect(['get-user-info', 'get-app-config']).toContain(message.type);
      this.receive({
        type: `${message.type}-response`,
        payload: { data: { ok: true } },
      });
    }
  }
  close() {
    this.closed = true;
  }
}

const cleanup: Array<() => void> = [];
let current = { generation: 'one', token: 'test', userId: '1' };

beforeAll(() => setupI18n(createApp(() => null)));

beforeEach(() => {
  current = { generation: 'one', token: 'test', userId: '1' };
  stubs.users.mockResolvedValue([{ id: '10100000010001', nickname: '管理员' }]);
  vi.stubEnv('VITE_WEBSOCKET_ENABLED', 'true');
  vi.stubEnv('VITE_WEBSOCKET_PATH', '/api/ws');
  vi.stubGlobal('WebSocket', TestSocket);
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
  TestSocket.instances = [];
  stubs.queryOnly = false;
  const session = new SessionCoordinator({
    read: () => current,
    write: () => {},
    refresh: async () => ({ accessToken: 'test', userId: '1' }),
    expire: async () => {},
    lock: (run) => run(),
    subscribe: () => () => {},
  });
  stubs.session.mockReturnValue(session);
  cleanup.push(() => session.dispose());
  stubs.ticket.mockResolvedValue({
    ticket: 'one-use',
    expiresAtMs: Date.now() + 60000,
  });
  stubs.status.mockImplementation(async () => ({
    enabled: true,
    path: '/api/ws',
    sender_type: 'local',
    login_required: true,
    active_connections: infraSockets().length,
  }));
  stubs.broadcast.mockImplementation(async ({ message }) => {
    for (const socket of infraSockets())
      socket.receive({ type: 'infra-message', payload: message });
    return { transport: 'local', accepted: infraSockets().length };
  });
  stubs.sendToUser.mockImplementation(async ({ userId, message }) => {
    const targets = userId === '10100000010001' ? infraSockets() : [];
    for (const socket of targets)
      socket.receive({ type: 'infra-message', payload: message });
    return { transport: 'local', accepted: targets.length };
  });
});
afterEach(() => {
  for (const dispose of cleanup.splice(0).reverse()) dispose();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});
function infraSockets() {
  return TestSocket.instances.filter(
    (s) => !s.closed && new URL(s.url).searchParams.get('audience') === 'infra',
  );
}
function mountPage() {
  const visible = ref(true);
  let page!: ReturnType<typeof useWebSocketTest>;
  const Page = {
    setup() {
      page = useWebSocketTest();
      return () => h('div');
    },
  };
  const app = createApp({
    setup: () => () =>
      h(KeepAlive, null, {
        default: () => (visible.value ? h(Page) : h('div')),
      }),
  });
  const pinia = createPinia();
  useAccessStore(pinia).setAccessCodes(
    stubs.queryOnly
      ? ['infra:websocket:query']
      : ['infra:websocket:query', 'infra:websocket:send'],
  );
  app.use(pinia);
  app.mount(document.createElement('div'));
  cleanup.push(() => app.unmount());
  return { page, visible };
}

it('独立连接infra，广播与定向进入接收日志，离开页面不影响system连接', async () => {
  const system = new TestSocket(
    'ws://localhost/api/ws?audience=system&ticket=global',
  );
  const { page, visible } = mountPage();
  await vi.waitFor(() =>
    expect(page.statusInfo.value?.active_connections).toBe(1),
  );
  expect(stubs.ticket).toHaveBeenCalledTimes(1);
  await page.sendBroadcast();
  page.selectedUserId.value = '10100000010001';
  await page.sendToUser();
  await vi.waitFor(() =>
    expect(
      page.receivedLogs.value.filter((l) =>
        l.message.includes('infra-message'),
      ),
    ).toHaveLength(2),
  );
  visible.value = false;
  await nextTick();
  expect(infraSockets()).toHaveLength(0);
  expect(system.closed).toBe(false);
  visible.value = true;
  await nextTick();
  await vi.waitFor(() => expect(infraSockets()).toHaveLength(1));
  expect(stubs.ticket).toHaveBeenCalledTimes(2);
});

it('直连示例符合协议，手动心跳有日志，零接受不会报发送成功', async () => {
  const { page } = mountPage();
  await vi.waitFor(() => expect(page.isConnected.value).toBe(true));
  page.sendDirectMessage();
  page.applyPreset('get-user-info');
  page.sendDirectMessage();
  page.applyPreset('get-app-config');
  page.sendDirectMessage();
  await vi.waitFor(() =>
    expect(
      page.receivedLogs.value.some((l) => l.message.includes('收到心跳响应')),
    ).toBe(true),
  );
  expect(
    page.receivedLogs.value.some((l) =>
      l.message.includes('get-user-info-response'),
    ),
  ).toBe(true);
  page.selectedUserId.value = '10100000019999';
  await page.sendToUser();
  expect(stubs.success).not.toHaveBeenCalled();
  expect(stubs.warning).toHaveBeenCalledWith('没有匹配的在线连接，消息未投递');
});

it.each(['广播', '定向'])(
  '同人重登后旧页面的%s草稿不借新代提交',
  async (mode) => {
    const { page } = mountPage();
    await vi.waitFor(() => expect(page.isConnected.value).toBe(true));
    page.selectedUserId.value = '10100000010001';
    expect(page.canSend.value).toBe(true);
    current = { generation: 'two', token: 'next', userId: '1' };
    if (mode === '广播') await page.sendBroadcast();
    else await page.sendToUser();
    expect(stubs.broadcast).not.toHaveBeenCalled();
    expect(stubs.sendToUser).not.toHaveBeenCalled();
  },
);

it.each(['连接', '状态', '列表', '广播', '定向'])(
  '%s失败的外部错误不会进入收发诊断',
  async (action) => {
    const marker = crypto.randomUUID();
    const consoleError = vi
      .spyOn(console, 'error')
      .mockImplementation(() => undefined);
    const reject = vi.fn(() =>
      nativeResponseInterceptor().fulfilled({
        config: { headers: new AxiosHeaders() },
        data: { code: 400, data: null, error: null, message: marker },
        headers: { 'content-type': 'application/json' },
        status: 200,
        statusText: 'OK',
      }),
    );
    if (action === '连接') stubs.ticket.mockImplementationOnce(reject);
    const { page } = mountPage();
    if (action !== '连接') {
      await vi.waitFor(() => expect(page.isConnected.value).toBe(true));
      if (action === '状态') {
        stubs.status.mockImplementationOnce(reject);
        await page.refreshStatus();
      } else if (action === '列表') {
        stubs.users.mockImplementationOnce(reject);
        await page.loadUsers();
      } else if (action === '广播') {
        stubs.broadcast.mockImplementationOnce(reject);
        await page.sendBroadcast();
      } else {
        page.selectedUserId.value = '10100000010001';
        stubs.sendToUser.mockImplementationOnce(reject);
        await page.sendToUser();
      }
    }
    for (const entries of [page.sentLogs, page.receivedLogs]) {
      await vi.waitFor(() =>
        expect(entries.value.some((entry) => entry.type === 'error')).toBe(
          true,
        ),
      );
      expect(JSON.stringify(entries.value)).not.toContain(marker);
    }
    expect(reject).toHaveBeenCalledOnce();
    const result = reject.mock.results[0]!.value;
    await expect(result).rejects.toBeInstanceOf(BusinessError);
    await expect(result).rejects.toHaveProperty('message', marker);
    expect(consoleError).not.toHaveBeenCalled();
  },
);

it('查询权限不会被当作发送权限', async () => {
  stubs.queryOnly = true;
  const { page } = mountPage();
  expect(page.canQuery.value).toBe(true);
  expect(page.canSend.value).toBe(false);
  await page.sendBroadcast();
  expect(stubs.broadcast).not.toHaveBeenCalled();
});

it('协议错误帧只记录本地固定说明与合法业务码，不泄露原始消息正文并保留普通消息内容', async () => {
  const { page } = mountPage();
  await vi.waitFor(() => expect(page.isConnected.value).toBe(true));
  const socket = infraSockets()[0]!;

  const normalMarker = crypto.randomUUID();
  socket.receive({
    payload: { content: normalMarker },
    type: 'infra-message',
  });
  await vi.waitFor(() =>
    expect(
      page.receivedLogs.value.some(
        (entry) =>
          entry.type === 'received' && entry.message.includes(normalMarker),
      ),
    ).toBe(true),
  );

  const secretMessage = `INTERNAL_${crypto.randomUUID()}`;
  const secretRequestId = `req-${crypto.randomUUID()}`;
  const logsBeforeError = page.receivedLogs.value.length;
  socket.receive({
    payload: { code: 1_021_022, detail: 'stack-leak', message: secretMessage },
    requestId: secretRequestId,
    type: 'error',
  });
  await vi.waitFor(() =>
    expect(page.receivedLogs.value.length).toBeGreaterThan(logsBeforeError),
  );

  for (const entries of [page.sentLogs.value, page.receivedLogs.value]) {
    expect(
      entries.some(
        (entry) =>
          entry.type === 'error' &&
          entry.message === '收到 WebSocket 协议错误（错误码 1021022）',
      ),
    ).toBe(true);
    const serialized = JSON.stringify(entries);
    expect(serialized).not.toContain(secretMessage);
    expect(serialized).not.toContain('stack-leak');
    expect(serialized).not.toContain(secretRequestId);
  }

  for (const badPayload of [
    null,
    'raw-text',
    { code: 0, message: secretMessage },
    { code: -1, message: secretMessage },
    { code: 400.5, message: secretMessage },
    { code: '400', message: secretMessage },
    { code: 2_147_483_648, message: secretMessage },
  ]) {
    const beforeCount = page.receivedLogs.value.length;
    socket.receive({ payload: badPayload, type: 'error' });
    await vi.waitFor(() =>
      expect(page.receivedLogs.value).toHaveLength(beforeCount + 1),
    );
    const latest = page.receivedLogs.value.at(-1)!;
    expect(latest.type).toBe('error');
    expect(latest.message).toBe('收到 WebSocket 协议错误');
    expect(latest.message).not.toContain(secretMessage);
  }
});
