import type { History, Receipt } from '#/api/im';

import { createApp, nextTick } from 'vue';

import { useAccessStore, useUserStore } from '@vben/stores';

import { ElMessage } from 'element-plus';
import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { BusinessError } from '#/api/business-error';
import { getSession } from '#/services/session/runtime';
import ChatPage from '#/views/im/chat/index.vue';
import * as chatModule from '#/views/im/chat/use-chat';

const api = vi.hoisted(() => ({
  history: vi.fn(),
  listConversations: vi.fn(),
  openDirect: vi.fn(),
  sendMessage: vi.fn(),
  sendResult: vi.fn(),
}));
vi.mock('#/api/im', () => api);
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('#/services/realtime', () => ({
  readRealtimeConfig: () => ({ enabled: false }),
}));
vi.mock('#/services/realtime-ports', () => ({ getWebSocketTicket: vi.fn() }));
vi.mock('#/services/user-select/ports', () => ({
  createUserSelectPorts: () => ({}),
}));
vi.mock('#/components/user-select/user-select-modal.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('@vben/common-ui', async (original) => {
  const { z } = await original<typeof import('@vben/common-ui')>();
  return {
    z,
    Page: {
      render(this: { $slots: { default: () => unknown } }) {
        return this.$slots.default();
      },
    },
  };
});

const x = {
  conversationId: '11',
  peerId: '2',
  peerNickname: '乙',
  lastSeq: '1',
};
const y = {
  conversationId: '12',
  peerId: '3',
  peerNickname: '丙',
  lastSeq: '1',
};
const first = {
  messageId: '21',
  senderId: '2',
  seq: '1',
  text: '第一条',
  createTime: '2026-01-01T00:00:01',
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: Error) => void;
  const promise = new Promise<T>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, reject, resolve };
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.resetAllMocks();
  api.listConversations.mockResolvedValue({ items: [x, y], total: 2 });
  api.history.mockImplementation(async (id, cursor) => ({
    items:
      cursor.afterSeq === undefined
        ? [{ ...first, text: id === '11' ? first.text : '其他会话' }]
        : [],
    lastSeq: '1',
  }));
  api.sendResult.mockResolvedValue(null);
});

async function mount() {
  const host = document.createElement('div');
  const create = chatModule.useChat;
  let chat!: ReturnType<typeof create>;
  const spy = vi.spyOn(chatModule, 'useChat').mockImplementation(() => {
    chat = create();
    return chat;
  });
  const app = createApp(ChatPage);
  const pinia = createPinia();
  setActivePinia(pinia);
  app.use(pinia);
  useAccessStore(pinia).setAccessCodes(['im:chat:use']);
  useUserStore(pinia).setUserInfo({
    userId: '1',
    username: 'staff',
    realName: '甲',
    roles: [],
    avatar: '',
    desc: '',
    homePath: '/im/chat',
    token: 'active',
  });
  app.mount(host);
  spy.mockRestore();
  onTestFinished(() => {
    if (host.firstChild) app.unmount();
    vi.restoreAllMocks();
  });
  await vi.waitFor(() => expect(host.querySelector('article')).toBeTruthy());
  return { chat, host, unmount: () => app.unmount() };
}

it('完整列表移除当前会话时隐藏正文，迟到的补拉不能覆盖新复核', async () => {
  const { chat, host } = await mount();
  const original = chat.current.value!;
  original.draft = '草稿';
  const old = deferred<History>();
  const fresh = deferred<History>();
  api.history
    .mockReturnValueOnce(old.promise)
    .mockReturnValueOnce(fresh.promise);
  const inflight = chat.sync(original);
  api.listConversations.mockResolvedValue({ items: [y], total: 2 });
  await chat.refreshList();
  expect(host.textContent).toContain(first.text);
  api.listConversations.mockResolvedValue({ items: [y], total: 1 });
  await chat.refreshList();
  old.resolve({
    items: [{ ...first, seq: '2', messageId: '22', text: '迟到正文' }],
    lastSeq: '2',
  });
  await inflight;
  await nextTick();
  expect(host.textContent).not.toContain('迟到正文');
  expect(host.textContent).not.toContain(first.text);
  expect(host.querySelector('textarea')).toBeNull();
  expect(original.high).toBe(1n);
  expect(chat.canSend.value).toBe(false);
  expect(api.history).toHaveBeenCalledTimes(3);
  fresh.reject(
    new BusinessError(
      { code: 1_005_001_001, data: null, error: null, message: '不可用' },
      {},
    ),
  );
  await vi.waitFor(() => expect(host.textContent).toContain('其他会话'));
  expect(chat.current.value!.draft).toBe('');
});

