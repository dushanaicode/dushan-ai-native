import { describe, expect, it, vi } from 'vitest';

import {
  authenticateResponseInterceptor,
  AxiosError,
  RequestClient,
} from '@vben/request';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import {
  isAuthenticationFailure,
  nativeResponseInterceptor,
} from '../../dushan-frontend/apps/web-ele/src/api/response';
import {
  SessionChangedError,
  SessionCoordinator,
  type SessionSnapshot,
} from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import {
  configureSessionRequests,
  configureSessionStreaming,
} from '../../dushan-frontend/apps/web-ele/src/services/session/http';

function createShared() {
  let snapshot: SessionSnapshot = {
    generation: 'first',
    token: 'old',
    userId: '1',
  };
  let queue = Promise.resolve();
  const listeners = new Set<() => void>();
  const refresh = vi.fn(async (_signal: AbortSignal) => ({
    accessToken: 'new',
    userId: '1',
  }));
  const expire = vi.fn(async () => {});
  const create = () =>
    new SessionCoordinator({
      expire,
      lock(operation) {
        const result = queue.then(operation);
        queue = result.then(
          () => {},
          () => {},
        );
        return result;
      },
      read: () => snapshot,
      refresh,
      subscribe(listener) {
        listeners.add(listener);
        return () => {
          listeners.delete(listener);
        };
      },
      write(value) {
        snapshot = value;
      },
    });
  return { create, expire, listeners, refresh, read: () => snapshot };
}

function response(config: any, code: number, data: unknown = null) {
  return {
    config,
    data: { code, data, message: '结果', error: null },
    headers: {},
    status: 200,
    statusText: 'OK',
  };
}

describe('统一会话协调', () => {
  it('同代次共享刷新 Promise，两个标签页排锁后只调用一次 refresher', async () => {
    const shared = createShared();
    const first = shared.create();
    const second = shared.create();
    const pending = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    shared.refresh.mockReturnValue(pending.promise);
    const scope = first.capture();
    const operation = first.refresh(scope);
    expect(first.refresh(scope)).toBe(operation);
    const other = second.refresh(second.capture());
    await vi.waitFor(() => expect(shared.refresh).toHaveBeenCalledTimes(1));
    pending.resolve({ accessToken: 'rotated', userId: '1' });
    expect(await Promise.all([operation, other])).toEqual([
      'rotated',
      'rotated',
    ]);
    expect(shared.refresh).toHaveBeenCalledTimes(1);
    expect(second.capture().token).toBe('rotated');
  });

  it('刷新失败全部等待者收到同一错误，失效入口只调用一次', async () => {
    const shared = createShared();
    const session = shared.create();
    const pending = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    shared.refresh.mockReturnValue(pending.promise);
    const scope = session.capture();
    const requests = Promise.allSettled([
      session.refresh(scope),
      session.refresh(scope),
    ]);
    const failure = new BusinessError(
      { code: 1_004_004, data: null, error: null, message: '刷新失败' },
      { url: '/system/auth/refresh-token' },
    );
    pending.reject(failure);
    expect(await requests).toEqual([
      { status: 'rejected', reason: failure },
      { status: 'rejected', reason: failure },
    ]);
    expect(shared.expire).toHaveBeenCalledTimes(1);
    await Promise.all([session.expire(), session.expire()]);
    expect(shared.expire).toHaveBeenCalledTimes(1);
    expect(shared.read().token).toBeNull();
  });

  it('刷新中重新登录会取消旧刷新，忽略迟到成功且不让旧失败退出新会话', async () => {
    const shared = createShared();
    const session = shared.create();
    const pending = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    shared.refresh.mockReturnValue(pending.promise);
    const operation = session.refresh();
    const result = Promise.allSettled([operation]);
    await vi.waitFor(() => expect(shared.refresh).toHaveBeenCalledTimes(1));
    const signal = shared.refresh.mock.calls[0]![0];
    session.replace({ accessToken: 'another-user', userId: '1' });
    expect(signal.aborted).toBe(true);
    pending.resolve({ accessToken: 'obsolete', userId: '1' });
    expect((await result)[0]).toMatchObject({
      status: 'rejected',
      reason: expect.any(SessionChangedError),
    });
    expect(shared.read().token).toBe('another-user');
    expect(shared.expire).not.toHaveBeenCalled();
  });

  it('安装可释放，dispose 后不响应跨标签事件或接受迟到刷新', async () => {
    const shared = createShared();
    const session = shared.create();
    session.install();
    session.install();
    expect(shared.listeners.size).toBe(1);
    const listener = vi.fn();
    session.subscribe(listener);
    shared.create().replace({ accessToken: 'external', userId: '1' });
    for (const notify of shared.listeners) notify();
    expect(listener).toHaveBeenCalledTimes(1);
    const pending = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    shared.refresh.mockReturnValue(pending.promise);
    const operation = Promise.allSettled([session.refresh()]);
    await vi.waitFor(() => expect(shared.refresh).toHaveBeenCalledTimes(1));
    session.dispose();
    expect(shared.listeners.size).toBe(0);
    pending.resolve({ accessToken: 'late', userId: '1' });
    expect((await operation)[0]).toMatchObject({
      status: 'rejected',
      reason: expect.any(SessionChangedError),
    });
    expect(shared.read().token).toBe('external');
    expect(shared.expire).not.toHaveBeenCalled();
  });
});

