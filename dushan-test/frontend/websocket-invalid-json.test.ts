import { createApp, h } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';
import { SessionCoordinator } from '#/services/session/coordinator';
import { useWebSocketTest } from '#/views/infra/webSocket/composables/use-websocket-test';

const stubs = vi.hoisted(() => ({
  broadcast: vi.fn(),
  error: vi.fn(),
  info: vi.fn(),
  sendToUser: vi.fn(),
  session: vi.fn(),
  status: vi.fn(),
  success: vi.fn(),
  ticket: vi.fn(),
  warning: vi.fn(),
}));

vi.mock('#/services/session/runtime', () => ({ getSession: stubs.session }));
vi.mock('#/services/realtime-ports', () => ({
  getWebSocketTicket: stubs.ticket,
}));
vi.mock('#/api/infra/websocket', () => ({
  broadcastWebSocketMessage: stubs.broadcast,
  getWebSocketStatus: stubs.status,
  sendWebSocketMessageToUser: stubs.sendToUser,
}));
vi.mock('#/api/system/user', () => ({
  getSimpleUserList: async () => [{ id: '1', nickname: '管理员' }],
}));
vi.mock('element-plus', () => ({
  ElMessage: {
    error: stubs.error,
    info: stubs.info,
    success: stubs.success,
    warning: stubs.warning,
  },
  ElNotification: vi.fn(),
}));

class TestSocket extends EventTarget {
  static instances: TestSocket[] = [];
  closed = false;
  sent: string[] = [];
  sendError: Error | null = null;

  constructor(readonly url: string) {
    super();
    TestSocket.instances.push(this);
    queueMicrotask(() => {
      this.dispatchEvent(new Event('open'));
    });
  }

  close() {
    this.closed = true;
  }

  send(body: string) {
    if (this.sendError) {
      throw this.sendError;
    }
    this.sent.push(body);
  }
}

const cleanups: Array<() => void> = [];

beforeAll(() => setupI18n(createApp(() => null)));

beforeEach(() => {
  vi.stubEnv('VITE_WEBSOCKET_ENABLED', 'true');
  vi.stubEnv('VITE_WEBSOCKET_PATH', '/api/ws');
  vi.stubGlobal('WebSocket', TestSocket);
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
  TestSocket.instances = [];
  const session = new SessionCoordinator({
    expire: async () => {},
    lock: (run) => run(),
    read: () => ({ generation: 'one', userId: '1', token: 'test' }),
    refresh: async () => ({ accessToken: 'test', userId: '1' }),
    subscribe: () => () => {},
    write: () => {},
  });
  stubs.session.mockReturnValue(session);
  cleanups.push(() => session.dispose());
  stubs.ticket.mockResolvedValue({
    expiresAtMs: Date.now() + 60_000,
    ticket: 'one-use',
  });
  stubs.status.mockResolvedValue({
    active_connections: 1,
    enabled: true,
    login_required: true,
    path: '/api/ws',
    sender_type: 'local',
  });
});

afterEach(() => {
  for (const dispose of cleanups.splice(0).reverse()) dispose();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

function mountComposable() {
  let ctx!: ReturnType<typeof useWebSocketTest>;
  const app = createApp({
    setup() {
      ctx = useWebSocketTest();
      return () => h('div');
    },
  });
  const pinia = createPinia();
  useAccessStore(pinia).setAccessCodes([
    'infra:websocket:query',
    'infra:websocket:send',
  ]);
  app.use(pinia);
  app.mount(document.createElement('div'));
  cleanups.push(() => app.unmount());
  return ctx;
}

it('直连消息输入非法 JSON 时提示与日志均显示中文，且不含 SyntaxError 原文', async () => {
  const ctx = mountComposable();
  await vi.waitFor(() => expect(ctx.isConnected.value).toBe(true));

  ctx.directMessage.value = '{invalid json';
  ctx.sendDirectMessage();

  expect(stubs.error).toHaveBeenCalledTimes(1);
  expect(stubs.error).toHaveBeenCalledWith('消息内容不是合法的 JSON');

  const sentError = ctx.sentLogs.value.find((item) => item.type === 'error');
  const receivedError = ctx.receivedLogs.value.find(
    (item) => item.type === 'error',
  );
  expect(sentError?.message).toContain('消息内容不是合法的 JSON');
  expect(receivedError?.message).toContain('消息内容不是合法的 JSON');
  expect(sentError?.message).not.toContain('SyntaxError');
  expect(receivedError?.message).not.toContain('SyntaxError');
  expect(sentError?.message).not.toMatch(/Expected|Unexpected/i);
  expect(receivedError?.message).not.toMatch(/Expected|Unexpected/i);
  expect(TestSocket.instances.at(-1)?.sent).toHaveLength(0);
});

it('本地消息格式校验保留具体原因，传输异常仅显示受控原因', async () => {
  const ctx = mountComposable();
  await vi.waitFor(() => expect(ctx.isConnected.value).toBe(true));

  ctx.directMessage.value = '[1, 2]';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith('消息内容必须是 JSON 对象');

  ctx.directMessage.value = '{"payload":{}}';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith(
    '消息内容必须包含字符串类型的 type 字段',
  );

  TestSocket.instances.at(-1)!.sendError = new Error('socket closed');
  ctx.directMessage.value = '{"type":"ping"}';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith('连接不可用');
  expect(ctx.sentLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 连接不可用',
  );
});

it('直连失败的收发日志只保留本地校验信息或受控原因', async () => {
  const ctx = mountComposable();
  await vi.waitFor(() => expect(ctx.isConnected.value).toBe(true));

  ctx.directMessage.value = '{invalid';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith('消息内容不是合法的 JSON');
  expect(ctx.sentLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 消息内容不是合法的 JSON',
  );
  expect(ctx.receivedLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 消息内容不是合法的 JSON',
  );
  expect(ctx.sentLogs.value.at(-1)?.message).not.toContain('TypeError');
  expect(ctx.receivedLogs.value.at(-1)?.message).not.toContain('TypeError');

  ctx.directMessage.value = '[1, 2]';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith('消息内容必须是 JSON 对象');
  expect(ctx.sentLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 消息内容必须是 JSON 对象',
  );
  expect(ctx.receivedLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 消息内容必须是 JSON 对象',
  );

  ctx.directMessage.value = '{"payload":{}}';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith(
    '消息内容必须包含字符串类型的 type 字段',
  );
  expect(ctx.sentLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 消息内容必须包含字符串类型的 type 字段',
  );
  expect(ctx.receivedLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 消息内容必须包含字符串类型的 type 字段',
  );

  TestSocket.instances.at(-1)!.sendError = new Error('socket closed');
  ctx.directMessage.value = '{"type":"ping"}';
  ctx.sendDirectMessage();
  expect(stubs.error).toHaveBeenLastCalledWith('连接不可用');
  expect(ctx.sentLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 连接不可用',
  );
  expect(ctx.receivedLogs.value.at(-1)?.message).toBe(
    '直连消息发送失败: 连接不可用',
  );
});