it('业务码 429 确认未写入，可编辑或沿用原请求号直接重试', async () => {
  const { chat, host } = await mount();
  const current = chat.current.value!;
  current.draft = '排队超时';
  api.sendMessage.mockRejectedValueOnce(
    new BusinessError(
      { code: 429, data: null, error: null, message: '稍后重试' },
      {},
    ),
  );
  await chat.send();
  await nextTick();
  const [request] = api.sendMessage.mock.calls[0]!;
  expect(api.sendResult).not.toHaveBeenCalled();
  expect(current.pending.get(request.requestId)?.state).toBe('failed');
  expect(host.textContent).toContain('page.im.edit');
  const retry = [...host.querySelectorAll('button')].find(
    (button) => button.textContent?.trim() === 'page.im.retry',
  )!;
  const row = {
    ...first,
    ...request,
    messageId: '22',
    seq: '2',
    senderId: '1',
  };
  api.history.mockResolvedValueOnce({ items: [row], lastSeq: '2' });
  api.sendMessage.mockResolvedValueOnce(row);
  retry.click();
  await vi.waitFor(() => expect(current.pending.size).toBe(0));
  expect(api.sendMessage).toHaveBeenCalledTimes(2);
  expect(api.sendMessage.mock.calls[1]![0]).toEqual(request);
  expect(api.sendResult).not.toHaveBeenCalled();
});

it('断网保留草稿，未送达的请求持续查空也能发新消息并按原键核对', async () => {
  const { chat, host } = await mount();
  const status = vi.spyOn(navigator, 'onLine', 'get').mockReturnValue(false);
  const warning = vi
    .spyOn(ElMessage, 'warning')
    .mockReturnValue({ close: vi.fn() });
  const current = chat.current.value!;
  current.draft = '保留原文';
  api.sendMessage.mockRejectedValueOnce(new TypeError('offline'));
  await chat.send();
  expect(current.draft).toBe('保留原文');
  expect(api.sendMessage).not.toHaveBeenCalled();
  expect(warning).toHaveBeenCalledOnce();
  status.mockReturnValue(true);
  await chat.send();
  const [original] = api.sendMessage.mock.calls[0]!;
  for (let index = 0; index < 3; index++) {
    chat.reconcile();
    await nextTick();
  }
  expect(api.sendResult).toHaveBeenCalledWith(
    original.requestId,
    expect.anything(),
  );
  expect(host.querySelector('textarea')!.disabled).toBe(false);
  const late = deferred<Receipt>();
  api.sendResult.mockReturnValueOnce(late.promise);
  chat.reconcile();
  current.draft = '新消息';
  expect(chat.canSend.value).toBe(true);
  api.sendMessage.mockRejectedValueOnce(new TypeError('offline'));
  await chat.send();
  expect(api.sendMessage).toHaveBeenCalledTimes(2);
  const [newer] = api.sendMessage.mock.calls[1]!;
  expect(newer.requestId).not.toBe(original.requestId);
  expect(newer.text).toBe('新消息');
  current.draft = '继续编辑';
  const row = {
    ...first,
    messageId: '22',
    seq: '2',
    text: original.text,
    senderId: '1',
  };
  api.history.mockResolvedValueOnce({ lastSeq: '2', items: [row] });
  late.resolve({
    ...row,
    requestId: original.requestId,
    conversationId: x.conversationId,
  });
  await vi.waitFor(() => expect(current.high).toBe(2n));
  api.sendResult.mockClear();
  chat.reconcile();
  expect(api.sendResult).toHaveBeenCalledExactlyOnceWith(
    newer.requestId,
    expect.anything(),
  );
  expect(current.draft).toBe('继续编辑');
  expect(api.sendMessage).toHaveBeenCalledTimes(2);
});

it.each([false, true])(
  '收到首条消息前发起的列表刷新不能删除草稿和待核对键，已有刷新排队 %s',
  async (queued) => {
    api.listConversations.mockResolvedValue({ items: [y], total: 1 });
    const { chat } = await mount();
    api.history.mockResolvedValueOnce({ items: [], lastSeq: '0' });
    chat.select({ ...x, lastSeq: '0' });
    await nextTick();
    const old = deferred<{ items: (typeof y)[]; total: number }>();
    api.listConversations.mockReturnValueOnce(old.promise);
    const pendingList = chat.refreshList();
    const current = chat.current.value!;
    api.history.mockResolvedValueOnce({ items: [first], lastSeq: '1' });
    await chat.sync(current);
    current.draft = '待核对';
    api.sendMessage.mockRejectedValueOnce(new TypeError('offline'));
    await chat.send();
    const [request] = api.sendMessage.mock.calls[0]!;
    current.draft = '新草稿';
    chat.select(y);
    api.listConversations.mockResolvedValue({ items: [x, y], total: 2 });
    if (queued) await chat.refreshList();
    old.resolve({ items: [y], total: 1 });
    await pendingList;
    if (!queued) await chat.refreshList();
    await vi.waitFor(() => expect(chat.list.value).toHaveLength(2));
    api.sendResult.mockClear();
    chat.select(x);
    expect(chat.current.value!.draft).toBe('新草稿');
    expect(api.sendResult).toHaveBeenCalledExactlyOnceWith(
      request.requestId,
      expect.anything(),
    );
  },
);

