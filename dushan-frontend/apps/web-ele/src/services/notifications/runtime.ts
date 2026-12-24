import type { WatchStopHandle } from 'vue';

import type {
  SessionCoordinator,
  SessionSnapshot,
} from '../session/coordinator';
import type { SocketMessage } from '../websocket/protocol';

import { shallowRef, watch } from 'vue';

import { z } from '@vben/common-ui';

const notificationSchema = z
  .object({
    id: z.string().min(1),
    title: z.string(),
    content: z.string(),
    createTime: z.string(),
    isRead: z.boolean(),
  })
  .strict();
const recentSchema = z
  .object({
    items: z.array(notificationSchema),
    total: z.number().int().nonnegative(),
  })
  .strict();
const countSchema = z.number().int().nonnegative();
const notificationHintSchema = z
  .object({ messageId: z.string().min(1) })
  .strict();
const dedupSchema = z
  .object({ generation: z.string(), ids: z.array(z.string().min(1)).max(512) })
  .strict();
export type NotificationRecord = Readonly<z.infer<typeof notificationSchema>>;
export interface NotificationPorts {
  list: (signal: AbortSignal) => Promise<unknown>;
  unread: (signal: AbortSignal) => Promise<unknown>;
  read: (
    id: string,
    signal: AbortSignal,
    owner: SessionSnapshot,
  ) => Promise<void>;
  readAll: (signal: AbortSignal, owner: SessionSnapshot) => Promise<void>;
  notify: (notification: NotificationRecord) => void;
  onError: (error: unknown) => void;
}

export class NotificationRuntime {
  get error() {
    return this.state.value.error;
  }
  get loading() {
    return this.state.value.loading;
  }
  get needRefresh() {
    return this.state.value.needRefresh;
  }
  get notifications() {
    return [...this.state.value.items.values()].slice(
      0,
      this.options.recentLimit,
    );
  }
  get unreadCount() {
    return this.state.value.unreadCount;
  }
  private allRead: Promise<void> | undefined;
  private controller = new AbortController();
  private countPending: Promise<void> | undefined;
  private disposed = false;
  private epoch = 0;
  private hints = new Map<string, Promise<boolean>>();
  private listPending: Promise<void> | undefined;
  private polling: ReturnType<typeof setInterval> | undefined;
  private reads = new Map<string, Promise<void>>();
  private revision = 0;

  private seen = new Set<string>();

  private state = shallowRef({
    items: new Map<string, NotificationRecord>(),
    unreadCount: 0,
    needRefresh: true,
    loading: false,
    error: undefined as unknown,
  });
  private stopSession: () => void;
  private subscriptions = new Set<WatchStopHandle>();
  private updated = new Map<string, number>();
  constructor(
    private readonly options: {
      pollIntervalMs: number;
      ports: NotificationPorts;
      recentLimit: number;
      session: SessionCoordinator;
      storage: Storage;
      storageKey: string;
    },
  ) {
    this.restoreSeen();
    this.stopSession = options.session.subscribe((next, previous) => {
      if (next.generation !== previous.generation) this.clear();
      this.syncPolling();
    });
    window.addEventListener('online', this.onAvailability);
    window.addEventListener('offline', this.onAvailability);
    document.addEventListener('visibilitychange', this.onAvailability);
    options.session.signal.addEventListener('abort', this.onDispose, {
      once: true,
    });
    this.syncPolling();
  }

  addNotification(notification: NotificationRecord) {
    this.assertActive();
    if (this.state.value.items.has(notification.id)) return false;
    this.revision += 1;
    this.updated.set(notification.id, this.revision);
    const nextItems = this.trimItems(
      new Map([[notification.id, notification], ...this.state.value.items]),
    );
    this.patch({
      items: nextItems,
      unreadCount: this.unreadCount + (notification.isRead ? 0 : 1),
      needRefresh: true,
    });
    return true;
  }

