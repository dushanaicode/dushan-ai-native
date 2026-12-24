import type {
  Agent,
  Item,
  Operation,
  Serving,
  SessionRow,
  Workbench,
} from '#/api/im/service';

import {
  computed,
  onDeactivated,
  onMounted,
  onScopeDispose,
  ref,
  shallowRef,
  watch,
} from 'vue';
import { onBeforeRouteLeave } from 'vue-router';

import { useAccess } from '@vben/access';
import { confirm, z } from '@vben/common-ui';
import { useAccessStore } from '@vben/stores';

import { BusinessError } from '#/api/business-error';
import {
  agents,
  duty,
  reply,
  serviceHistory,
  serviceId,
  serviceResult,
  transition,
  workbench,
} from '#/api/im/service';
import { $t } from '#/locales';
import { readRealtimeConfig } from '#/services/realtime';
import { getWebSocketTicket } from '#/services/realtime-ports';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';
import {
  buildSocketUrl,
  classifySocketClose,
  defaultSocketPolicy,
  SocketConnection,
} from '#/services/websocket/connection';
import { socketProtocol } from '#/services/websocket/protocol';

import { useConnectionTag } from '../use-connection-tag';

const hint = z.object({ conversationId: serviceId, seq: serviceId }).strict();
type Action = 'claim' | 'end' | 'message' | 'transfer';
interface Pending {
  action: Action;
  request: Operation;
}

export function mergeItems(
  items: Item[],
  page: Item[],
  earlier: boolean,
  lastSeq: string,
) {
  const rows = earlier ? [...page, ...items] : [...items, ...page];
  const joined: Item[] = [];
  const seen = new Map<string, string>();
  const ids = new Set<string>();
  const head = rows[0];
  if (!head) throw new Error('IM_GAP');
  let expected = BigInt(head.seq);
  for (const row of rows) {
    const key = row.kind + row.id;
    if (seen.get(row.seq) === key) continue;
    if (
      BigInt(row.seq) !== expected ||
      ids.has(key) ||
      expected > BigInt(lastSeq)
    )
      throw new Error('IM_SEQUENCE');
    seen.set(row.seq, key);
    ids.add(key);
    joined.push(row);
    expected += 1n;
  }
  if (
    (items.length === 0 && expected - 1n !== BigInt(lastSeq)) ||
    (earlier && joined.length === items.length)
  )
    throw new Error('IM_GAP');
  return joined;
}