async function interruptSend() {
  const { chat, unmount } = await mount();
  chat.current.value!.draft = '  停服期间的原文😄  ';
  api.sendMessage.mockRejectedValueOnce(new TypeError('502'));
  api.sendResult.mockRejectedValueOnce(new TypeError('502'));
  await chat.send();
  const [request] = api.sendMessage.mock.calls[0]!;
  chat.current.value!.draft = '未发送的下一条';
  const leave = new Event('beforeunload', { cancelable: true });
  window.dispatchEvent(leave);
  window.dispatchEvent(new Event('pagehide'));
  unmount();
  return { leave, request };
}

it('停服中刷新后保留原文，核对为空只允许用户按原请求重试一次', async () => {
  const { leave, request } = await interruptSend();
  expect(leave.defaultPrevented).toBe(true);
  const { chat, host } = await mount();
  const current = chat.current.value!;
  expect(current.draft).toBe('');
  expect(host.textContent).toContain(request.text);
  expect(host.textContent).toContain('page.im.notFound');
  expect(api.sendResult).toHaveBeenLastCalledWith(
    request.requestId,
    expect.anything(),
  );
  expect(api.sendMessage).toHaveBeenCalledOnce();
  const button = (key: string) =>
    [...host.querySelectorAll('button')].find(
      (el) => el.textContent?.trim() === key,
    )!;
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal('navigator', { onLine: true, clipboard: { writeText } });
  onTestFinished(() => vi.unstubAllGlobals());
  vi.spyOn(ElMessage, 'success').mockReturnValue({ close: vi.fn() });
  button('page.im.copyOriginal').click();
  expect(writeText).toHaveBeenCalledWith(request.text);
  current.draft = '继续输入';
  const reply = deferred<Receipt>();
  api.sendMessage.mockReturnValueOnce(reply.promise);
  const retry = button('page.im.retryOriginal');
  retry.click();
  retry.click();
  expect(api.sendMessage).toHaveBeenCalledTimes(2);
  expect(api.sendMessage.mock.calls[1]![0]).toEqual(request);
  const row = {
    ...first,
    messageId: '22',
    seq: '2',
    senderId: '1',
    text: request.text,
  };
  api.history.mockResolvedValueOnce({ items: [row], lastSeq: '2' });
  reply.resolve({ ...row, ...request });
  await vi.waitFor(() => expect(current.pending.size).toBe(0));
  expect(current.draft).toBe('继续输入');
  expect(
    current.items.filter((item) => item.text === request.text),
  ).toHaveLength(1);
  expect(
    window.dispatchEvent(new Event('beforeunload', { cancelable: true })),
  ).toBe(true);
});

it('刷新后核对到已提交的原回执时清掉待处理项，不再发送', async () => {
  const { request } = await interruptSend();
  const row = {
    ...first,
    messageId: '22',
    seq: '2',
    senderId: '1',
    text: request.text,
  };
  api.sendResult.mockResolvedValueOnce({ ...row, ...request });
  api.history.mockResolvedValueOnce({ items: [first, row], lastSeq: '2' });
  const { chat } = await mount();
  expect(api.sendResult).toHaveBeenCalledTimes(2);
  expect(api.sendResult).toHaveBeenLastCalledWith(
    request.requestId,
    expect.anything(),
  );
  expect(chat.current.value!.pending.size).toBe(0);
  expect(chat.current.value!.items).toEqual([first, row]);
  expect(api.sendMessage).toHaveBeenCalledOnce();
});

it('同一员工重新登录后不恢复上次会话的待核对请求', async () => {
  const { request } = await interruptSend();
  const session = getSession();
  vi.spyOn(session, 'capture').mockReturnValue({
    ...session.capture(),
    generation: 'new',
  });
  const { host } = await mount();
  expect(host.textContent).not.toContain(request.text);
  expect(api.sendResult).toHaveBeenCalledOnce();
});

it('IM 拒绝由本地化页面独占提示，其余业务错误照常提示', async () => {
  const error = vi
    .spyOn(ElMessage, 'error')
    .mockReturnValue({ close: vi.fn() });
  const { chat, host } = await mount();
  const failure = (code: number, message: string) =>
    new BusinessError({ code, message, data: null, error: null }, {});
  expect(api.listConversations.mock.lastCall![1].errorMessageMode).toBe('form');
  expect(api.history.mock.lastCall![2].errorMessageMode).toBe('form');
  api.history.mockRejectedValueOnce(failure(422, '输入无效'));
  await chat.sync(chat.current.value!);
  expect(error).toHaveBeenCalledExactlyOnceWith('输入无效');
  error.mockClear();
  api.listConversations.mockRejectedValueOnce(failure(1_004_007, '缺少权限'));
  api.history.mockRejectedValueOnce(failure(1_004_007, '缺少权限'));
  chat.reconcile();
  await vi.waitFor(() => expect(host.textContent).toContain('page.im.denied'));
  expect(host.querySelector('article')).toBeNull();
  expect(host.querySelector('textarea')).toBeNull();
  expect(error).not.toHaveBeenCalled();
});
