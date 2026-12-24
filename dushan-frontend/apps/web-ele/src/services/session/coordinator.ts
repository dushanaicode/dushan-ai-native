import type { AuthApi } from '../../api/core/auth';

import { isAuthenticationError } from '../../api/response';
import { createRandomId } from '../../utils/random-id';
import { SessionIdentityError } from './identity';

export interface SessionSnapshot {
  readonly generation: string;
  readonly token: null | string;
  readonly userId: null | string;
}

export interface SessionPorts {
  commitLock?: <T>(operation: () => Promise<T> | T) => Promise<T> | T;
  expire: () => Promise<void>;
  lock: <T>(operation: () => Promise<T>) => Promise<T>;
  read: () => SessionSnapshot;
  refresh: (
    signal: AbortSignal,
    accessToken: string,
  ) => Promise<AuthApi.LoginResult>;
  subscribe: (listener: () => void) => () => void;
  write: (snapshot: SessionSnapshot) => void;
}

export class SessionChangedError extends Error {
  constructor() {
    super('登录会话已经变化，本次结果不再有效');
    this.name = 'SessionChangedError';
  }
}

export class SessionCoordinator {
  get ready() {
    return this.initialization;
  }

  get signal() {
    return this.lifetime.signal;
  }

  private disposed = false;
  private expiration: Promise<void> | undefined;
  private initialization: Promise<void> = Promise.resolve();
  private lifetime = new AbortController();
  private listeners = new Set<
    (
      next: SessionSnapshot,
      previous: SessionSnapshot,
      source: 'external' | 'local',
    ) => void
  >();
  private localVersion = 0;
  private pending:
    | undefined
    | {
        controller: AbortController;
        generation: string;
        promise: Promise<string>;
      };
  private pendingCommits = 0;
  private snapshot: SessionSnapshot;

  private unsubscribe: (() => void) | undefined;

  constructor(private readonly ports: SessionPorts) {
    this.snapshot = ports.read();
  }

  assertCurrent(expected: SessionSnapshot) {
    const current = this.capture();
    if (
      current.generation !== expected.generation ||
      current.userId !== expected.userId
    )
      throw new SessionChangedError();
    return current;
  }

  capture(): SessionSnapshot {
    this.assertActive();
    if (this.pendingCommits === 0) {
      this.adopt(this.ports.read(), 'external');
    }
    return this.snapshot;
  }

  dispose() {
    this.disposed = true;
    this.lifetime.abort();
    this.pending?.controller.abort();
    this.unsubscribe?.();
    this.unsubscribe = undefined;
    this.listeners.clear();
  }

  expire(expected = this.capture()): Promise<void> {
    if (this.expiration) return this.expiration;
    if (this.capture().generation !== expected.generation)
      return Promise.resolve();
    const commit = this.replace(null, expected);
    this.expiration = commit.then(
      (cleared) => {
        if (this.capture().generation === cleared.generation)
          return this.ports.expire();
      },
      (error: unknown) => {
        if (error instanceof SessionChangedError) return;
        throw error;
      },
    );
    return this.expiration;
  }

  install() {
    this.assertActive();
    this.unsubscribe ??= this.ports.subscribe(() => this.capture());
  }

  reconcileInitial(
    operation: () =>
      | undefined
      | {
          snapshot: SessionSnapshot;
          source: 'external' | 'silent';
        },
  ): Promise<void> {
    this.assertActive();
    this.pendingCommits += 1;
    let finished = false;
    const finish = () => {
      if (!finished) {
        finished = true;
        this.pendingCommits -= 1;
      }
    };
    try {
      const result = this.runCommitLock(() => {
        if (this.disposed) {
          finish();
          return;
        }
        const outcome = operation();
        finish();
        if (outcome === undefined || this.localVersion > 0) return;
        if (outcome.source === 'silent') {
          this.snapshot = outcome.snapshot;
        } else {
          this.adopt(outcome.snapshot, 'external');
        }
      });
      this.initialization = Promise.resolve(result).catch((error: unknown) => {
        finish();
        throw error;
      });
    } catch (error) {
      finish();
      this.initialization = Promise.reject(error);
    }
    return this.initialization;
  }

