import { createApp } from 'vue';

import { afterAll, afterEach, beforeEach, expect, it, vi } from 'vitest';

import * as realtimeModule from '#/services/realtime';
import { SessionCoordinator } from '#/services/session/coordinator';
import {
  buildSocketUrl,
  classifySocketClose,
} from '#/services/websocket/connection';
import { socketProtocol } from '#/services/websocket/protocol';

const notifySpy = vi.hoisted(() => vi.fn());
vi.mock('element-plus', () => ({
  ElNotification: notifySpy,
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

type SummaryFn = (html: string, maxLength?: number) => string;

function getSummaryFn(): SummaryFn {
  const fn = (
    realtimeModule as { extractNotificationSummary?: SummaryFn }
  ).extractNotificationSummary;
  expect(typeof fn).toBe('function');
  return fn!;
}

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.useFakeTimers();
  sessionStorage.clear();
  notifySpy.mockReset();
  delete (window as { __d17XssProbe?: boolean }).__d17XssProbe;
});

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
  vi.useRealTimers();
  vi.restoreAllMocks();
  delete (window as { __d17XssProbe?: boolean }).__d17XssProbe;
});

function createRealtimeFixture(content: string, title = '系统维护通知') {
  let snapshot = {
    generation: 'gen-1',
    userId: '1' as null | string,
    token: 'token-1' as null | string,
  };
  const session = new SessionCoordinator({
    read: () => snapshot,
    write: (next) => {
      snapshot = { ...next };
    },
    refresh: async () => ({ accessToken: 'token-2', userId: '1' }),
    expire: async () => {},
    lock: (operation) => operation(),
    subscribe: () => () => {},
  });
  const app = createApp({ render: () => null });
  const realtime = realtimeModule.installRealtime({
    app,
    environment: { enabled: 'true', path: '/api/ws' },
    namespace: 'd17-test',
    origin: 'https://example.com',
    ports: {
      buildUrl: (base, ticket) => buildSocketUrl(base, ticket, 'system'),
      classifyClose: classifySocketClose,
      getTicket: () => new Promise(() => {}),
      notifications: {
        list: vi.fn(async () => ({
          items: [
            {
              content,
              createTime: '2026-12-08T00:00:00Z',
              id: 'msg-1',
              isRead: false,
              title,
            },
          ],
          total: 1,
        })),
        read: vi.fn(async () => {}),
        readAll: vi.fn(async () => {}),
        unread: vi.fn(async () => 1),
      },
      onError: vi.fn(),
      protocol: socketProtocol,
    },
    session,
  });
  expect(realtime).toBeDefined();
  cleanups.push(() => {
    realtime?.dispose();
    session.dispose();
  });
  return realtime!;
}

it('HTML 摘要函数剥离富文本标签、脚本与样式并输出干净纯文本', () => {
  const extractSummary = getSummaryFn();

  const html =
    '<script>window.__d17XssProbe = true; alert("head")</script>' +
    '<p>E2E-通知安全正文</p>' +
    '<script>window.__d17XssProbe = true; alert(1)</script>' +
    '<style>.secret { color: red; }</style>' +
    '<img class="vben-tiptap__image" src="x" onerror="window.__d17XssProbe = true">' +
    '<p>第一行<br>第二行&nbsp;&amp;&nbsp;结束</p>';

  const summary = extractSummary(html);

  expect(summary).toBe('E2E-通知安全正文 第一行 第二行 & 结束');
  expect(summary).not.toContain('<p>');
  expect(summary).not.toContain('<img');
  expect(summary).not.toContain('<script');
  expect(summary).not.toContain('alert(');
  expect(summary).not.toContain('.secret');
  expect((window as { __d17XssProbe?: boolean }).__d17XssProbe).toBeUndefined();
});

it('HTML 摘要函数对超长正文按长度截断，纯图片或空内容返回空串', () => {
  const extractSummary = getSummaryFn();

  const longHtml = `<p>${'通知正文内容'.repeat(30)}</p>`;
  const defaultSummary = extractSummary(longHtml);
  expect(defaultSummary.endsWith('…')).toBe(true);
  expect(Array.from(defaultSummary).length).toBeLessThanOrEqual(121);

  const customSummary = extractSummary('<p>一二三四五六七八九十</p>', 5);
  expect(customSummary).toBe('一二三四五…');

  expect(extractSummary('<p><img src="https://example.com/a.png"></p>')).toBe(
    '',
  );
  expect(extractSummary('   ')).toBe('');
});

it('WebSocket 实时到达富文本通知时，弹窗展示纯文本摘要且详情保留完整富文本', async () => {
  const rawHtml =
    '<p>E2E-N2-富文本安全验证</p>' +
    '<script>alert(1)</script>' +
    '<img class="vben-tiptap__image" src="x" onerror="alert(1)">' +
    '<p>正常正文结尾</p>';
  const realtime = createRealtimeFixture(rawHtml, '实时安全公告');

  const added = await realtime.notifications.handle({
    payload: { messageId: 'msg-1' },
    requestId: 'req-1',
    timestamp: Date.now(),
    type: 'notification',
  });

  expect(added).toBe(true);
  expect(notifySpy).toHaveBeenCalledOnce();
  const payload = notifySpy.mock.calls[0]![0] as {
    dangerouslyUseHTMLString?: boolean;
    message: string;
    title: string;
    type: string;
  };
  expect(payload.title).toBe('实时安全公告');
  expect(payload.type).toBe('info');
  expect(payload.dangerouslyUseHTMLString).toBeUndefined();
  expect(payload.message).toBe('E2E-N2-富文本安全验证 正常正文结尾');
  expect(payload.message).not.toContain('<p>');
  expect(payload.message).not.toContain('<img');
  expect(payload.message).not.toContain('alert(1)');

  // 通知中心详情仍保留原始富文本，交由详情安全渲染组件展示
  expect(realtime.notifications.notifications[0]?.content).toBe(rawHtml);
});

it('WebSocket 实时到达超长富文本通知时，弹窗正文截断在摘要长度内', async () => {
  const longText = '超长系统通知正文'.repeat(30);
  const rawHtml = `<p>${longText}</p>`;
  const realtime = createRealtimeFixture(rawHtml, '超长公告');

  await realtime.notifications.handle({
    payload: { messageId: 'msg-1' },
    requestId: 'req-long-1',
    timestamp: Date.now(),
    type: 'notification',
  });

  expect(notifySpy).toHaveBeenCalledOnce();
  const payload = notifySpy.mock.calls[0]![0] as { message: string };
  expect(payload.message).not.toContain('<p>');
  expect(payload.message.endsWith('…')).toBe(true);
  expect(Array.from(payload.message).length).toBeLessThanOrEqual(121);
});
