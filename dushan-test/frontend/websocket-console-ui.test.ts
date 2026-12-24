import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';
import { SessionCoordinator } from '#/services/session/coordinator';
import ControlPanel from '#/views/infra/webSocket/components/control-panel.vue';
import ReceiveMessage from '#/views/infra/webSocket/components/receive-message.vue';
import SendMessage from '#/views/infra/webSocket/components/send-message.vue';
import { useWebSocketTest } from '#/views/infra/webSocket/composables/use-websocket-test';

const stubs = vi.hoisted(() => ({
  broadcast: vi.fn(),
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
vi.mock('#/api/error-feedback', () => ({ notifyError: vi.fn() }));
vi.mock('element-plus', async () => {
  const actual =
    await vi.importActual<typeof import('element-plus')>('element-plus');
  return {
    ...actual,
    ElMessage: {
      error: vi.fn(),
      info: stubs.info,
      success: stubs.success,
      warning: stubs.warning,
    },
  };
});

class ControllableSocket extends EventTarget {
  static instances: ControllableSocket[] = [];
  closed = false;
  constructor(readonly url: string) {
    super();
    ControllableSocket.instances.push(this);
  }
  close() {
    this.closed = true;
  }
  emitClose(code: number) {
    this.dispatchEvent(Object.assign(new Event('close'), { code }));
  }
  emitOpen() {
    this.dispatchEvent(new Event('open'));
  }
  send() {}
}

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.stubEnv('VITE_WEBSOCKET_ENABLED', 'true');
  vi.stubEnv('VITE_WEBSOCKET_PATH', '/api/ws');
  vi.stubGlobal('WebSocket', ControllableSocket);
  vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(true);
  vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
  ControllableSocket.instances = [];
  const session = new SessionCoordinator({
    expire: async () => {},
    lock: (run) => run(),
    read: () => ({ generation: 'g1', userId: '1', token: 'token-1' }),
    refresh: async () => ({ accessToken: 'token-1', userId: '1' }),
    subscribe: () => () => {},
    write: () => {},
  });
  stubs.session.mockReturnValue(session);
  cleanups.push(() => session.dispose());
  stubs.status.mockResolvedValue({
    active_connections: 2,
    enabled: true,
    login_required: true,
    path: '/api/ws',
    sender_type: 'local',
  });
});

afterEach(() => {
  for (const fn of cleanups.splice(0).reverse()) fn();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

async function mountConsole() {
  let ctx!: ReturnType<typeof useWebSocketTest>;
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp({
    setup() {
      ctx = useWebSocketTest();
      return () =>
        h('div', [
          h(ControlPanel, { context: ctx }),
          h(SendMessage, { context: ctx }),
          h(ReceiveMessage, { context: ctx }),
        ]);
    },
  });
  const pinia = createPinia();
  useAccessStore(pinia).setAccessCodes([
    'infra:websocket:query',
    'infra:websocket:send',
  ]);
  app.use(pinia);
  await setupI18n(app);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return { ctx, host };
}

function findButtonByText(host: HTMLElement, text: string) {
  return Array.from(host.querySelectorAll<HTMLButtonElement>('button')).find(
    (button) => button.textContent?.trim() === text,
  );
}

it('进入页面即查询真实服务状态，图标不用 UnoCSS 类，地址栏单一且复制不含中文注释', async () => {
  // 保持票据握手挂起，验证未收到 connect 事件前就能查出真实后端状态。
  stubs.ticket.mockReturnValue(new Promise(() => {}));
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });

  const { host } = await mountConsole();

  await vi.waitFor(() => {
    expect(stubs.status).toHaveBeenCalledTimes(1);
    expect(host.textContent).toContain('/api/ws');
  });
  expect(host.textContent).toContain('开启');
  expect(host.querySelectorAll('[class*="i-ant-design:"]')).toHaveLength(0);

  const urlInputs = Array.from(
    host.querySelectorAll<HTMLInputElement>('input.el-input__inner[readonly]'),
  );
  expect(urlInputs).toHaveLength(1);
  expect(urlInputs[0]!.value).toBe('ws://localhost:3000/api/ws?audience=infra');
  expect(urlInputs[0]!.value).not.toContain('票据握手');

  const copyButton = host.querySelector<HTMLButtonElement>('button.is-circle');
  expect(copyButton).toBeTruthy();
  copyButton!.click();
  await vi.waitFor(() => {
    expect(writeText).toHaveBeenCalledExactlyOnceWith(
      'ws://localhost:3000/api/ws?audience=infra',
    );
  });
});

it('取票中、连接中和退避重连中都能点击断开中止连接', async () => {
  let resolveTicket!: (value: { expiresAtMs: number; ticket: string }) => void;
  stubs.ticket.mockImplementation(
    () =>
      new Promise((resolve) => {
        resolveTicket = resolve;
      }),
  );

  const { ctx, host } = await mountConsole();
  await vi.waitFor(() => expect(ctx.wsStatus.value).toBe('ticket'));

  // 1. 取票中可断开
  const disconnectBtn = () => findButtonByText(host, '断开')!;
  expect(disconnectBtn().disabled).toBe(false);
  disconnectBtn().click();
  await nextTick();
  expect(ctx.wsStatus.value).toBe('idle');

  // 2. 连接中可断开
  ctx.connectWebSocket();
  await vi.waitFor(() => expect(ctx.wsStatus.value).toBe('ticket'));
  resolveTicket({ expiresAtMs: Date.now() + 60_000, ticket: 'ticket-2' });
  await vi.waitFor(() => expect(ctx.wsStatus.value).toBe('connecting'));
  expect(disconnectBtn().disabled).toBe(false);
  disconnectBtn().click();
  await nextTick();
  expect(ctx.wsStatus.value).toBe('idle');
  expect(ControllableSocket.instances.at(-1)?.closed).toBe(true);

  // 3. 重连退避中可断开
  stubs.ticket.mockResolvedValue({
    expiresAtMs: Date.now() + 60_000,
    ticket: 'ticket-3',
  });
  ctx.connectWebSocket();
  await vi.waitFor(() => expect(ctx.wsStatus.value).toBe('connecting'));
  ControllableSocket.instances.at(-1)!.emitClose(1006);
  await vi.waitFor(() => expect(ctx.wsStatus.value).toBe('backoff'));
  expect(disconnectBtn().disabled).toBe(false);
  disconnectBtn().click();
  await nextTick();
  expect(ctx.wsStatus.value).toBe('idle');
});

it('界面展示普通消息内容，协议错误帧不把原始错误正文渲染进收发日志面板', async () => {
  stubs.ticket.mockResolvedValue({
    expiresAtMs: Date.now() + 60_000,
    ticket: 'ui-ticket',
  });
  const { ctx, host } = await mountConsole();
  await vi.waitFor(() => expect(ctx.wsStatus.value).toBe('connecting'));
  const socket = ControllableSocket.instances.at(-1)!;
  socket.emitOpen();
  await vi.waitFor(() => expect(ctx.isConnected.value).toBe(true));

  const normalText = `NORMAL_${crypto.randomUUID()}`;
  const beforeLogs = ctx.receivedLogs.value.length;
  socket.dispatchEvent(
    new MessageEvent('message', {
      data: JSON.stringify({
        payload: { content: normalText },
        timestamp: Date.now(),
        type: 'infra-message',
      }),
    }),
  );
  const errorSecret = `SECRET_${crypto.randomUUID()}`;
  socket.dispatchEvent(
    new MessageEvent('message', {
      data: JSON.stringify({
        payload: { code: 400, message: errorSecret },
        timestamp: Date.now(),
        type: 'error',
      }),
    }),
  );
  await vi.waitFor(() =>
    expect(ctx.receivedLogs.value.length).toBeGreaterThanOrEqual(
      beforeLogs + 2,
    ),
  );
  await nextTick();

  expect(host.textContent).toContain(normalText);
  expect(host.textContent).toContain('收到 WebSocket 协议错误（错误码 400）');
  expect(host.textContent).not.toContain(errorSecret);
});