export function useService() {
  const operation = useSessionOperation();
  const session = getSession();
  const store = useAccessStore();
  const { hasAccessByCodes } = useAccess();
  const authorized = computed(() => hasAccessByCodes(['im:service:serve']));
  const allowed = computed(() => authorized.value && !store.isLockScreen);
  const board = ref<Workbench>();
  const current = ref<Serving>();
  const items = ref<Item[]>([]);
  const draft = ref('');
  const choices = ref<Agent[]>();
  const choosing = ref(false);
  const notice = ref('');
  const pending = ref(new Map<string, Pending>());
  const checking = new Set<string>();
  let leaseVersion: number | undefined;
  let renewing: undefined | { controller: AbortController; version: number };
  let renewOnSnapshot = false;
  let recovery:
    | undefined
    | { lease: number | undefined; snapshot?: AbortSignal };
  let interrupted: typeof renewing;
  const busy = ref(false);
  const syncing = shallowRef<ReturnType<typeof syncHistory>>();
  const loading = computed(() => syncing.value !== undefined);
  const page = ref(1);
  const lifetime = new AbortController();
  let requests = new AbortController();
  let detail = new AbortController();
  let snapshot = new AbortController();
  let timer: number;
  let target = 0n;
  let selected: string | undefined;
  const active = () =>
    allowed.value && operation.isCurrent() && !lifetime.signal.aborted;
  const config = () => ({
    ...operation.config,
    signal: requests.signal,
    errorMessageMode: 'form' as const,
  });
  const realtime = readRealtimeConfig(
    {
      enabled: import.meta.env.VITE_WEBSOCKET_ENABLED,
      path: import.meta.env.VITE_WEBSOCKET_PATH,
    },
    window.location.origin,
  );
  const socket =
    realtime.enabled && authorized.value
      ? new SocketConnection({
          baseUrl: realtime.url,
          buildUrl: (url, ticket) => buildSocketUrl(url, ticket, 'im-service'),
          getTicket: (signal) => getWebSocketTicket('im-service', signal),
          classifyClose: classifySocketClose,
          protocol: socketProtocol,
          session,
          policy: defaultSocketPolicy,
          onError: () => {
            notice.value = $t('page.im.service.disconnected');
          },
        })
      : undefined;
  const { connected, connectionTag } = useConnectionTag(socket);
  const first = computed(() => items.value[0]);
  const blocked = computed(() => busy.value || !board.value);
  function isPending(action: Action, row: SessionRow) {
    const value = board.value;
    // 只有新租约的等待队列能证明旧领取不可能再提交。文字不推进版本。
    return [...pending.value.values()].some(({ action: kind, request }) => {
      if (
        kind !== action ||
        request.conversationId !== row.conversationId ||
        request.expectedVersion !== row.version
      )
        return false;
      if (
        action !== 'claim' ||
        !value?.accepting ||
        value.leaseVersion <= request.leaseVersion
      )
        return true;
      return !value.waiting.items.some(
        (entry) =>
          entry.conversationId === row.conversationId &&
          entry.version === row.version,
      );
    });
  }
  function clear() {
    detail.abort();
    detail = new AbortController();
    current.value = undefined;
    choices.value = undefined;
    choosing.value = false;
    items.value = [];
    syncing.value = undefined;
    draft.value = '';
    target = 0n;
  }
  function reset() {
    snapshot.abort();
    clear();
    board.value = undefined;
  }
  function failed(error: unknown) {
    reset();
    notice.value =
      error instanceof BusinessError
        ? error.message
        : $t('page.im.service.loadFailed');
    if (error instanceof BusinessError && error.code === 1_004_007) stop();
  }
  function sync(earlier = false) {
    const row = current.value;
    if (!row || !active()) return;
    // 切换会话或版本时 clear() 会取消并移除旧同步。恢复中的新快照可等同一份历史。
    if (syncing.value) return recovery ? syncing.value : undefined;
    syncing.value = syncHistory(row, earlier);
    return syncing.value;
  }
  async function syncHistory(row: Serving, earlier: boolean) {
    const { signal } = detail;
    try {
      let high: bigint;
      do {
        const last = items.value.at(-1);
        const cursor: { afterSeq?: string; beforeSeq?: string } = {};
        if (earlier && first.value) cursor.beforeSeq = first.value.seq;
        else if (last) cursor.afterSeq = last.seq;
        const requestedTarget = target;
        const result = await serviceHistory(row.conversationId, cursor, {
          ...config(),
          signal,
        });
        if (signal.aborted || !active()) return;
        if (result.version !== row.version) throw new Error('IM_VERSION');
        const length = items.value.length;
        items.value = mergeItems(
          items.value,
          result.items,
          earlier,
          result.lastSeq,
        );
        if (BigInt(result.lastSeq) > target) target = BigInt(result.lastSeq);
        const tail = items.value.at(-1);
        if (!tail) throw new Error('IM_GAP');
        high = BigInt(tail.seq);
        if (length === items.value.length) {
          if (high < BigInt(result.lastSeq)) throw new Error('IM_GAP');
          // 只有在途新增的提示需要立即再拉。相同旧水位交给下一次核对，避免空转。
          if (requestedTarget === target) break;
        }
        earlier = false;
      } while (high < target);
      return true;
    } catch (error) {
      if (!active() || signal.aborted) return;
      recovery = { lease: leaseVersion };
      if (error instanceof z.ZodError) {
        // 解码失败不合并整页，保留上次完整记录和补拉游标。
        notice.value = $t('page.im.service.historyInvalid');
      } else failed(error);
    } finally {
      if (!signal.aborted) syncing.value = undefined;
    }
  }
  async function syncSelection() {
    const verified = recovery?.snapshot;
    const { signal } = detail;
    if (current.value && !(await sync())) return;
    // 刷新使旧快照失效，重选使旧详情失效。两者仍匹配才能消费这次恢复。
    if (
      !recovery ||
      !verified ||
      verified.aborted ||
      signal.aborted ||
      !active()
    )
      return;
    const { lease } = recovery;
    recovery = undefined;
    if (leaseVersion !== undefined && lease === leaseVersion) await renew(true);
  }
  function select(row: Serving) {
    if (blocked.value) return;
    clear();
    selected = row.conversationId;
    current.value = row;
    target = BigInt(row.lastSeq);
    void syncSelection();
  }
  async function loadBoard(preferred?: string) {
    if (!active()) return;
    if (preferred !== undefined) selected = preferred;
    snapshot.abort();
    snapshot = new AbortController();
    const { signal } = snapshot;
    try {
      let value = await workbench(page.value, { ...config(), signal });
      if (signal.aborted || !active()) return;
      if (!value.accepting) page.value = 1;
      else if (page.value > 1) {
        const initial = await workbench(1, { ...config(), signal });
        if (signal.aborted || !active()) return;
        if (initial.leaseVersion !== value.leaseVersion || !initial.accepting)
          throw new Error('IM_LEASE');
        if (value.waiting.items.length === 0) {
          page.value = 1;
          value = initial;
        } else value.serving = initial.serving;
      }
      const previousLease = leaseVersion;
      leaseVersion = value.accepting ? value.leaseVersion : undefined;
      if (!value.accepting || previousLease !== leaseVersion) clear();
      const sameLease = previousLease === leaseVersion;
      if (renewOnSnapshot || recovery) notice.value = '';
      // 只抢占断连时仍在途的心跳。普通 HTTP 刷新不能取消后续请求。
      const replace =
        renewOnSnapshot ||
        (interrupted !== undefined &&
          interrupted === renewing &&
          interrupted.version === leaseVersion);
      renewOnSnapshot = false;
      interrupted = undefined;
      if (
        !recovery &&
        value.accepting &&
        (sameLease || previousLease === undefined) &&
        replace
      ) {
        await renew(true);
        if (signal.aborted || !active()) return;
      }
      const previous = board.value;
      if (previous && value.accepting) {
        const incoming = value.serving.items.filter(
          (item) =>
            item.startKind !== 'claim' &&
            !previous.serving.items.some(
              (old) =>
                old.conversationId === item.conversationId &&
                old.version === item.version,
            ),
        );
        if (incoming.length > 0)
          notice.value = $t('page.im.service.incoming', {
            count: incoming.length,
          });
      }
      board.value = value;
      const prior = current.value;
      const row = value.serving.items.find(
        (v) => v.conversationId === selected,
      );
      if (!row) {
        selected = undefined;
        clear();
      } else if (
        !prior ||
        row.conversationId !== prior.conversationId ||
        row.version !== prior.version
      ) {
        clear();
        current.value = row;
        target = BigInt(row.lastSeq);
      } else {
        // 昵称更新不改变会话版本，保留当前草稿和操作中的引用。
        prior.memberNickname = row.memberNickname;
        if (BigInt(row.lastSeq) > target) target = BigInt(row.lastSeq);
      }
      if (recovery) recovery.snapshot = signal;
      await syncSelection();
    } catch (error) {
      if (signal.aborted || !active()) return;
      recovery = { lease: leaseVersion };
      failed(error);
    }
  }
  // WS 在页面转入后台时也会关闭，HTTP 续租只依赖已确认的当班代次。
  async function renew(replace = false) {
    const version = leaseVersion;
    if (!active() || recovery || version === undefined) return;
    if (renewing) {
      if (!replace && renewing.version === version) return;
      renewing.controller.abort();
    }
    // 重连快照可抢占同代在途心跳。迟到的失败和 finally 只属于原请求。
    const request = { controller: new AbortController(), version };
    renewing = request;
    try {
      await duty('heartbeat', version, {
        ...config(),
        signal: request.controller.signal,
      });
    } catch (error) {
      if (!active() || renewing !== request || version !== leaseVersion) return;
      if (error instanceof BusinessError && error.code === 1_005_003_003)
        leaseVersion = undefined;
      failed(error);
    } finally {
      if (renewing === request) renewing = undefined;
    }
  }
  async function shift(action: 'offline' | 'online', version: number) {
    if (!active() || !board.value || busy.value) return;
    let shiftChanged = false;
    busy.value = true;
    const options = config();
    notice.value = '';
    try {
      await duty(action, version, options);
      if (!active() || options.signal.aborted) return;
      if (action === 'offline') {
        leaseVersion = undefined;
        clear();
      }
    } catch (error) {
      if (!active() || options.signal.aborted) return;
      shiftChanged =
        action === 'offline' &&
        error instanceof BusinessError &&
        error.code === 1_005_003_003;
      if (!shiftChanged) failed(error);
    } finally {
      if (active() && !options.signal.aborted) await loadBoard();
      busy.value = false;
    }
    if (shiftChanged && active() && !options.signal.aborted && board.value)
      notice.value = $t('page.im.service.shiftChanged');
  }
  async function loadAgents() {
    if (!active() || blocked.value || !current.value || choosing.value) return;
    const { signal } = detail;
    choosing.value = true;
    try {
      const result = await agents({ ...config(), signal });
      if (active() && !signal.aborted) choices.value = result;
    } catch (error) {
      if (active() && !signal.aborted) failed(error);
    } finally {
      if (!signal.aborted) choosing.value = false;
    }
  }
  function committed(item: Pending) {
    pending.value.delete(item.request.requestId);
    if (current.value?.conversationId === item.request.conversationId) {
      if (current.value.version !== item.request.expectedVersion) return;
      if (item.action === 'message') draft.value = '';
      if (item.action === 'end' || item.action === 'transfer') {
        selected = undefined;
        clear();
      }
    }
    notice.value = $t(`page.im.service.${item.action}Ok`);
  }
  async function check() {
    if (!active()) return;
    const options = config();
    for (const [id, item] of pending.value) {
      if (checking.has(id)) continue;
      checking.add(id);
      try {
        const result = await serviceResult(
          item.action === 'message',
          id,
          options,
        );
        if (!active() || options.signal.aborted) return;
        if (result === null) continue;
        if (
          result.requestId !== id ||
          result.conversationId !== item.request.conversationId
        )
          throw new Error('IM_RESULT');
        committed(item);
        await loadBoard();
      } catch (error) {
        if (!active() || options.signal.aborted) return;
        // 核对失败无法证明原请求已回滚，保持原号且不影响其他会话。
        if (error instanceof BusinessError && error.code === 1_004_007) {
          failed(error);
          return;
        }
        if (current.value?.conversationId === item.request.conversationId) {
          if (current.value.version !== item.request.expectedVersion) continue;
          if (
            error instanceof BusinessError &&
            [1_005_001_001, 1_005_003_003].includes(error.code)
          )
            clear();
        }
        notice.value =
          error instanceof BusinessError
            ? error.message
            : $t('page.im.service.loadFailed');
      } finally {
        checking.delete(id);
      }
    }
  }
  async function act(
    command: Exclude<Action, 'transfer'> | { targetAgentId: string },
    row: SessionRow,
  ) {
    const action = typeof command === 'string' ? command : 'transfer';
    if (
      !active() ||
      busy.value ||
      !board.value?.accepting ||
      isPending(action, row)
    )
      return;
    const request = {
      ...(typeof command === 'string' ? {} : command),
      conversationId: row.conversationId,
      expectedVersion: row.version,
      requestId: crypto.randomUUID(),
      leaseVersion: board.value.leaseVersion,
    };
    busy.value = true;
    notice.value = '';
    const item: Pending = { request, action };
    pending.value.set(request.requestId, item);
    checking.add(request.requestId);
    const options = config();
    try {
      const receipt =
        action === 'message'
          ? await reply({ ...request, text: draft.value }, options)
          : await transition(action, request, options);
      if (!active() || options.signal.aborted) return;
      if (
        receipt.conversationId !== request.conversationId ||
        receipt.requestId !== request.requestId
      )
        throw new Error('IM_RESULT');
      if (
        'seq' in receipt &&
        current.value?.conversationId === request.conversationId &&
        current.value.version === request.expectedVersion &&
        BigInt(receipt.seq) > target
      )
        target = BigInt(receipt.seq);
      committed(item);
      await loadBoard(action === 'claim' ? request.conversationId : undefined);
    } catch (error) {
      if (!active() || options.signal.aborted) return;
      // 仅明确被拒绝的写入可以解除防重。数据库超时和提交后故障必须核对原号。
      if (
        error instanceof BusinessError &&
        [
          400, 422, 901, 1_004_001, 1_004_002, 1_004_003, 1_004_004, 1_004_005,
          1_004_006, 1_004_007, 1_004_008, 1_005_001_001, 1_005_002_000,
          1_005_003_000, 1_005_003_001, 1_005_003_002, 1_005_003_003,
        ].includes(error.code)
      ) {
        pending.value.delete(request.requestId);
        if (action === 'transfer' && error.code === 1_005_003_002) {
          // 目标已满或离线，转出未生效，保留原接待和未发送的草稿。
          notice.value = error.message;
        } else failed(error);
      }
      await loadBoard();
    } finally {
      checking.delete(request.requestId);
      busy.value = false;
    }
  }
  async function refresh() {
    if (!active()) return;
    if (!board.value) notice.value = '';
    const { signal } = requests;
    await loadBoard();
    if (!signal.aborted && board.value && pending.value.size > 0) await check();
  }
  async function resume() {
    if (!active()) return;
    const { signal } = requests;
    await renew();
    if (!signal.aborted && document.visibilityState === 'visible')
      await refresh();
  }
  function warn(event: BeforeUnloadEvent) {
    if (pending.value.size > 0) {
      event.preventDefault();
      event.returnValue = true;
    }
  }
  const unsubscribe = session.subscribe((next, prev) => {
    if (next.generation !== prev.generation) stop();
  });
  function stop() {
    if (lifetime.signal.aborted) return;
    lifetime.abort();
    renewing?.controller.abort();
    requests.abort();
    reset();
    pending.value.clear();
    leaseVersion = undefined;
    unsubscribe();
    socket?.dispose();
    window.clearInterval(timer);
    document.removeEventListener('visibilitychange', resume);
    window.removeEventListener('focus', resume);
    window.removeEventListener('beforeunload', warn);
  }
  function connect() {
    if (!active()) return;
    void socket?.connect().catch(() => {
      if (active()) notice.value = $t('page.im.service.disconnected');
    });
    if (!connected.value) void refresh();
  }
  function suspend() {
    requests.abort();
    requests = new AbortController();
    reset();
  }
  watch(
    allowed,
    (value) => {
      if (!authorized.value) stop();
      else if (value) connect();
      else {
        socket?.disconnect();
        renewing?.controller.abort();
        renewing = undefined;
        suspend();
      }
    },
    { flush: 'sync' },
  );
  watch(
    connected,
    (value) => {
      if (value || !active()) return;
      // 断开立即隐藏详情。通知状态不代表席位权限，重新通过 HTTP 核对。
      interrupted = renewing;
      suspend();
      if (document.visibilityState === 'visible') void refresh();
    },
    { flush: 'sync' },
  );
  onBeforeRouteLeave(async () => {
    if (pending.value.size === 0) return true;
    try {
      await confirm({
        content: $t('page.im.service.leave'),
        title: $t('page.im.service.title'),
      });
      return true;
    } catch (error) {
      if (error instanceof Error && error.message === 'dialog cancelled')
        return false;
      throw error;
    }
  });
  onMounted(() => {
    if (!authorized.value || lifetime.signal.aborted) return;
    socket?.on('im-service-message', (message) => {
      if (!active() || message.senderId !== undefined) return;
      const data = hint.parse(message.payload);
      if (current.value?.conversationId === data.conversationId) {
        if (BigInt(data.seq) > target) target = BigInt(data.seq);
        void sync();
      } else void loadBoard();
    });
    socket?.on('im-service-refresh', (message) => {
      if (!active() || message.senderId !== undefined) return;
      z.object({}).strict().parse(message.payload);
      void loadBoard();
    });
    socket?.onConnected(async () => {
      renewOnSnapshot = true;
      await refresh();
    });
    connect();
    timer = window.setInterval(resume, 30_000);
    document.addEventListener('visibilitychange', resume);
    window.addEventListener('focus', resume);
    window.addEventListener('beforeunload', warn);
  });
  onScopeDispose(stop);
  onDeactivated(stop);
  return {
    allowed,
    act,
    board,
    blocked,
    busy,
    check,
    choices,
    choosing,
    connected,
    connectionTag,
    current,
    draft,
    first,
    isPending,
    items,
    loadAgents,
    loading,
    notice,
    page,
    pending,
    refresh,
    select,
    shift,
    sync,
  };
}
