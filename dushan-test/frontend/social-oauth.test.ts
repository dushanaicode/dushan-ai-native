import {
  afterEach,
  assert,
  beforeEach,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import {
  SessionChangedError,
  SessionCoordinator,
  type SessionSnapshot,
} from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import {
  beginSocialOAuth,
  consumeSocialContext,
  rewriteSocialCallbackForHash,
  socialCallbackCode,
  socialCallbackUri,
} from '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/social-oauth';

const stubs = vi.hoisted(() => ({
  redirect: vi.fn(),
  snapshot: {
    generation: 'gen-initial',
    token: null,
    userId: null,
  } as SessionSnapshot,
}));
let session: SessionCoordinator;
vi.mock('#/api/core/auth', () => ({ socialAuthRedirectApi: stubs.redirect }));
vi.mock('#/services/session/runtime', () => ({ getSession: () => session }));
beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  vi.stubEnv('BASE_URL', '/admin/');
  stubs.snapshot = { generation: 'gen-initial', token: null, userId: null };
  session = new SessionCoordinator({
    expire: async () => {},
    lock: (run) => run(),
    read: () => stubs.snapshot,
    refresh: async () => ({ accessToken: 'next', userId: '1' }),
    subscribe: () => () => {},
    write: (next) => {
      stubs.snapshot = next;
    },
  });
});
afterEach(() => {
  session.dispose();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

it('跳转前只保存按state索引的流程信息与发起代次且不含凭据，读取一次后删除', async () => {
  stubs.redirect.mockResolvedValue(
    'https://oapi.dingtalk.com/connect/qrconnect?state=one-time',
  );
  const navigate = vi
    .spyOn(window.location, 'assign')
    .mockImplementation(() => {});
  const request = {
    type: 20,
    codeParameter: 'code',
    returnPath: '/workbench',
  };
  const expectedStored = {
    ...request,
    sessionGeneration: 'gen-initial',
  };
  await beginSocialOAuth(request);
  expect(stubs.redirect).toHaveBeenCalledExactlyOnceWith(
    20,
    socialCallbackUri(),
  );
  const stored = sessionStorage.getItem('dushan:social-oauth:one-time');
  assert(stored);
  expect(JSON.parse(stored)).toStrictEqual(expectedStored);
  expect(stored).not.toContain('token');
  expect(socialCallbackUri()).toContain('/admin/auth/social-login');
  expect(navigate).toHaveBeenCalledOnce();
  expect(consumeSocialContext('one-time')).toEqual(expectedStored);
  expect(() => consumeSocialContext('one-time')).toThrow();
});

it.each([
  'javascript:alert(1)',
  'https://vendor.example/no-state',
  'https://vendor.example/?state=a&state=b',
])('拒绝不符合授权契约的URL：%s', async (url) => {
  stubs.redirect.mockResolvedValue(url);
  const navigate = vi
    .spyOn(window.location, 'assign')
    .mockImplementation(() => {});
  await expect(
    beginSocialOAuth({ type: 30, codeParameter: 'code', returnPath: '' }),
  ).rejects.toThrow();
  expect(navigate).not.toHaveBeenCalled();
  expect(sessionStorage.length).toBe(0);
});

it('拒绝外站返回地址和未知state，回调参数重复或选错渠道时拒绝', async () => {
  await expect(
    beginSocialOAuth({
      type: 20,
      codeParameter: 'code',
      returnPath: '//evil.example',
    }),
  ).rejects.toThrow();
  expect(stubs.redirect).not.toHaveBeenCalled();
  expect(() => consumeSocialContext('unknown')).toThrow();
  expect(socialCallbackCode('code', { code: 'ding-code' })).toBe('ding-code');
  expect(socialCallbackCode('authCode', { authCode: 'ding-v2' })).toBe(
    'ding-v2',
  );
  expect(socialCallbackCode('auth_code', { auth_code: 'alipay-code' })).toBe(
    'alipay-code',
  );
  expect(() => socialCallbackCode('code', { code: ['a', 'b'] })).toThrow();
  expect(() =>
    socialCallbackCode('auth_code', { code: 'wrong-parameter' }),
  ).toThrow();
});

const emptyRequest = { type: 20, codeParameter: 'code', returnPath: '' };
const emptyContext = {
  ...emptyRequest,
  sessionGeneration: 'gen-initial',
};

it('空返回地址仍可发起授权并原样保存', async () => {
  const url = 'https://vendor.example/?state=empty';
  stubs.redirect.mockResolvedValue(url);
  const navigate = vi
    .spyOn(window.location, 'assign')
    .mockImplementation(() => {});

  await beginSocialOAuth(emptyRequest);

  expect(navigate).toHaveBeenCalledWith(url);
  expect(
    JSON.parse(sessionStorage.getItem('dushan:social-oauth:empty')!),
  ).toEqual(emptyContext);
});

it('拉取授权地址期间会话换代时拒绝落盘与跳转，并拒绝缺少代次的旧上下文', async () => {
  const pending = Promise.withResolvers<string>();
  stubs.redirect.mockReturnValueOnce(pending.promise);
  const navigate = vi
    .spyOn(window.location, 'assign')
    .mockImplementation(() => {});

  const task = beginSocialOAuth(emptyRequest);
  stubs.snapshot = { generation: 'gen-peer', token: 'peer-token', userId: '8' };
  pending.resolve('https://vendor.example/?state=stale-redirect');
  await expect(task).rejects.toBeInstanceOf(SessionChangedError);
  expect(navigate).not.toHaveBeenCalled();
  expect(sessionStorage.length).toBe(0);

  sessionStorage.setItem(
    'dushan:social-oauth:legacy',
    JSON.stringify(emptyRequest),
  );
  expect(() => consumeSocialContext('legacy')).toThrow();
});

it('读取上下文时保留空返回地址', () => {
  sessionStorage.setItem(
    'dushan:social-oauth:empty',
    JSON.stringify(emptyContext),
  );
  expect(consumeSocialContext('empty').returnPath).toBe('');
});

it('读取上下文时拒绝外站返回地址', () => {
  sessionStorage.setItem(
    'dushan:social-oauth:outside',
    JSON.stringify({ ...emptyContext, returnPath: '//outside.example' }),
  );
  expect(() => consumeSocialContext('outside')).toThrow('只允许应用内跳转');
});

const callbackPath = '/admin/auth/social-login';
const search = '?state=a%2Fb+c&code=c%2Bd&tag=2&tag=1';

it.each([
  ['hash', `${callbackPath}${search}`, `/admin/#/auth/social-login${search}`],
  ['hash', `/admin/auth/login${search}`, null],
  ['hash', `/auth/social-login${search}`, null],
  ['hash', `${callbackPath}${search}#/auth/login`, null],
  ['history', `${callbackPath}${search}`, null],
] as const)('%s 模式处理地址 %s', (mode, input, target) => {
  vi.stubEnv('VITE_ROUTER_HISTORY', mode);
  const originalUrl = location.href;
  const originalState = history.state;
  onTestFinished(() => history.replaceState(originalState, '', originalUrl));
  history.replaceState(null, '', input);
  const replace = vi.spyOn(history, 'replaceState');

  rewriteSocialCallbackForHash();

  expect(location.href).toBe(new URL(target ?? input, originalUrl).href);
  expect(replace).toHaveBeenCalledTimes(target === null ? 0 : 1);
});