  refresh(expected = this.capture()): Promise<string> {
    this.assertCurrent(expected);
    const current = this.snapshot;
    if (current.token === null)
      return Promise.reject(new SessionChangedError());
    if (current.token !== expected.token) return Promise.resolve(current.token);
    if (this.pending?.generation === expected.generation)
      return this.pending.promise;

    const controller = new AbortController();
    const promise = this.withCookieLock(async () => {
      this.assertCurrent(expected);
      // 拿到跨标签页 Cookie 锁后重读持久状态，复用其他标签页刚刷新的令牌。
      if (this.snapshot.token !== expected.token) {
        if (this.snapshot.token === null) throw new SessionChangedError();
        return this.snapshot.token;
      }
      if (expected.token === null || expected.token.length === 0) {
        throw new SessionChangedError();
      }
      // 网络等待不占用提交锁，避免阻塞其他标签页的退出或登录持久提交。
      const { accessToken: token, userId } = await this.ports.refresh(
        controller.signal,
        expected.token,
      );
      this.assertCurrent(expected);
      if (userId !== expected.userId) {
        throw new SessionIdentityError('续期用户编号与登录会话不一致');
      }
      return await this.runCommitLock(() => {
        if (this.disposed || this.snapshot.generation !== expected.generation) {
          throw new SessionChangedError();
        }
        const latest = this.ports.read();
        if (
          latest.generation !== expected.generation ||
          latest.userId !== userId
        ) {
          if (this.pendingCommits === 0) {
            this.adopt(latest, 'external');
          }
          throw new SessionChangedError();
        }
        const next = { generation: expected.generation, token, userId };
        this.ports.write(next);
        const committed = this.ports.read();
        if (
          committed.generation !== expected.generation ||
          committed.userId !== userId ||
          committed.token !== token
        ) {
          if (this.pendingCommits === 0) {
            this.adopt(committed, 'external');
          }
          throw new SessionChangedError();
        }
        this.adopt(next, 'local');
        return token;
      });
    })
      .catch(async (error: unknown) => {
        if (
          !this.disposed &&
          this.capture().generation === expected.generation &&
          (error instanceof SessionIdentityError ||
            isAuthenticationError(error))
        ) {
          await this.expire(expected);
        }
        throw error;
      })
      .finally(() => {
        if (this.pending?.promise === promise) this.pending = undefined;
      });
    this.pending = { controller, generation: expected.generation, promise };
    return promise;
  }

  replace(
    identity: AuthApi.LoginResult | null,
    expected?: SessionSnapshot,
  ): Promise<SessionSnapshot> {
    this.assertActive();
    if (expected !== undefined) {
      this.assertCurrent(expected);
    }
    this.expiration = undefined;
    const generation = createRandomId();
    const next: SessionSnapshot =
      identity === null
        ? { generation, token: null, userId: null }
        : { generation, token: identity.accessToken, userId: identity.userId };
    const version = ++this.localVersion;
    // 退出立即作废旧操作。登录等锁期间仍需读取其他页面已经提交的新代。
    let pendingClear = identity === null;
    if (pendingClear) {
      this.pendingCommits += 1;
      this.adopt(next, 'local');
    }

    const finish = () => {
      if (pendingClear) {
        pendingClear = false;
        this.pendingCommits -= 1;
      }
    };
    try {
      const result = this.runCommitLock(() => {
        if (
          this.disposed ||
          (identity !== null && version !== this.localVersion)
        ) {
          finish();
          throw new SessionChangedError();
        }
        const current = this.ports.read();
        if (
          expected !== undefined &&
          current.generation !== expected.generation
        ) {
          finish();
          if (this.pendingCommits === 0) {
            this.adopt(current, 'external');
          }
          throw new SessionChangedError();
        }
        this.ports.write(next);
        finish();
        if (identity !== null) this.adopt(next, 'local');
        return next;
      });
      return Promise.resolve(result).catch((error: unknown) => {
        finish();
        throw error;
      });
    } catch (error) {
      finish();
      return Promise.reject(error);
    }
  }

  subscribe(
    listener: (
      next: SessionSnapshot,
      previous: SessionSnapshot,
      source: 'external' | 'local',
    ) => void,
  ) {
    this.assertActive();
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  withCookieLock<T>(operation: () => Promise<T>): Promise<T> {
    return this.ports.lock(operation);
  }

  private adopt(next: SessionSnapshot, source: 'external' | 'local') {
    const previous = this.snapshot;
    if (
      next.generation === previous.generation &&
      next.userId === previous.userId &&
      next.token === previous.token
    )
      return;
    if (next.generation !== previous.generation) {
      this.pending?.controller.abort();
      this.expiration = undefined;
    }
    this.snapshot = next;
    for (const listener of this.listeners) listener(next, previous, source);
  }

  private assertActive() {
    if (this.disposed) throw new SessionChangedError();
  }

  private runCommitLock<T>(operation: () => Promise<T> | T): Promise<T> | T {
    if (this.ports.commitLock !== undefined) {
      return this.ports.commitLock(operation);
    }
    return operation();
  }
}