describe('实际 Axios 请求与刷新边界', () => {
  it('旧会话下载错误体的迟到解析异常也被代次隔离', async () => {
    const shared = createShared();
    const session = shared.create();
    const client = new RequestClient({ responseReturn: 'data' });
    configureSessionRequests(
      client,
      () => session,
      () => true,
    );
    const pending = Promise.withResolvers<string>();
    const text = vi.fn(() => pending.promise);
    const adapter = async (config: any) => ({
      ...response(config, 0),
      data: { text },
      headers: { 'content-type': 'application/json' },
    });
    const request = Promise.allSettled([
      client.get('/download', { adapter, responseType: 'blob' }),
    ]);
    await vi.waitFor(() => expect(text).toHaveBeenCalledTimes(1));
    session.replace({ accessToken: 'another-user', userId: '1' });
    pending.resolve('{invalid json');
    expect((await request)[0]).toMatchObject({
      status: 'rejected',
      reason: expect.any(SessionChangedError),
    });
  });

  it('流传输在返回 Promise 之前同步失败也会释放会话订阅', async () => {
    const session = createShared().create();
    const subscribe = session.subscribe.bind(session);
    const release = vi.fn();
    vi.spyOn(session, 'subscribe').mockImplementation((listener) => {
      const unsubscribe = subscribe(listener);
      return () => {
        release();
        return unsubscribe();
      };
    });
    const client = new RequestClient();
    const failure = new Error('invalid headers');
    client.requestSSE = () => {
      throw failure;
    };
    configureSessionStreaming(
      client,
      () => session,
      () => true,
    );
    await expect(client.requestSSE('/events')).rejects.toBe(failure);
    expect(release).toHaveBeenCalledTimes(1);
    session.dispose();
  });

  it('切换会话或销毁都会取消流，迟到结束回调不能更新页面', async () => {
    for (const action of ['replace', 'dispose']) {
      const session = createShared().create();
      const client = new RequestClient();
      const pending = Promise.withResolvers<void>();
      const onEnd = vi.fn();
      let signal: AbortSignal | null | undefined;
      client.requestSSE = async (_url, _data, options) => {
        signal = options?.signal;
        await pending.promise;
        options?.onEnd?.();
      };
      configureSessionStreaming(
        client,
        () => session,
        () => true,
      );
      const request = Promise.allSettled([
        client.requestSSE('/events', undefined, { onEnd }),
      ]);
      if (action === 'replace')
        session.replace({ accessToken: 'other', userId: '1' });
      else session.dispose();
      expect(signal?.aborted).toBe(true);
      pending.resolve();
      expect((await request)[0]).toMatchObject({
        status: 'rejected',
        reason: expect.any(SessionChangedError),
      });
      expect(onEnd).not.toHaveBeenCalled();
      session.dispose();
    }
  });

  it('流式401先刷新再以新令牌重试一次；关闭刷新时原样失败', async () => {
    const make = (failure: () => Error) => {
      const shared = createShared();
      const session = shared.create();
      const client = new RequestClient();
      const seen: (null | string)[] = [];
      client.requestSSE = async (_url, _data, options) => {
        // 模拟底层 SSE：透传 requestConfig 后跑 axios 请求拦截器取 Authorization。
        const config: any = {
          ...options?.requestConfig,
          headers: {},
        };
        for (const handler of (client.instance.interceptors.request as any)
          .handlers) {
          await handler.fulfilled(config);
        }
        seen.push(config.headers.Authorization ?? null);
        if (config.headers.Authorization === 'Bearer new') return 'ok';
        throw failure();
      };
      configureSessionRequests(
        client,
        () => session,
        () => true,
      );
      return { client, seen, session, shared };
    };
    const http401 = () =>
      Object.assign(new Error('HTTP error! status: 401'), { status: 401 });
    const code401 = () =>
      new BusinessError(
        { code: 401, data: null, error: null, message: '未登录' },
        { url: '/events' },
      );

    for (const failure of [http401, code401]) {
      const on = make(failure);
      configureSessionStreaming(
        on.client,
        () => on.session,
        () => true,
      );
      expect(await on.client.requestSSE('/events')).toBe('ok');
      expect(on.shared.refresh).toHaveBeenCalledTimes(1);
      expect(on.seen).toEqual(['Bearer old', 'Bearer new']);
    }

    const off = make(http401);
    configureSessionStreaming(
      off.client,
      () => off.session,
      () => false,
    );
    await expect(off.client.requestSSE('/events')).rejects.toMatchObject({
      status: 401,
    });
    expect(off.shared.refresh).not.toHaveBeenCalled();
    expect(off.seen).toEqual(['Bearer old']);
  });

  it('流式响应进入交付后回调或流中断抛 401 不得二次执行，POST 通用 401 须显式允许才可重放', async () => {
    // 1. 已进入 onResponse / onMessage 后抛出带 status=401 的错误：不得触发刷新或重试
    for (const stage of ['onResponse', 'onMessage', 'onEnd'] as const) {
      const shared = createShared();
      const session = shared.create();
      const client = new RequestClient();
      let attempts = 0;
      const deliveredError = Object.assign(new Error('downstream 401'), {
        status: 401,
      });
      client.requestSSE = async (_url, _data, options) => {
        attempts += 1;
        await options?.onResponse?.(new Response('', { status: 200 }));
        if (stage === 'onMessage') {
          options?.onMessage?.('chunk-1');
        }
        if (stage === 'onEnd') {
          options?.onEnd?.();
        }
        throw deliveredError;
      };
      configureSessionStreaming(
        client,
        () => session,
        () => true,
      );
      await expect(
        client.requestSSE('/events', undefined, {
          onResponse: () => {
            if (stage === 'onResponse') throw deliveredError;
          },
          onMessage: () => {
            if (stage === 'onMessage') throw deliveredError;
          },
          onEnd: () => {
            if (stage === 'onEnd') throw deliveredError;
          },
        }),
      ).rejects.toBe(deliveredError);
      expect(attempts).toBe(1);
      expect(shared.refresh).not.toHaveBeenCalled();
      session.dispose();
    }

    // 2. 非幂等 POST SSE 遇通用 401 刷新令牌但默认不重放；1004003 过期拒绝或显式 allowAuthReplay 可重放一次
    for (const [failureFactory, extraOptions, expectedAttempts] of [
      [
        () =>
          Object.assign(new Error('HTTP error! status: 401'), { status: 401 }),
        { method: 'POST' as const },
        1,
      ],
      [
        () =>
          Object.assign(new Error('HTTP error! status: 401'), { status: 401 }),
        { method: 'POST' as const, allowAuthReplay: true },
        2,
      ],
      [
        () =>
          new BusinessError(
            {
              code: 1_004_003,
              data: null,
              error: null,
              message: '访问凭据已过期',
            },
            { url: '/events', method: 'POST' },
          ),
        { method: 'POST' as const },
        2,
      ],
    ] as const) {
      const shared = createShared();
      const session = shared.create();
      const client = new RequestClient();
      let attempts = 0;
      client.requestSSE = async () => {
        attempts += 1;
        if (attempts === 2) return 'retried-ok';
        throw failureFactory();
      };
      configureSessionStreaming(
        client,
        () => session,
        () => true,
      );
      const call = client.requestSSE('/events', { prompt: 'hi' }, extraOptions);
      if (expectedAttempts === 2) {
        await expect(call).resolves.toBe('retried-ok');
      } else {
        await expect(call).rejects.toThrow();
      }
      expect(attempts).toBe(expectedAttempts);
      expect(shared.refresh).toHaveBeenCalledTimes(1);
      session.dispose();
    }
  });

  it('刷新写入落盘后若已发生跨标签换人，不采纳旧代次结果并报 SessionChangedError', async () => {
    let snapshot: SessionSnapshot = {
      generation: 'gen-1',
      token: 'old',
      userId: '1',
    };
    const expire = vi.fn(async () => {});
    const refresh = vi.fn(async () => ({
      accessToken: 'refreshed-old',
      userId: '1',
    }));
    const session = new SessionCoordinator({
      expire,
      lock: (operation) => operation(),
      read: () => snapshot,
      refresh,
      subscribe: () => () => {},
      write(value) {
        // 模拟刷新提交写入与另一标签页换人交错，最终持久态属于新用户 gen-2。
        snapshot = value;
        snapshot = {
          generation: 'gen-2',
          token: 'new-user-token',
          userId: '2',
        };
      },
    });

    await expect(session.refresh()).rejects.toBeInstanceOf(SessionChangedError);
    expect(session.capture()).toEqual({
      generation: 'gen-2',
      userId: '2',
      token: 'new-user-token',
    });
    expect(expire).not.toHaveBeenCalled();
    session.dispose();

    // 同一代次写入后若持久令牌被清空或改写（非本次写入值），同样拒绝采纳旧结果
    let mutated: SessionSnapshot = {
      generation: 'gen-1',
      token: 'old',
      userId: '1',
    };
    const mutatedExpire = vi.fn(async () => {});
    const mutatedSession = new SessionCoordinator({
      expire: mutatedExpire,
      lock: (operation) => operation(),
      read: () => mutated,
      refresh: vi.fn(async () => ({
        accessToken: 'refreshed-old',
        userId: '1',
      })),
      subscribe: () => () => {},
      write(value) {
        mutated = { generation: value.generation, token: null, userId: null };
      },
    });
    await expect(mutatedSession.refresh()).rejects.toBeInstanceOf(
      SessionChangedError,
    );
    expect(mutatedSession.capture()).toEqual({
      generation: 'gen-1',
      userId: null,
      token: null,
    });
    expect(mutatedExpire).not.toHaveBeenCalled();
    mutatedSession.dispose();
  });

  it('公共包刷新失败不会向等待队列发出空令牌重放', async () => {
    const client = new RequestClient({ responseReturn: 'data' });
    client.addResponseInterceptor(nativeResponseInterceptor());
    const pending = Promise.withResolvers<string>();
    const refresh = vi.fn(() => pending.promise);
    const expire = vi.fn(async () => {});
    client.addResponseInterceptor(
      authenticateResponseInterceptor({
        client,
        doRefreshToken: refresh,
        doReAuthenticate: expire,
        enableRefreshToken: true,
        formatToken: (token) => `Bearer ${token}`,
        isAuthError: isAuthenticationFailure,
      }),
    );
    const adapter = vi.fn(async (config) => response(config, 401));
    const requests = Promise.allSettled(
      ['/one', '/two', '/three'].map((url) => client.get(url, { adapter })),
    );
    await vi.waitFor(() => expect(adapter).toHaveBeenCalledTimes(3));
    const failure = new Error('refresh rejected');
    pending.reject(failure);
    const results = await requests;
    expect(
      results.every(
        (result) => result.status === 'rejected' && result.reason === failure,
      ),
    ).toBe(true);
    expect(adapter).toHaveBeenCalledTimes(3);
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(expire).toHaveBeenCalledTimes(1);
  });

  it.each(['2', undefined])(
    '写请求过期后拒绝错误或缺失的续期主体 %s，未重放且原代失效',
    async (userId) => {
      const shared = createShared();
      const session = shared.create();
      const client = new RequestClient({ responseReturn: 'data' });
      configureSessionRequests(
        client,
        () => session,
        () => true,
      );
      shared.refresh.mockResolvedValueOnce({ accessToken: 'foreign', userId });
      const adapter = vi.fn(async (config) =>
        response(
          config,
          config.headers.Authorization === 'Bearer old' ? 1004003 : 0,
        ),
      );
      await expect(client.post('/write', {}, { adapter })).rejects.toThrow();
      expect(shared.refresh).toHaveBeenCalledOnce();
      expect(adapter).toHaveBeenCalledOnce();
      expect(shared.read().token).toBeNull();
      expect(shared.expire).toHaveBeenCalledOnce();
    },
  );

  it('并发业务401只刷新一次，HTTP401同样支持，只用新令牌重放一次', async () => {
    const shared = createShared();
    const session = shared.create();
    const client = new RequestClient({ responseReturn: 'data' });
    configureSessionRequests(
      client,
      () => session,
      () => true,
    );
    const adapter = vi.fn(async (config) => {
      if (config.headers.Authorization === 'Bearer new')
        return response(config, 0, config.url);
      if (config.url === '/http')
        throw new AxiosError(
          'Unauthorized',
          'ERR_BAD_REQUEST',
          config,
          undefined,
          { ...response(config, 401), status: 401 },
        );
      return response(config, 401);
    });
    expect(
      await Promise.all(
        ['/one', '/http'].map((url) => client.get(url, { adapter })),
      ),
    ).toEqual(['/one', '/http']);
    expect(shared.refresh).toHaveBeenCalledTimes(1);
    expect(adapter).toHaveBeenCalledTimes(4);
  });

  it('再次401不循环；通用401写请求须明确允许；认证端点不递归刷新', async () => {
    for (const [url, method, options, count, refreshes] of [
      ['/always', 'get', {}, 2, 1],
      ['/write', 'post', {}, 1, 1],
      ['/allowed', 'post', { allowAuthReplay: true }, 2, 1],
      ['/system/auth/refresh-token', 'get', {}, 1, 0],
      ['/system/auth/login', 'get', {}, 1, 0],
      ['/system/auth/logout', 'get', {}, 1, 0],
      ['/infra/auth/login', 'get', {}, 2, 1],
    ] as const) {
      const shared = createShared();
      const session = shared.create();
      const client = new RequestClient({
        baseURL: '/admin-api',
        responseReturn: 'data',
      });
      configureSessionRequests(
        client,
        () => session,
        () => true,
      );
      const adapter = vi.fn(async (config) => response(config, 401));
      await expect(
        client.request(url, { method, adapter, ...options }),
      ).rejects.toMatchObject({ code: 401 });
      expect(adapter).toHaveBeenCalledTimes(count);
      expect(shared.refresh).toHaveBeenCalledTimes(refreshes);
    }
  });

  it('Native写请求过期只重试一次，显式禁止时不重试，其他业务错误不刷新', async () => {
    for (const [code, options, requests, refreshes] of [
      [1004003, {}, 2, 1],
      [1004003, { allowAuthReplay: false }, 1, 1],
      [1004007, {}, 1, 0],
      [500, {}, 1, 0],
    ] as const) {
      const shared = createShared();
      const session = shared.create();
      const client = new RequestClient({ responseReturn: 'data' });
      configureSessionRequests(
        client,
        () => session,
        () => true,
      );
      const adapter = vi.fn(async (config) => response(config, code));
      await expect(
        client.post('/native-write', { value: 1 }, { adapter, ...options }),
      ).rejects.toMatchObject({ code });
      expect(adapter).toHaveBeenCalledTimes(requests);
      expect(shared.refresh).toHaveBeenCalledTimes(refreshes);
      session.dispose();
    }
  });

  it('写请求等待续期时另一页同人重登，迟到结果不能重放原写入', async () => {
    const shared = createShared();
    const session = shared.create();
    const peer = shared.create();
    const client = new RequestClient({ responseReturn: 'data' });
    configureSessionRequests(
      client,
      () => session,
      () => true,
    );
    const reply = Promise.withResolvers<{
      accessToken: string;
      userId: string;
    }>();
    shared.refresh.mockReturnValueOnce(reply.promise);
    const adapter = vi.fn(async (config) => response(config, 1004003));
    const request = client.post(
      '/change',
      { ids: [], revision: 0 },
      { adapter },
    );
    const result = expect(request).rejects.toBeInstanceOf(SessionChangedError);
    await vi.waitFor(() => expect(shared.refresh).toHaveBeenCalledOnce());
    const next = await peer.replace(
      { accessToken: 'old', userId: '1' },
      peer.capture(),
    );
    reply.resolve({ accessToken: 'late', userId: '1' });
    await result;
    expect(adapter).toHaveBeenCalledOnce();
    expect(session.capture()).toEqual(next);
    expect(shared.expire).not.toHaveBeenCalled();
    session.dispose();
    peer.dispose();
  }, 5000);

  it('退出/切换代次后，迟到的成功响应不会交给调用方', async () => {
    const shared = createShared();
    const session = shared.create();
    const client = new RequestClient({ responseReturn: 'data' });
    configureSessionRequests(
      client,
      () => session,
      () => true,
    );
    const pending = Promise.withResolvers<void>();
    const adapter = vi.fn(async (config) => {
      await pending.promise;
      return response(config, 0, 'old-user');
    });
    const request = Promise.allSettled([client.get('/profile', { adapter })]);
    await vi.waitFor(() => expect(adapter).toHaveBeenCalledTimes(1));
    session.replace({ accessToken: 'another-user', userId: '1' });
    pending.resolve();
    expect((await request)[0]).toMatchObject({
      status: 'rejected',
      reason: expect.any(SessionChangedError),
    });
  });
});
