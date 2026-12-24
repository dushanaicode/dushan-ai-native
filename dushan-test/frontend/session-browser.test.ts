import { afterEach, describe, expect, it, vi } from 'vitest';

import { setupSession } from '../../dushan-frontend/apps/web-ele/src/services/session/runtime';

const { access, createTabAccess, setActiveStore, state } = vi.hoisted(() => {
  const state = {
    stored: 'old' as null | string,
    token: 'old' as null | string,
  };
  const access = {
    get accessToken() {
      return state.token;
    },
    setAccessToken(token: null | string) {
      state.token = token;
    },
    setAccessCodes: vi.fn(),
    setRefreshToken: vi.fn(),
    unlockScreen: vi.fn(),
  };
  const createTabAccess = () => {
    let tabToken = state.stored;
    return {
      get accessToken() {
        return tabToken;
      },
      setAccessToken(token: null | string) {
        tabToken = token;
      },
      setAccessCodes: vi.fn(),
      setRefreshToken: vi.fn(),
      unlockScreen: vi.fn(),
    };
  };
  let activeStore: typeof access = access;
  const setActiveStore = (store: typeof access) => {
    activeStore = store;
  };
  return {
    access,
    createTabAccess,
    getActiveStore: () => activeStore,
    setActiveStore,
    state,
  };
});