  clear() {
    this.controller.abort();
    this.controller = new AbortController();
    this.epoch += 1;
    this.listPending = undefined;
    this.countPending = undefined;
    this.reads.clear();
    this.hints.clear();
    this.allRead = undefined;
    this.updated.clear();
    this.seen.clear();
    this.revision = 0;
    this.patch({
      items: new Map(),
      unreadCount: 0,
      needRefresh: true,
      loading: false,
      error: undefined,
    });
    this.persistSeen();
  }

  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    this.controller.abort();
    clearInterval(this.polling);
    this.stopSession();
    window.removeEventListener('online', this.onAvailability);
    window.removeEventListener('offline', this.onAvailability);
    document.removeEventListener('visibilitychange', this.onAvailability);
    this.options.session.signal.removeEventListener('abort', this.onDispose);
    for (const stop of this.subscriptions) stop();
    this.subscriptions.clear();
    this.hints.clear();
    this.listPending = undefined;
    this.countPending = undefined;
    this.reads.clear();
    this.allRead = undefined;
    this.patch({
      items: new Map(),
      unreadCount: 0,
      needRefresh: true,
      loading: false,
    });
  }

  ensure() {
    this.assertActive();
    this.options.session.capture();
    return this.needRefresh ? this.refresh() : Promise.resolve();
  }

  handle(message: SocketMessage): Promise<boolean> {
    this.assertActive();
    const scope = this.options.session.capture();
    const epoch = this.epoch;
    const { requestId } = message;
    if (requestId === undefined) throw new TypeError('通知消息缺少 requestId');
    const { messageId } = notificationHintSchema.parse(message.payload);
    if (this.seen.has(requestId)) return Promise.resolve(false);
    const existing = this.hints.get(requestId);
    if (existing) return existing;
    // 后端只发送定位信息；用当前会话的未读接口重新取得可见内容。
    // 此请求必须在事件之后发起，不能复用事件之前开始的旧列表请求。
    const pending = this.options.ports
      .list(this.controller.signal)
      .then((value) => {
        this.assertCurrent(epoch, scope.generation);
        const { items } = recentSchema.parse(value);
        const notification = items.find((item) => item.id === messageId);
        this.remember(requestId);
        this.patch({ error: undefined, needRefresh: true });
        if (!notification || notification.isRead) {
          this.requestCount();
          return false;
        }
        const added = this.addNotification(Object.freeze(notification));
        if (added) {
          try {
            this.options.ports.notify(notification);
          } finally {
            this.requestCount();
          }
        }
        return added;
      })
      .catch((error: unknown) => {
        this.assertCurrent(epoch, scope.generation);
        this.patch({ error, needRefresh: true });
        throw error;
      })
      .finally(() => {
        if (this.hints.get(requestId) === pending) this.hints.delete(requestId);
      });
    this.hints.set(requestId, pending);
    return pending;
  }

  markAllRead(): Promise<void> {
    this.assertActive();
    const epoch = this.epoch;
    const scope = this.options.session.capture();
    if (this.epoch !== epoch || scope.token === null) return Promise.resolve();
    if (this.allRead) return this.allRead;
    const ids = [...this.state.value.items.keys()];
    const pending = this.options.ports
      .readAll(this.controller.signal, scope)
      .then(() => {
        this.assertCurrent(epoch, scope.generation);
        const items = new Map(this.state.value.items);
        for (const id of ids) {
          const item = items.get(id);
          if (item) {
            items.set(id, Object.freeze({ ...item, isRead: true }));
            this.updated.set(id, ++this.revision);
          }
        }
        this.patch({
          items,
          unreadCount: [...items.values()].filter((item) => !item.isRead)
            .length,
        });
        this.requestCount();
      })
      .finally(() => {
        if (this.allRead === pending) this.allRead = undefined;
      });
    this.allRead = pending;
    return pending;
  }

  markRead(id: string): Promise<void> {
    this.assertActive();
    const epoch = this.epoch;
    const scope = this.options.session.capture();
    if (this.epoch !== epoch || scope.token === null) return Promise.resolve();
    if (this.state.value.items.get(id)?.isRead !== false)
      return Promise.resolve();
    const existing = this.reads.get(id);
    if (existing) return existing;
    const pending = this.options.ports
      .read(id, this.controller.signal, scope)
      .then(() => {
        this.assertCurrent(epoch, scope.generation);
        const item = this.state.value.items.get(id);
        if (item && !item.isRead) {
          const items = new Map(this.state.value.items);
          items.set(id, Object.freeze({ ...item, isRead: true }));
          this.updated.set(id, ++this.revision);
          this.patch({ items, unreadCount: Math.max(0, this.unreadCount - 1) });
        }
        this.requestCount();
      })
      .finally(() => {
        if (this.reads.get(id) === pending) this.reads.delete(id);
      });
    this.reads.set(id, pending);
    return pending;
  }

  refresh(): Promise<void> {
    this.assertActive();
    const scope = this.options.session.capture();
    const epoch = this.epoch;
    if (this.listPending) return this.listPending;
    const revision = this.revision;
    this.patch({ loading: true, error: undefined });
    const pending = this.options.ports
      .list(this.controller.signal)
      .then(async (value) => {
        this.assertCurrent(epoch, scope.generation);
        const { items } = recentSchema.parse(value);
        const current = this.state.value.items;
        const fetched = items.map(
          (item) =>
            [
              item.id,
              Object.freeze({
                ...item,
                isRead: item.isRead || current.get(item.id)?.isRead === true,
              }),
            ] as const,
        );
        const isCompleteUnreadList = items.length < this.options.recentLimit;
        const pushed = [...current].filter(
          ([id]) => (this.updated.get(id) ?? 0) > revision,
        );
        const merged = new Map([...pushed, ...fetched]);
        for (const [id, item] of current) {
          if (merged.has(id)) continue;
          if (merged.size >= this.options.recentLimit) break;
          merged.set(
            id,
            isCompleteUnreadList && !item.isRead
              ? Object.freeze({ ...item, isRead: true })
              : item,
          );
        }
        this.patch({ items: this.trimItems(merged), needRefresh: false });
        await this.refreshUnread();
      })
      .catch((error: unknown) => {
        this.assertCurrent(epoch, scope.generation);
        this.patch({ error, needRefresh: true });
        throw error;
      })
      .finally(() => {
        if (this.listPending === pending) {
          this.listPending = undefined;
          this.patch({ loading: false });
        }
      });
    this.listPending = pending;
    return pending;
  }

  refreshUnread(): Promise<void> {
    this.assertActive();
    const scope = this.options.session.capture();
    const epoch = this.epoch;
    if (this.countPending) return this.countPending;
    const pending = (async () => {
      // ponytail: 持续推送会连续合并计数请求，高吞吐场景应改用服务端游标快照。
      while (true) {
        const revision = this.revision;
        const count = countSchema.parse(
          await this.options.ports.unread(this.controller.signal),
        );
        this.assertCurrent(epoch, scope.generation);
        if (revision !== this.revision) continue;
        if (count === 0) {
          let changed = false;
          const reconciled = new Map(this.state.value.items);
          for (const [id, item] of reconciled) {
            if (!item.isRead) {
              reconciled.set(id, Object.freeze({ ...item, isRead: true }));
              changed = true;
            }
          }
          this.patch(
            changed
              ? { items: reconciled, unreadCount: 0 }
              : { unreadCount: 0 },
          );
        } else {
          this.patch({ unreadCount: count });
        }
        return;
      }
    })().finally(() => {
      if (this.countPending === pending) this.countPending = undefined;
    });
    this.countPending = pending;
    return pending;
  }

  subscribe(listener: () => void) {
    const stop = watch(this.state, listener);
    this.subscriptions.add(stop);
    return () => {
      stop();
      this.subscriptions.delete(stop);
    };
  }

  syncAllRead() {
    this.assertActive();
    const current = this.state.value.items;
    let changed = false;
    const items = new Map(current);
    for (const [id, item] of current) {
      if (!item.isRead) {
        items.set(id, Object.freeze({ ...item, isRead: true }));
        this.updated.set(id, ++this.revision);
        changed = true;
      }
    }
    if (changed || this.unreadCount !== 0) {
      this.patch({
        items,
        unreadCount: 0,
      });
    }
  }

  syncRead(ids: string[]) {
    this.assertActive();
    if (ids.length === 0) return;
    const current = this.state.value.items;
    let changed = 0;
    let items: Map<string, NotificationRecord> | undefined;
    for (const id of new Set(ids)) {
      const existing = current.get(id);
      if (existing && !existing.isRead) {
        if (!items) items = new Map(current);
        items.set(id, Object.freeze({ ...existing, isRead: true }));
        this.updated.set(id, ++this.revision);
        changed += 1;
      }
    }
    if (items && changed > 0) {
      this.patch({
        items,
        unreadCount: Math.max(0, this.unreadCount - changed),
      });
    }
  }

  private assertActive() {
    if (this.disposed)
      throw new DOMException('通知实例已关闭', 'InvalidStateError');
  }
  private assertCurrent(epoch: number, generation: string) {
    if (
      this.disposed ||
      this.epoch !== epoch ||
      this.options.session.capture().generation !== generation
    )
      throw new DOMException('通知操作已失效', 'AbortError');
  }
  private onAvailability = () => this.syncPolling();
  private onDispose = () => this.dispose();
  private patch(values: Partial<typeof this.state.value>) {
    this.state.value = { ...this.state.value, ...values };
  }
  private persistSeen() {
    try {
      this.options.storage.setItem(
        this.options.storageKey,
        JSON.stringify({
          generation: this.options.session.capture().generation,
          ids: [...this.seen],
        }),
      );
    } catch (error) {
      this.options.ports.onError(error);
    }
  }
  private remember(id: string) {
    this.seen.add(id);
    if (this.seen.size > 512)
      this.seen.delete(this.seen.values().next().value as string);
    this.persistSeen();
  }
  private requestCount() {
    if (!this.countPending)
      void this.refreshUnread().catch((error: unknown) => {
        if (
          this.disposed ||
          (error instanceof DOMException && error.name === 'AbortError')
        )
          return;
        this.patch({ error, needRefresh: true });
        this.options.ports.onError(error);
      });
  }
  private restoreSeen() {
    const text = this.options.storage.getItem(this.options.storageKey);
    if (text === null) return;
    let value: unknown;
    try {
      value = JSON.parse(text);
    } catch {
      this.options.storage.removeItem(this.options.storageKey);
      this.options.ports.onError(new Error('通知去重缓存已损坏并清除'));
      return;
    }
    const result = dedupSchema.safeParse(value);
    if (!result.success) {
      this.options.storage.removeItem(this.options.storageKey);
      this.options.ports.onError(new Error('通知去重缓存格式无效并清除'));
      return;
    }
    if (result.data.generation === this.options.session.capture().generation)
      this.seen = new Set(result.data.ids);
  }
  private syncPolling() {
    const token = this.disposed ? null : this.options.session.capture().token;
    clearInterval(this.polling);
    this.polling = undefined;
    if (
      !this.disposed &&
      token !== null &&
      navigator.onLine &&
      document.visibilityState === 'visible'
    ) {
      this.polling = setInterval(
        () => this.requestCount(),
        this.options.pollIntervalMs,
      );
    }
  }
  private trimItems(items: Map<string, NotificationRecord>) {
    const bounded = new Map<string, NotificationRecord>();
    for (const [id, item] of items) {
      if (bounded.size >= this.options.recentLimit) break;
      bounded.set(id, item);
    }
    for (const id of [...this.updated.keys()]) {
      if (!bounded.has(id)) this.updated.delete(id);
    }
    return bounded;
  }
}
