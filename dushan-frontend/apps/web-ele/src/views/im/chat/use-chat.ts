import type { Conversation, Receipt, SendRequest } from '#/api/im';
import type {
  UserSelectPorts,
  UserValue,
} from '#/components/user-select/selection';
import type { MessageWindow } from '#/services/im/history';

import {
  computed,
  onDeactivated,
  onMounted,
  onScopeDispose,
  reactive,
  ref,
  watch,
} from 'vue';

import { useAccess } from '@vben/access';
import { z } from '@vben/common-ui';
import { useUserStore } from '@vben/stores';

import { ElMessage } from 'element-plus';

import { BusinessError } from '#/api/business-error';
import { notifyError } from '#/api/error-feedback';
import {
  history,
  listConversations,
  openDirect,
  sendMessage,
  sendResult,
} from '#/api/im';
import { parseUsers } from '#/components/user-select/selection';
import { $t } from '#/locales';
import {
  createWindow,
  imPendingKey,
  matchesReceipt,
  mergeHistory,
  noteTarget,
} from '#/services/im/history';
import { readRealtimeConfig } from '#/services/realtime';
import { getWebSocketTicket } from '#/services/realtime-ports';
import { SessionChangedError } from '#/services/session/coordinator';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';
import { createUserSelectPorts } from '#/services/user-select/ports';
import {
  buildSocketUrl,
  classifySocketClose,
  defaultSocketPolicy,
  SocketConnection,
} from '#/services/websocket/connection';
import { socketProtocol } from '#/services/websocket/protocol';

import { useConnectionTag } from '../use-connection-tag';

interface Pending {
  notFound?: boolean;
  receipt?: Receipt;
  request: SendRequest;
  state: 'checking' | 'failed' | 'sending' | 'unknown';
}

interface Chat extends MessageWindow {
  summary: Conversation;
  draft: string;
  syncing: boolean;
  incomplete: boolean;
  verifying: boolean;
  pending: Map<string, Pending>;
}
const positiveId = z
  .string()
  .regex(/^[1-9][0-9]{0,18}$/)
  .refine((value) => BigInt(value) <= 9_223_372_036_854_775_807n);
const hint = z.object({ conversationId: positiveId, seq: positiveId }).strict();

const pendingSnapshot = z.object({
  account: positiveId,
  generation: z.string(),
  chats: z.array(
    z.object({
      summary: z.object({
        conversationId: positiveId,
        peerId: positiveId,
        peerNickname: z.string(),
        lastSeq: z.union([z.literal('0'), positiveId]),
      }),
      requests: z.array(
        z.object({ requestId: z.string().uuid(), text: z.string() }),
      ),
    }),
  ),
});