vi.mock('@vben/stores', () => ({
  getAccessTokenStorage: () => ({
    read: () => state.stored,
    write: (token: null | string) => {
      state.stored = token;
    },
  }),
  useAccessStore: () => currentStore,
}));
let currentStore: typeof access = access;
function withTabStore<T>(store: typeof access, run: () => T): T {
  const previous = currentStore;
  currentStore = store;
  setActiveStore(store);
  try {
    return run();
  } finally {
    currentStore = previous;
    setActiveStore(previous);
  }
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('浏览器会话接线', () => {
  it('缺少 randomUUID 时仍可完成本地会话标记生成与清空', async () => {
    const getRandomValues = crypto.getRandomValues.bind(crypto);
    vi.stubGlobal('crypto', { getRandomValues });
    state.token = state.stored = null;
    const session = setupSession({
      namespace: 'lan-http',
      refresh: async () => ({ accessToken: 'refreshed', userId: '1' }),
      expire: async () => {},
    });
    try {
      await session.ready;
      const initial = session.capture().generation;
      const loggedIn = await session.replace({
        accessToken: 'lan-access-token',
        userId: '1',
      });
      expect(loggedIn.token).toBe('lan-access-token');
      expect(loggedIn.generation).not.toBe(initial);
      expect(localStorage.getItem('lan-http:session')).not.toContain(
        'lan-access-token',
      );
      const cleared = await session.replace(null);
      expect(cleared.token).toBeNull();
      expect(cleared.generation).not.toBe(loggedIn.generation);
      expect(session.capture()).toEqual(cleared);
    } finally {
      session.dispose();
    }
  });

  it('存储标记不含令牌，真实 storage 事件同步身份，dispose 移除监听', () => {
    state.token = state.stored = null;
    const session = setupSession({
      namespace: 'test-browser',
      refresh: async () => ({ accessToken: 'new', userId: '1' }),
      expire: async () => {},
    });
    session.replace({ accessToken: 'old', userId: '1' });
    const listener = vi.fn();
    session.subscribe(listener);
    session.replace({ accessToken: 'secret-access-token', userId: '1' });
    const marker = localStorage.getItem('test-browser:session');
    expect(marker).not.toContain('secret-access-token');
    expect(state.stored).toBe('secret-access-token');
    const peer = setupSession({
      namespace: 'test-browser',
      refresh: async () => ({ accessToken: 'new', userId: '1' }),
      expire: async () => {},
    });
    peer.replace({ accessToken: 'external-token', userId: '1' });
    const externalMarker = localStorage.getItem('test-browser:session');
    expect(externalMarker).not.toContain('external-token');
    window.dispatchEvent(
      new StorageEvent('storage', {
        key: 'test-browser:session',
        newValue: externalMarker,
        storageArea: localStorage,
      }),
    );
    expect(session.capture().token).toBe('external-token');
    expect(listener).toHaveBeenCalledTimes(2);
    peer.dispose();
    session.dispose();
    const reads = vi.spyOn(localStorage, 'getItem');
    window.dispatchEvent(
      new StorageEvent('storage', {
        key: 'test-browser:session',
        storageArea: localStorage,
      }),
    );
    expect(reads).not.toHaveBeenCalled();
    reads.mockRestore();
  });

  it('双标签页交错写入导致代次标记与令牌失配时，读端拒收半提交状态而不错配身份', () => {
    state.token = state.stored = null;
    const tabA = setupSession({
      namespace: 'torn-race',
      refresh: async () => ({ accessToken: 'refreshed-a', userId: '1' }),
      expire: async () => {},
    });
    tabA.replace({ accessToken: 'initial-token', userId: '1' });
    const tabB = setupSession({
      namespace: 'torn-race',
      refresh: async () => ({ accessToken: 'refreshed-b', userId: '1' }),
      expire: async () => {},
    });
    const tabC = setupSession({
      namespace: 'torn-race',
      refresh: async () => ({ accessToken: 'refreshed-c', userId: '1' }),
      expire: async () => {},
    });

    // 甲先写状态，乙再写完整状态与标记，甲最后写回旧标记 -> 造成标记属于甲而持久令牌属于乙
    tabA.replace({ accessToken: 'token-a', userId: '1' });
    const markerA = localStorage.getItem('torn-race:session')!;
    const generationA = tabA.capture().generation;
    tabB.replace({ accessToken: 'token-b', userId: '1' });
    const markerB = localStorage.getItem('torn-race:session')!;
    const generationB = tabB.capture().generation;
    localStorage.setItem('torn-race:session', markerA);

    const tornSnapshot = tabC.capture();
    expect(tornSnapshot.token).toBeNull();
    expect(tornSnapshot.generation).not.toBe(generationA);

    // 恢复为配对一致的乙标记后，读端可正常采纳乙会话
    localStorage.setItem('torn-race:session', markerB);
    const recovered = tabC.capture();
    expect(recovered).toEqual({
      generation: generationB,
      token: 'token-b',
      userId: '1',
    });

    tabA.dispose();
    tabB.dispose();
    tabC.dispose();
  });

  it('不支持 Web Locks 时明确失败并且不调用刷新接口', async () => {
    state.token = state.stored = null;
    vi.stubGlobal('navigator', { locks: undefined });
    const refresh = vi.fn(async () => ({ accessToken: 'new', userId: '1' }));
    const expire = vi.fn(async () => {});
    const session = setupSession({ namespace: 'no-lock', refresh, expire });
    await session.replace({ accessToken: 'old', userId: '1' });
    await expect(session.refresh()).rejects.toThrow('Web Locks');
    expect(refresh).not.toHaveBeenCalled();
    expect(expire).not.toHaveBeenCalled();
    session.dispose();
  });

  it('续期核对之后首次持久写之前另一页完整退出时，退出不被刷新锁阻塞且旧代永不写回', async () => {
    state.token = state.stored = null;
    const heldLocks = new Set<string>();
    const queues = new Map<string, Promise<void>>();
    const lockRequest = async <T>(
      name: string,
      operation: () => Promise<T> | T,
    ): Promise<T> => {
      const previous = queues.get(name) ?? Promise.resolve();
      let release!: () => void;
      const tail = new Promise<void>((resolve) => {
        release = resolve;
      });
      queues.set(name, tail);
      await previous;
      heldLocks.add(name);
      try {
        return await operation();
      } finally {
        heldLocks.delete(name);
        release();
      }
    };

    const refreshKey = 'dushan:auth:cookie';
    const commitKey = 'tab-interleave-ab:session:commit';
    let triggerLogoutOnRefreshCommit = false;
    let logoutRanWhileRefreshHeld = false;
    let logoutCompletedBeforeRefreshCommit = false;
    let peer!: ReturnType<typeof setupSession>;

    vi.stubGlobal('navigator', {
      locks: {
        request: async <T>(
          name: string,
          operation: () => Promise<T> | T,
        ): Promise<T> => {
          if (triggerLogoutOnRefreshCommit && name === commitKey) {
            triggerLogoutOnRefreshCommit = false;
            logoutRanWhileRefreshHeld = heldLocks.has(refreshKey);
            await peer.replace(null);
            logoutCompletedBeforeRefreshCommit =
              peer.capture().token === null && state.stored === null;
          }
          return lockRequest(name, operation);
        },
      },
    });

    const refreshStarted = Promise.withResolvers<void>();
    const refreshReply = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    const options = {
      expire: async () => {},
      namespace: 'tab-interleave-ab',
      refresh: async () => {
        refreshStarted.resolve();
        return refreshReply.promise;
      },
    };
    const first = setupSession(options);
    await first.replace({ accessToken: 'initial-fixture', userId: '1' });
    const old = first.capture();

    const peerAccess = createTabAccess();
    peer = withTabStore(peerAccess, () => setupSession(options));

    try {
      const refreshOutcome = Promise.allSettled([first.refresh(old)]);
      await refreshStarted.promise;
      // 续期网络返回后、进入提交锁写入持久存储前，让另一页完整执行退出。
      triggerLogoutOnRefreshCommit = true;
      refreshReply.resolve({ accessToken: 'refreshed-fixture', userId: '1' });

      const [outcome] = await refreshOutcome;
      expect(logoutRanWhileRefreshHeld).toBe(true);
      expect(logoutCompletedBeforeRefreshCommit).toBe(true);
      expect(outcome).toMatchObject({ status: 'rejected' });
      expect(state.stored).toBeNull();
      const snapshot = peer.capture();
      expect(snapshot.token).toBeNull();
      expect(snapshot.generation).not.toBe(old.generation);
      expect(first.capture().token).toBeNull();
    } finally {
      peer.dispose();
      first.dispose();
    }
  });

  it('续期已进入持久写期间另一页发起退出时，本页立即失效并在提交锁释放后最终落空', async () => {
    state.token = state.stored = null;
    const queues = new Map<string, Promise<void>>();
    vi.stubGlobal('navigator', {
      locks: {
        request: async <T>(
          name: string,
          operation: () => Promise<T> | T,
        ): Promise<T> => {
          const previous = queues.get(name) ?? Promise.resolve();
          let release!: () => void;
          const tail = new Promise<void>((resolve) => {
            release = resolve;
          });
          queues.set(name, tail);
          await previous;
          try {
            return await operation();
          } finally {
            release();
          }
        },
      },
    });

    const options = {
      expire: async () => {},
      namespace: 'tab-interleave-midwrite',
      refresh: async () => ({ accessToken: 'refreshed-fixture', userId: '1' }),
    };
    const first = setupSession(options);
    await first.replace({ accessToken: 'initial-fixture', userId: '1' });
    const old = first.capture();

    const peerAccess = createTabAccess();
    const peer = withTabStore(peerAccess, () => setupSession(options));

    const originalSetAccessToken = access.setAccessToken;
    let peerLogoutPromise: Promise<void> | undefined;
    let peerImmediatelyCleared = false;
    access.setAccessToken = (token) => {
      if (peerLogoutPromise === undefined && token === 'refreshed-fixture') {
        peerLogoutPromise = Promise.resolve(peer.replace(null));
        peerImmediatelyCleared = peer.capture().token === null;
      }
      originalSetAccessToken(token);
    };

    try {
      await Promise.allSettled([first.refresh(old)]);
      expect(peerLogoutPromise).toBeDefined();
      await peerLogoutPromise;

      expect(peerImmediatelyCleared).toBe(true);
      expect(state.stored).toBeNull();
      expect(peer.capture().token).toBeNull();
      expect(peer.capture().generation).not.toBe(old.generation);
      expect(first.capture().token).toBeNull();
    } finally {
      access.setAccessToken = originalSetAccessToken;
      peer.dispose();
      first.dispose();
    }
  });
});
