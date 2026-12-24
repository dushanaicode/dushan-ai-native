import type { NativeRequestConfig } from '#/api/response';

import { AxiosError, AxiosHeaders } from '@vben/request';

import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { BusinessError } from '#/api/business-error';
import { realtimePorts } from '#/services/realtime-ports';

afterAll(() => vi.dynamicImportSettled(), 60_000);

function containsSecret(
  value: unknown,
  secret: string,
  seen = new WeakSet<object>(),
): boolean {
  if (typeof value === 'string') return value.includes(secret);
  if (typeof value !== 'object' || value === null) return false;
  if (seen.has(value)) return false;
  seen.add(value);
  if (
    typeof (value as { message?: unknown }).message === 'string' &&
    (value as { message: string }).message.includes(secret)
  ) {
    return true;
  }
  if (
    typeof (value as { stack?: unknown }).stack === 'string' &&
    (value as { stack: string }).stack.includes(secret)
  ) {
    return true;
  }
  if (
    'cause' in value &&
    containsSecret((value as { cause?: unknown }).cause, secret, seen)
  ) {
    return true;
  }
  if (
    'errors' in value &&
    containsSecret((value as { errors?: unknown }).errors, secret, seen)
  ) {
    return true;
  }
  for (const key of Reflect.ownKeys(value)) {
    if (typeof key === 'string' && key.includes(secret)) return true;
    try {
      if (containsSecret(Reflect.get(value, key), secret, seen)) return true;
    } catch {
      // 跳过只读或抛错的访问器属性
    }
  }
  return false;
}

const AUTH_TOKEN = 'synth-realtime-auth-token-8a2f7c19';
const SESSION_TOKEN = 'synth-realtime-session-token-3d6e9b41';
const WS_TICKET = 'synth-realtime-ws-ticket-7c4a1e85';
const SECRETS = [AUTH_TOKEN, SESSION_TOKEN, WS_TICKET];

function createCredentialConfig(): NativeRequestConfig {
  return {
    url: '/system/auth/websocket-ticket',
    headers: new AxiosHeaders({
      Authorization: `Bearer ${AUTH_TOKEN}`,
    }),
    __session: {
      generation: 'gen-realtime-test',
      token: SESSION_TOKEN,
    },
  };
}

function createBusinessError(message = '访问凭据已过期') {
  const config = createCredentialConfig();
  return new BusinessError(
    {
      code: 1_004_003,
      message,
      data: null,
      error: null,
    },
    config,
  );
}

function createAxiosCredentialError() {
  const config = createCredentialConfig();
  return new AxiosError(
    'Request failed with status code 500',
    'ERR_BAD_RESPONSE',
    config as ConstructorParameters<typeof AxiosError>[2],
  );
}

function createTicketDomException() {
  return new DOMException(
    `Failed to construct 'WebSocket': Refused to connect to 'wss://example.com/api/ws?ticket=${WS_TICKET}&audience=system'`,
    'SecurityError',
  );
}

function expectCallsHaveNoSecrets(calls: unknown[][]) {
  expect(calls.length).toBeGreaterThan(0);
  for (const call of calls) {
    for (const arg of call) {
      for (const secret of SECRETS) {
        expect(containsSecret(arg, secret)).toBe(false);
      }
    }
  }
}

it('后端业务错误与 AxiosError 经 onError 输出时不含请求凭据和票据', () => {
  const consoleError = vi
    .spyOn(console, 'error')
    .mockImplementation(() => undefined);
  onTestFinished(() => consoleError.mockRestore());

  const marker = crypto.randomUUID();
  realtimePorts.onError(createBusinessError(marker));
  realtimePorts.onError(createAxiosCredentialError());

  expect(consoleError).toHaveBeenCalledTimes(2);
  expectCallsHaveNoSecrets(consoleError.mock.calls);
  expect(containsSecret(consoleError.mock.calls, marker)).toBe(false);
  expect(consoleError).toHaveBeenNthCalledWith(1, '[realtime]', '实时连接出错');
  expect(consoleError).toHaveBeenNthCalledWith(2, '[realtime]', '实时连接出错');
});

it('含一次性票据的 DOMException 经 onError 输出时不含请求凭据和票据', () => {
  const consoleError = vi
    .spyOn(console, 'error')
    .mockImplementation(() => undefined);
  onTestFinished(() => consoleError.mockRestore());

  realtimePorts.onError(createTicketDomException());

  expect(consoleError).toHaveBeenCalledTimes(1);
  expectCallsHaveNoSecrets(consoleError.mock.calls);
  expect(consoleError).toHaveBeenCalledWith('[realtime]', '实时连接出错');
});

it('包裹上述错误的 AggregateError 经 onError 输出时不含请求凭据和票据', () => {
  const consoleError = vi
    .spyOn(console, 'error')
    .mockImplementation(() => undefined);
  onTestFinished(() => consoleError.mockRestore());

  const aggregate = new AggregateError(
    [
      createBusinessError(),
      createAxiosCredentialError(),
      createTicketDomException(),
    ],
    '实时事件处理失败',
  );
  realtimePorts.onError(aggregate);

  expect(consoleError).toHaveBeenCalledTimes(1);
  expectCallsHaveNoSecrets(consoleError.mock.calls);
  expect(consoleError).toHaveBeenCalledWith('[realtime]', '实时连接出错');
});
