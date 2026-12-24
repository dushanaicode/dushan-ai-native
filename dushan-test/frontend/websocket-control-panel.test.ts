import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { setupI18n } from '#/locales';
import { SessionCoordinator } from '#/services/session/coordinator';
import ControlPanel from '#/views/infra/webSocket/components/control-panel.vue';
import { useWebSocketTest } from '#/views/infra/webSocket/composables/use-websocket-test';

const stubs = vi.hoisted(() => ({
  broadcast: vi.fn(),
  getSimpleUserList: vi.fn(),
  info: vi.fn(),
  notifyError: vi.fn(),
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
  getSimpleUserList: stubs.getSimpleUserList,
}));
vi.mock('#/api/error-feedback', () => ({
  notifyError: stubs.notifyError,
  takeErrorMessage: (error: unknown, fallback: string) =>
    error instanceof Error && error.message ? error.message : fallback,
}));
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

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.stubEnv('VITE_WEBSOCKET_ENABLED', 'false');
  vi.stubEnv('VITE_WEBSOCKET_PATH', '/api/ws');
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
  stubs.getSimpleUserList.mockResolvedValue([
    { id: '1001', nickname: '管理员A' },
    { id: '1002', nickname: '管理员B' },
  ]);
  stubs.status.mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

async function mountControlPanel(
  accessCodes: string[] = ['infra:websocket:query', 'infra:websocket:send'],
) {
  let ctx!: ReturnType<typeof useWebSocketTest>;
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp({
    setup() {
      ctx = useWebSocketTest();
      return () => h(ControlPanel, { context: ctx });
    },
  });
  const pinia = createPinia();
  useAccessStore(pinia).setAccessCodes(accessCodes);
  app.use(pinia);
  await setupI18n(app);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return { ctx, host };
}

describe('WebSocket 调试面板默认收件人与未知状态展示', () => {
  it('加载用户列表后不自动选中首位用户，且刷新后目标消失时清空并阻止发送', async () => {
    const { ctx } = await mountControlPanel();
    await vi.waitFor(() => expect(ctx.users.value).toHaveLength(2), {
      timeout: 5000,
    });

    expect(ctx.selectedUserId.value).toBeUndefined();
    await ctx.sendToUser();
    expect(stubs.sendToUser).not.toHaveBeenCalled();

    ctx.selectedUserId.value = '1002';
    stubs.getSimpleUserList.mockResolvedValueOnce([
      { id: '1001', nickname: '管理员A' },
    ]);
    await ctx.loadUsers();
    expect(ctx.selectedUserId.value).toBeUndefined();
  });

  it('状态未加载或无查询权限时不把缺失状态伪装成否、关闭或 0', async () => {
    const { host } = await mountControlPanel(['infra:websocket:send']);
    await nextTick();

    const rows = [...host.querySelectorAll('.el-descriptions__cell')].map(
      (el) => el.textContent?.trim(),
    );
    const fullText = rows.join(' | ');
    expect(fullText).not.toContain('服务启用 | 否');
    expect(fullText).not.toContain('登录校验 | 关闭');
    expect(fullText).not.toContain('连接数 | 0');
  });

  it('状态响应缺少必需的 path 或 sender_type 字段时进入错误态而不展示已加载', async () => {
    stubs.status.mockResolvedValueOnce({
      active_connections: 2,
      enabled: true,
      login_required: true,
      path: '',
      sender_type: 'local',
    });

    const { ctx, host } = await mountControlPanel();
    await vi.waitFor(() => expect(ctx.statusLoadState.value).toBe('error'), {
      timeout: 5000,
    });
    expect(ctx.statusInfo.value).toBeUndefined();
    expect(ctx.statusLoadError.value).toMatch(/path|sender_type/);
    expect(host.querySelector('.el-alert--error')).not.toBeNull();

    stubs.status.mockResolvedValueOnce({
      active_connections: 1,
      enabled: true,
      login_required: true,
      path: '/ws',
    });
    await ctx.refreshStatus();
    expect(ctx.statusLoadState.value).toBe('error');
    expect(ctx.statusInfo.value).toBeUndefined();
  });
});
