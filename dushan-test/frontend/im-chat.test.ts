import { describe, expect, it, vi } from 'vitest';

import { menusToRoutes } from '#/router/menu-adapter';

import {
  openDirect,
  sendMessage,
} from '../../dushan-frontend/apps/web-ele/src/api/im';
import {
  createWindow,
  matchesReceipt,
  mergeHistory,
  noteTarget,
} from '../../dushan-frontend/apps/web-ele/src/services/im/history';

const post = vi.hoisted(() => vi.fn());
vi.mock('#/api/request', () => ({ requestClient: { post } }));

function item(n: bigint) {
  return {
    messageId: String(n + 5n),
    senderId: '1',
    seq: String(n),
    text: String.raw`  <b>😄</b>\n`,
    createTime: '2026-01-01T00:00:01',
  };
}
function batch(start: bigint, count: number, last: bigint) {
  return {
    items: Array.from({ length: count }, (_, index) =>
      item(start + BigInt(index)),
    ),
    lastSeq: String(last),
  };
}

describe('员工单聊', () => {
  it('快照期间的乱序提示不跳号，补三批后仍可向前加载', () => {
    const state = createWindow();
    const start = 9_007_199_254_740_993n;
    noteTarget(state, String(start + 102n));
    noteTarget(state, String(start + 2n));
    expect(mergeHistory(state, batch(start, 2, start + 1n))).toBe(true);
    expect(state.high).toBe(start + 1n);
    expect(state.target).toBe(start + 102n);
    for (const [offset, size] of [
      [2, 50],
      [52, 50],
      [102, 1],
    ] as const) {
      expect(
        mergeHistory(state, batch(start + BigInt(offset), size, start + 102n)),
      ).toBe(true);
    }
    expect(mergeHistory(state, batch(start - 2n, 2, start + 102n), true)).toBe(
      true,
    );
    expect(mergeHistory(state, batch(start + 102n, 1, start + 102n))).toBe(
      true,
    );
    expect(state.high).toBe(start + 102n);
    expect(state.items).toEqual(batch(start - 2n, 105, start + 102n).items);
  });
  it('缺号和提前空批保留连续水位，补齐后再前进', () => {
    const state = createWindow();
    expect(mergeHistory(state, batch(1n, 0, 0n))).toBe(true);
    expect(mergeHistory(state, batch(2n, 1, 2n))).toBe(false);
    expect(mergeHistory(state, batch(1n, 0, 2n))).toBe(false);
    expect(state.high).toBe(0n);
    expect(state.items).toHaveLength(0);
    expect(mergeHistory(state, batch(1n, 2, 2n))).toBe(true);
    expect(state.high).toBe(2n);
  });
  it('只确认本人、原键、原会话和原文匹配的消息', () => {
    const row = item(1n);
    const request = {
      requestId: crypto.randomUUID(),
      conversationId: '2',
      text: row.text,
    };
    const receipt = { ...request, ...row };
    expect(matchesReceipt(request, receipt, [row], '1')).toBe(true);
    expect(matchesReceipt(request, receipt, [row], '2')).toBe(false);
    expect(
      matchesReceipt(
        { ...request, text: row.text.trim() },
        receipt,
        [row],
        '1',
      ),
    ).toBe(false);
    expect(
      matchesReceipt(request, { ...receipt, conversationId: '3' }, [row], '1'),
    ).toBe(false);
    expect(
      matchesReceipt(
        request,
        { ...receipt, requestId: crypto.randomUUID() },
        [row],
        '1',
      ),
    ).toBe(false);
  });
  it('开聊和发送均传递取消信号且禁止认证重放', async () => {
    const config = { signal: new AbortController().signal };
    const request = {
      requestId: crypto.randomUUID(),
      conversationId: '2',
      text: 'test',
    };
    await openDirect('3', config);
    await sendMessage(request, config);
    expect(post).toHaveBeenCalledWith(
      '/im/conversation/open-direct',
      { peerId: '3' },
      { ...config, allowAuthReplay: false },
    );
    expect(post).toHaveBeenCalledWith('/im/message/send', request, {
      ...config,
      allowAuthReplay: false,
    });
  });
});

it('只翻译默认协作和消息菜单，保留改名和同名的其他页面', () => {
  const titles = (group: string, page: string) => {
    const routes = menusToRoutes(
      [
        {
          id: '10000000400001',
          kind: 'group',
          title: group,
          order: 1,
          path: '/im',
          children: [
            {
              id: '10000000400101',
              kind: 'page',
              title: page,
              order: 1,
              path: 'chat',
              children: [],
            },
            {
              id: '42',
              kind: 'page',
              title: '消息',
              order: 2,
              path: 'other',
              children: [],
            },
          ],
        },
      ],
      {
        '../views/_core/fallback/coming-soon.vue': async () => ({
          default: {},
        }),
      },
      { RouterView: async () => ({}) },
      new Set(),
    );
    return [
      routes[0]!.meta!.title,
      ...routes[0]!.children!.map((child) => child.meta!.title),
    ];
  };
  expect(titles('协作', '消息')).toEqual([
    'page.im.group',
    'page.im.title',
    '消息',
  ]);
  expect(titles('办公', '交流')).toEqual(['办公', '交流', '消息']);
});