export function useChat() {
  const operation = useSessionOperation();
  const { hasAccessByCodes } = useAccess();
  const allowed = computed(() => hasAccessByCodes(['im:chat:use']));
  const info = useUserStore().userInfo;
  if (!info || typeof info.userId !== 'string') throw new SessionChangedError();
  const account = info.userId;
  const session = getSession();
  const lifetime = new AbortController();
  // IM 自行展示无权限页，其他业务错误仍交给统一提示。
  const config = {
    ...operation.config,
    errorMessageMode: 'form' as const,
    signal: lifetime.signal,
  };
  let targetController = new AbortController();
  const targetConfig = () => ({
    ...config,
    signal: targetController.signal,
  });
  const picker = ref(false);
  const base = createUserSelectPorts();
  const ports: UserSelectPorts = {
    ...base,
    async users(query, signal) {
      const page = parseUsers(await base.users(query, signal));
      const items = page.items.filter((person) => person.id !== account);
      // 后端按包含本人的集合分页，缩小总数会使最后一页无法到达。
      return { items, total: page.total };
    },
  };
  const chats = new Map<string, Chat>();
  const hints = new Map<string, string>();
  const current = ref<Chat>();
  const list = ref<Conversation[]>([]);
  const total = ref(0);
  const pages = ref(1);
  const fetching = ref(false);
  const unavailable = ref(false);
  const syncError = ref(false);
  let refreshAgain = false;
  let timer: number;
  const active = () =>
    !lifetime.signal.aborted && operation.isCurrent() && allowed.value;
  const realtime = readRealtimeConfig(
    {
      enabled: import.meta.env.VITE_WEBSOCKET_ENABLED,
      path: import.meta.env.VITE_WEBSOCKET_PATH,
    },
    window.location.origin,
  );
  const socket =
    realtime.enabled && allowed.value
      ? new SocketConnection({
          baseUrl: realtime.url,
          buildUrl: (url, ticket) => buildSocketUrl(url, ticket, 'im'),
          getTicket: async (signal) => {
            if (!active()) throw new SessionChangedError();
            return getWebSocketTicket('im', signal);
          },
          classifyClose: classifySocketClose,
          protocol: socketProtocol,
          session,
          policy: defaultSocketPolicy,
          onError: () => {
            syncError.value = true;
          },
        })
      : undefined;
  const { connectionTag } = useConnectionTag(socket);
  const count = computed(() =>
    current.value ? [...current.value.draft].length : 0,
  );
  // 已发出但结果未知的请求按原键保留，核对期间仍能编辑下一条。
  const blocking = computed(
    () =>
      current.value &&
      [...current.value.pending.values()].find(
        (item) => item.state === 'sending' || item.state === 'failed',
      ),
  );
  const canSend = computed(
    () =>
      !!current.value &&
      current.value.loaded &&
      !current.value.verifying &&
      !blocking.value &&
      count.value <= 2000 &&
      current.value.draft.trim().length > 0 &&
      !current.value.draft.includes('\0') &&
      allowed.value,
  );

  function warnPending(event: BeforeUnloadEvent) {
    if (!active() || ![...chats.values()].some((chat) => chat.pending.size > 0))
      return;
    event.preventDefault();
    event.returnValue = true;
  }
  // 仅在离开文档时临时交接待核对请求。普通草稿、历史和令牌不写入。
  function savePending() {
    if (!active()) return;
    const groups = [...chats.values()]
      .filter((chat) => chat.pending.size > 0)
      .map(({ summary, pending }) => ({
        summary,
        requests: [...pending.values()].map(({ request }) => ({
          requestId: request.requestId,
          text: request.text,
        })),
      }));
    if (groups.length > 0)
      sessionStorage.setItem(
        imPendingKey,
        JSON.stringify({
          account,
          generation: operation.config.__session.generation,
          chats: groups,
        }),
      );
  }
  function restorePending() {
    const value = sessionStorage.getItem(imPendingKey);
    if (value === null) return;
    sessionStorage.removeItem(imPendingKey);
    const snapshot = pendingSnapshot.parse(JSON.parse(value));
    if (
      snapshot.account !== account ||
      snapshot.generation !== operation.config.__session.generation
    )
      return;
    for (const { summary, requests } of snapshot.chats) {
      const chat = remember(summary);
      // 空会话不会进入列表。重新获准读取历史后才能展示待核对正文。
      chat.verifying = true;
      for (const request of requests) {
        chat.pending.set(request.requestId, {
          request: { ...request, conversationId: summary.conversationId },
          state: 'unknown',
        });
      }
      if (!current.value) current.value = chat;
    }
  }
  function stop() {
    if (lifetime.signal.aborted) return;
    lifetime.abort();
    targetController.abort();
    operation.changeTarget();
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', resume);
    window.removeEventListener('online', resume);
    window.removeEventListener('beforeunload', warnPending);
    window.removeEventListener('pagehide', savePending);
    unsubscribe();
    socket?.dispose();
    picker.value = false;
    current.value = undefined;
    list.value = [];
    chats.clear();
    hints.clear();
  }
  function rejected(error: unknown, chat?: Chat) {
    if (!active()) return true;
    if (error instanceof BusinessError && error.code === 1_004_007) {
      unavailable.value = true;
      stop();
      return true;
    }
    if (error instanceof BusinessError) notifyError(error);
    if (
      chat &&
      error instanceof BusinessError &&
      error.code === 1_005_001_001
    ) {
      const id = chat.summary.conversationId;
      chats.delete(id);
      hints.delete(id);
      list.value = list.value.filter((row) => row.conversationId !== id);
      if (current.value === chat) {
        changeTarget();
        current.value = undefined;
      }
      void refreshList();
      return true;
    }
    return false;
  }
  function changeTarget() {
    const old = current.value;
    if (old) {
      old.syncing = false;
      for (const item of old.pending.values()) {
        if (item.state === 'checking' || item.state === 'sending')
          item.state = 'unknown';
      }
    }
    targetController.abort();
    targetController = new AbortController();
    operation.changeTarget();
  }
  function remember(summary: Conversation) {
    const id = summary.conversationId;
    let chat = chats.get(id);
    if (!chat) {
      chat = reactive<Chat>({
        ...createWindow(),
        summary,
        draft: '',
        syncing: false,
        incomplete: false,
        verifying: false,
        pending: new Map(),
      });
      chats.set(id, chat);
    }
    chat.summary = summary;
    noteTarget(chat, summary.lastSeq);
    const seq = hints.get(id);
    if (seq !== undefined) noteTarget(chat, seq);
    hints.delete(id);
    return chat;
  }
  function verify(chat: Chat) {
    for (const [id, { request, receipt }] of chat.pending) {
      if (!receipt || BigInt(receipt.seq) > chat.high) continue;
      if (matchesReceipt(request, receipt, chat.items, account))
        chat.pending.delete(id);
      else chat.incomplete = true;
    }
  }
  async function sync(chat: Chat, earlier = false) {
    if (!active() || current.value !== chat || chat.syncing) return;
    const valid = operation.bindTarget();
    chat.syncing = true;
    try {
      do {
        const first = chat.items[0];
        const cursor: { afterSeq?: string; beforeSeq?: string } = {};
        if (earlier && first) cursor.beforeSeq = first.seq;
        else if (chat.loaded) cursor.afterSeq = String(chat.high);
        const batch = await history(
          chat.summary.conversationId,
          cursor,
          targetConfig(),
        );
        if (!valid()) return;
        if (!mergeHistory(chat, batch, earlier)) {
          chat.incomplete = true;
          return;
        }
        earlier = false;
      } while (chat.high < chat.target);
      chat.incomplete = false;
      chat.verifying = false;
      verify(chat);
    } catch (error) {
      if (valid() && !rejected(error, chat)) chat.incomplete = true;
    } finally {
      if (valid()) chat.syncing = false;
    }
  }
  function submitted(chat: Chat, pending: Pending, receipt: Receipt) {
    pending.state = 'unknown';
    if (
      receipt.requestId !== pending.request.requestId ||
      receipt.conversationId !== pending.request.conversationId
    ) {
      chat.incomplete = true;
      return;
    }
    pending.receipt = receipt;
    noteTarget(chat, receipt.seq);
    verify(chat);
    if (chat.high < chat.target) void sync(chat);
    void refreshList();
  }
  async function check(chat: Chat, pending: Pending) {
    if (!active() || current.value !== chat || pending.state !== 'unknown')
      return;
    const valid = operation.bindTarget();
    pending.state = 'checking';
    pending.notFound = false;
    try {
      const result = await sendResult(
        pending.request.requestId,
        targetConfig(),
      );
      if (!valid()) return;
      if (result === null) {
        // 查空时原请求仍可能在提交，只允许用户主动按原键重试。
        pending.state = 'unknown';
        pending.notFound = !pending.receipt;
      } else submitted(chat, pending, result);
    } catch (error) {
      if (valid() && !rejected(error, chat)) pending.state = 'unknown';
    }
  }
  async function send(retry?: Pending) {
    const chat = current.value;
    if (!active() || !chat || chat.verifying) return;
    let pending = blocking.value;
    if (retry) {
      if (
        pending ||
        retry.state !== 'unknown' ||
        !retry.notFound ||
        chat.pending.get(retry.request.requestId) !== retry
      )
        return;
      pending = retry;
    } else if (!canSend.value && pending?.state !== 'failed') return;
    if (!navigator.onLine) {
      ElMessage.warning($t('page.im.offlineSend'));
      return;
    }
    if (pending) {
      pending.state = 'sending';
      pending.notFound = false;
    } else {
      pending = reactive<Pending>({
        request: {
          conversationId: chat.summary.conversationId,
          requestId: crypto.randomUUID(),
          text: chat.draft,
        },
        state: 'sending',
      });
      chat.pending.set(pending.request.requestId, pending);
      chat.draft = '';
    }
    const valid = operation.bindTarget();
    try {
      const receipt = await sendMessage(pending.request, targetConfig());
      if (valid()) submitted(chat, pending, receipt);
    } catch (error) {
      if (!valid() || rejected(error, chat)) return;
      if (error instanceof BusinessError && error.code === 1_005_002_000) {
        chat.draft = pending.request.text;
        chat.pending.delete(pending.request.requestId);
      } else if (
        error instanceof BusinessError &&
        [
          400, 422, 429, 901, 1_004_001, 1_004_002, 1_004_003, 1_004_004,
          1_004_005, 1_004_006, 1_004_008,
        ].includes(error.code)
      ) {
        pending.state = 'failed';
      } else {
        pending.state = 'unknown';
        void check(chat, pending);
      }
    }
  }
  function select(summary: Conversation) {
    if (!active()) return;
    const chat = remember(summary);
    if (chat !== current.value) {
      changeTarget();
      current.value = chat;
    }
    void sync(chat);
    for (const pending of chat.pending.values()) void check(chat, pending);
  }
  async function open(value: UserValue) {
    if (!active() || typeof value !== 'string' || value === account) return;
    const valid = operation.bindTarget();
    try {
      const summary = await openDirect(value, targetConfig());
      if (valid()) select(summary);
    } catch (error) {
      if (valid() && !rejected(error))
        notifyError(error, $t('page.im.openFailed'));
    }
  }
  async function refreshList() {
    if (!active()) return;
    if (fetching.value) {
      refreshAgain = true;
      return;
    }
    fetching.value = true;
    try {
      // 空会话不入榜。清理只能依据本轮开始时已非空且水位未变的对象。
      const candidates = new Map<Chat, bigint>();
      for (const chat of chats.values()) {
        if (chat.high > 0n) candidates.set(chat, chat.high);
      }
      const entries = new Map<string, Conversation>();
      for (let page = 1; page <= pages.value; page++) {
        const result = await listConversations(page, config);
        if (!active() || refreshAgain) return;
        total.value = result.total;
        for (const summary of result.items) {
          entries.set(summary.conversationId, summary);
          const chat = chats.get(summary.conversationId);
          if (chat) {
            remember(summary);
            if (chat === current.value && chat.high < chat.target)
              void sync(chat);
          }
        }
        if (entries.size >= total.value) break;
      }
      list.value = [...entries.values()];
      if (entries.size === total.value) {
        for (const [chat, high] of candidates) {
          const id = chat.summary.conversationId;
          if (entries.has(id) || chats.get(id) !== chat || chat.high !== high)
            continue;
          if (chat === current.value) {
            // 完整列表已缺项，先让旧响应失效，重新获准读取后才显示。
            chat.verifying = true;
            changeTarget();
            void sync(chat);
          } else {
            chats.delete(id);
          }
        }
      }
      syncError.value = false;
      if (!current.value && list.value[0]) select(list.value[0]);
    } catch (error) {
      if (!rejected(error)) syncError.value = true;
    } finally {
      fetching.value = false;
      if (refreshAgain && active()) {
        refreshAgain = false;
        void refreshList();
      }
    }
  }
  function reconcile() {
    if (!active()) return;
    void refreshList();
    const chat = current.value;
    if (chat) {
      void sync(chat);
      for (const pending of chat.pending.values()) void check(chat, pending);
    }
  }
  function resume() {
    if (document.visibilityState === 'visible') reconcile();
  }
  const unsubscribe = session.subscribe((next, prev) => {
    if (next.generation !== prev.generation) stop();
  });
  watch(allowed, (value) => {
    if (!value) stop();
  });
  onMounted(() => {
    if (!active()) return;
    restorePending();
    socket?.on('im-message', (message) => {
      if (!active()) return;
      const { conversationId, seq } = hint.parse(message.payload);
      const chat = chats.get(conversationId);
      if (chat) {
        noteTarget(chat, seq);
        if (current.value === chat && chat.high < chat.target) void sync(chat);
      } else {
        const old = hints.get(conversationId);
        if (old === undefined || BigInt(seq) > BigInt(old))
          hints.set(conversationId, seq);
      }
      if (
        !chat ||
        current.value !== chat ||
        list.value[0]?.conversationId !== conversationId
      )
        void refreshList();
    });
    socket?.onConnected(reconcile);
    socket?.connect().catch(() => {
      syncError.value = true;
    });
    reconcile();
    timer = window.setInterval(resume, 30_000);
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('online', resume);
    window.addEventListener('beforeunload', warnPending);
    window.addEventListener('pagehide', savePending);
  });
  onDeactivated(stop);
  onScopeDispose(stop);
  return {
    account,
    allowed,
    blocking,
    canSend,
    check,
    connectionTag,
    count,
    current,
    fetching,
    list,
    open,
    pages,
    picker,
    ports,
    reconcile,
    refreshList,
    select,
    send,
    sync,
    syncError,
    total,
    unavailable,
  };
}
