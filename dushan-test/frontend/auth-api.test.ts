import { preferences, updatePreferences } from '@vben/preferences';

import {
  afterEach,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

const calls = vi.hoisted(
  () =>
    [] as Array<{
      client: 'anonymous' | 'authentication' | 'request';
      config?: Record<string, unknown>;
      data?: unknown;
      method: string;
      url: string;
    }>,
);
const replies = vi.hoisted(() => ({ value: undefined as unknown }));

function client(name: 'anonymous' | 'authentication' | 'request') {
  const record =
    (method: string) =>
    (url: string, data?: unknown, config?: Record<string, unknown>) => {
      // get(url, config) 与 post(url, data, config) 的签名不同，按实参归位。
      calls.push(
        method === 'get'
          ? {
              client: name,
              config: data as Record<string, unknown>,
              method,
              url,
            }
          : { client: name, config, data, method, url },
      );
      return Promise.resolve(replies.value);
    };
  return { get: record('get'), post: record('post') };
}

vi.mock('#/api/request', () => ({
  anonymousClient: client('anonymous'),
  authenticationClient: client('authentication'),
  requestClient: client('request'),
}));

const {
  getSocialProvidersApi,
  socialAuthRedirectApi,
  socialLoginApi,
  isRegistrationEnabled,
  registerApi,
  getPermissionInfoApi,
  loginApi,
  logoutApi,
  refreshTokenApi,
  sendLoginSmsApi,
  smsLoginApi,
  sendRecoveryCodeApi,
  resetPasswordApi,
} = await import('../../dushan-frontend/apps/web-ele/src/api/core/auth');
const { consumeQrLogin, createQrLogin, scanQrLogin } =
  await import('../../dushan-frontend/apps/web-ele/src/api/core/qr-login');
const { getDictionaryDataApi } =
  await import('../../dushan-frontend/apps/web-ele/src/api/core/dictionary');

function permissionInfoBody() {
  return {
    menus: [
      {
        alwaysShow: true,
        children: null,
        component: 'system/user/index',
        componentName: 'SystemUser',
        dataPermission: false,
        icon: 'ep:user',
        id: '10000000000101',
        keepAlive: true,
        kind: 'page',
        name: '用户管理',
        parentId: '0',
        path: '/user',
        url: null,
        visible: true,
      },
    ],
    permissions: ['system:user:query'],
    roles: ['super_admin'],
    user: {
      avatar: '',
      deptId: '10000000000001',
      email: null,
      id: '10000000000001',
      nickname: '渡山管理员',
      username: 'admin',
    },
  };
}

beforeEach(() => {
  calls.length = 0;
  replies.value = undefined;
});

afterEach(() => vi.unstubAllEnvs());

describe('核心接口与后端真实端点对齐', () => {
  it('查询渠道、授权跳转和社交登录携带浏览器凭据', async () => {
    replies.value = [
      {
        type: 20,
        source: 'DINGTALK',
        name: '钉钉',
        mode: 'browser',
        codeParameter: 'code',
      },
    ];
    await expect(getSocialProvidersApi()).resolves.toEqual(replies.value);
    expect(calls[0]).toStrictEqual({
      client: 'anonymous',
      method: 'get',
      url: '/system/auth/social-providers',
      config: { withCredentials: true, errorMessageMode: 'form' },
    });
    replies.value = 'https://vendor.example/authorize?state=generated';
    await expect(
      socialAuthRedirectApi(20, 'https://app.example/auth/social-login'),
    ).resolves.toBe(replies.value);
    expect(calls[1]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      url: '/system/auth/social-auth-redirect',
      data: undefined,
      config: {
        withCredentials: true,
        params: {
          type: 20,
          redirectUri: 'https://app.example/auth/social-login',
        },
      },
    });
    replies.value = { accessToken: 'social-token', userId: '1' };
    await expect(
      socialLoginApi({ type: 20, code: 'code', state: 'state' }),
    ).resolves.toEqual(replies.value);
    expect(calls[2]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      url: '/system/auth/social-login',
      data: { type: 20, code: 'code', state: 'state' },
      config: { withCredentials: true, errorMessageMode: 'form' },
    });
    expect(calls).toHaveLength(3);
  });

  it.each([
    ['false', false, false],
    ['false', true, false],
    ['true', false, false],
    ['true', true, true],
    [undefined, true, false],
    ['true', 'true', false],
  ])(
    '注册入口要求双端明确开启：%s / %s',
    async (frontend, backend, enabled) => {
      vi.stubEnv('VITE_APP_REGISTER_ENABLE', frontend);
      replies.value = backend;
      await expect(isRegistrationEnabled()).resolves.toBe(enabled);
      expect(calls).toHaveLength(frontend === 'true' ? 1 : 0);
    },
  );

  it('注册配置请求失败时保持关闭', async () => {
    vi.stubEnv('VITE_APP_REGISTER_ENABLE', 'true');
    replies.value = Promise.reject(new Error('offline'));
    await expect(isRegistrationEnabled()).resolves.toBe(false);
  });

  it('注册只提交声明字段并接收登录令牌', async () => {
    replies.value = { accessToken: 'registered', userId: '1' };
    const params = {
      username: 'newuser',
      nickname: 'New',
      password: 'Password123',
      verification: 'proof',
      confirmPassword: 'Password123',
    };
    await expect(registerApi(params)).resolves.toEqual(replies.value);
    expect(calls[0]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      url: '/system/auth/register',
      config: { withCredentials: true },
      data: {
        username: 'newuser',
        nickname: 'New',
        password: 'Password123',
        verification: 'proof',
      },
    });
  });
  it('找回密码的短信和邮箱渠道使用同一协议，确认密码不提交', async () => {
    replies.value = 6;
    await expect(
      sendRecoveryCodeApi({
        channel: 'email',
        email: 'user@example.com',
        verification: 'proof',
      }),
    ).resolves.toBe(6);
    expect(calls[0]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      config: { withCredentials: true },
      url: '/system/auth/send-password-reset-code',
      data: {
        channel: 'email',
        email: 'user@example.com',
        verification: 'proof',
      },
    });
    replies.value = true;
    await expect(
      resetPasswordApi({
        channel: 'sms',
        mobile: '13800001001',
        code: '1234',
        password: 'Changed123',
      }),
    ).resolves.toBe(true);
    expect(calls[1]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      config: { withCredentials: true },
      url: '/system/auth/reset-password',
      data: {
        channel: 'sms',
        mobile: '13800001001',
        code: '1234',
        password: 'Changed123',
      },
    });
  });

  it('短信发送带登录场景和人机验证凭证，返回实际验证码长度', async () => {
    replies.value = 4;
    await expect(
      sendLoginSmsApi({
        mobile: '13800001001',
        verification: 'proof',
      }),
    ).resolves.toBe(4);
    expect(calls[0]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      config: { withCredentials: true },
      url: '/system/auth/send-sms-code',
      data: {
        mobile: '13800001001',
        scene: 21,
        verification: 'proof',
      },
    });
  });

  it('手机号登录只提交手机号和验证码并接收登录令牌', async () => {
    replies.value = { accessToken: 'sms-token', userId: '1' };
    await expect(
      smsLoginApi({ mobile: '13800001001', code: '8888' }),
    ).resolves.toEqual(replies.value);
    expect(calls[0]).toStrictEqual({
      client: 'anonymous',
      method: 'post',
      config: { withCredentials: true },
      url: '/system/auth/sms-login',
      data: { mobile: '13800001001', code: '8888' },
    });
  });

  it('账号或密码为空时在发送请求前拒绝登录', async () => {
    for (const params of [
      { username: '', password: 'secret' },
      { username: 'admin', password: '' },
    ]) {
      await expect(loginApi(params)).rejects.toThrow('登录需要用户名和密码');
    }
    expect(calls).toHaveLength(0);
  });

  it('显式提供空字符串或非字符串 newPassword 时在调用入口直接拒绝，不回退为普通登录', async () => {
    for (const badNewPassword of [
      '',
      null as unknown as string,
      123 as unknown as string,
    ]) {
      await expect(
        loginApi({
          username: 'admin',
          password: 'secret',
          newPassword: badNewPassword,
        }),
      ).rejects.toThrow(TypeError);
    }
    expect(calls).toHaveLength(0);
  });

  it('登录返回空令牌或缺少令牌时拒绝建立会话', async () => {
    for (const body of [{ accessToken: '' }, {}]) {
      replies.value = body;
      await expect(
        loginApi({ username: 'admin', password: 'secret' }),
      ).rejects.toThrow('登录接口必须返回非空令牌');
    }
  });

  it('扫码创建和消费使用匿名凭据，扫描由当前登录会话发起', async () => {
    const ticket = 'a'.repeat(43);
    const code = '123456';
    const expiresAt = Date.now() + 180000;
    replies.value = { code, expiresAt, pollInterval: 2000, ticket };
    await expect(createQrLogin()).resolves.toStrictEqual(replies.value);
    replies.value = {
      browser: 'Chrome',
      code,
      expiresAt,
      ip: '192.168.1.10',
      status: 'scanned',
    };
    const session = { generation: 'g1', token: 'access-token' };
    await expect(scanQrLogin(ticket, session)).resolves.toStrictEqual(
      replies.value,
    );
    replies.value = { accessToken: 'qr-token', userId: '1', expiresTime: 1 };
    await expect(consumeQrLogin(ticket)).resolves.toStrictEqual({
      accessToken: 'qr-token',
      userId: '1',
    });
    expect(calls).toStrictEqual([
      {
        client: 'anonymous',
        config: { withCredentials: true },
        data: {},
        method: 'post',
        url: '/system/auth/qr-login/create',
      },
      {
        client: 'request',
        config: { __session: session },
        data: { ticket },
        method: 'post',
        url: '/system/auth/qr-login/scan',
      },
      {
        client: 'anonymous',
        config: { withCredentials: true },
        data: { ticket },
        method: 'post',
        url: '/system/auth/qr-login/consume',
      },
    ]);
  });

  it('登录打 /system/auth/login，只送后端声明的三个字段', async () => {
    replies.value = {
      accessToken: 'token-1',
      expiresTime: 1,
      userId: '1',
    };
    await expect(
      loginApi({ password: 'Fixture-Passw0rd!', username: 'admin' }),
    ).resolves.toMatchObject({ accessToken: 'token-1' });
    expect(calls).toStrictEqual([
      {
        client: 'anonymous',
        config: { errorMessageMode: 'form', withCredentials: true },
        data: {
          password: 'Fixture-Passw0rd!',
          username: 'admin',
          verification: undefined,
        },
        method: 'post',
        url: '/system/auth/login',
      },
    ]);
  });

  it('登录提供 newPassword 时附带原值', async () => {
    replies.value = { accessToken: 'token-new-password', userId: '1' };
    await expect(
      loginApi({
        newPassword: 'Changed123!',
        password: 'Fixture-Passw0rd!',
        username: 'admin',
        verification: 'proof',
      }),
    ).resolves.toEqual(replies.value);
    expect(calls).toStrictEqual([
      {
        client: 'anonymous',
        config: { errorMessageMode: 'form', withCredentials: true },
        data: {
          newPassword: 'Changed123!',
          password: 'Fixture-Passw0rd!',
          username: 'admin',
          verification: 'proof',
        },
        method: 'post',
        url: '/system/auth/login',
      },
    ]);
  });

  it.each([undefined, null, 1, '0', '01', ' 1', '9223372036854775808'])(
    '首次登录、扫码消费与刷新均拒绝不合约的用户编号 %s',
    async (userId) => {
      replies.value = { accessToken: 'issued', userId };
      const results = await Promise.allSettled([
        loginApi({ username: 'fixture', password: 'fixture' }),
        consumeQrLogin('a'.repeat(43)),
        refreshTokenApi(new AbortController().signal, 'access-token-1'),
      ]);
      expect(calls.map((call) => call.url)).toEqual([
        '/system/auth/login',
        '/system/auth/qr-login/consume',
        '/system/auth/refresh-token',
      ]);
      for (const result of results) {
        expect(result).toMatchObject({
          reason: expect.objectContaining({
            message: expect.stringContaining('用户编号'),
          }),
          status: 'rejected',
        });
      }
    },
  );

  it.each([false, null, undefined, 1, 'true'])(
    '注销拒绝未得到布尔真确认的响应 %s',
    async (value) => {
      replies.value = value;
      await expect(logoutApi('original')).rejects.toThrow('远端注销结果未确认');
      expect(calls.map((call) => call.url)).toEqual(['/system/auth/logout']);
    },
  );

  it('刷新保留主体和令牌并携带原访问令牌与凭据，拒绝空访问令牌', async () => {
    replies.value = { accessToken: 'token-2', expiresTime: 2, userId: '1' };
    const signal = new AbortController().signal;
    await expect(refreshTokenApi(signal, 'token-1')).resolves.toEqual({
      accessToken: 'token-2',
      userId: '1',
    });
    expect(calls[0]).toMatchObject({
      client: 'authentication',
      config: {
        headers: { Authorization: 'Bearer token-1' },
        signal,
        withCredentials: true,
      },
      method: 'post',
      url: '/system/auth/refresh-token',
    });
    await expect(refreshTokenApi(signal, '')).rejects.toThrow(
      new TypeError('刷新令牌必须提供非空原访问令牌'),
    );
    expect(calls).toHaveLength(1);
  });

  it('刷新返回空令牌或缺字段时报协议错误，不把无效令牌写回会话', async () => {
    const signal = new AbortController().signal;
    for (const body of [{ accessToken: '' }, {}, 'token-as-string']) {
      replies.value = body;
      await expect(refreshTokenApi(signal, 'token-1')).rejects.toThrow(
        '刷新接口必须返回非空令牌',
      );
    }
  });

  it('退出有令牌时带 Authorization 与凭据，后端据此撤销会话族', async () => {
    replies.value = true;
    await logoutApi('token-3');
    expect(calls[0]).toMatchObject({
      client: 'authentication',
      config: {
        headers: { Authorization: 'Bearer token-3' },
        withCredentials: true,
      },
      method: 'post',
      url: '/system/auth/logout',
    });
  });

  it('退出无令牌时发出 POST /system/auth/logout，不带 Authorization 且带凭据，并拒绝空字符串令牌', async () => {
    replies.value = true;
    await logoutApi(null);
    expect(calls[0]).toEqual({
      client: 'authentication',
      config: { withCredentials: true },
      data: undefined,
      method: 'post',
      url: '/system/auth/logout',
    });
    expect(
      (calls[0]!.config as { headers?: Record<string, unknown> }).headers,
    ).toBeUndefined();

    await expect(logoutApi('')).rejects.toThrow(
      new TypeError('退出登录的访问令牌必须是非空字符串或 null'),
    );
    expect(calls).toHaveLength(1);
  });

  it('退出接口支持透传取消信号，且在不携带刷新 Cookie 时禁用浏览器凭据并要求非空访问令牌', async () => {
    replies.value = true;
    const signal = new AbortController().signal;
    await logoutApi('token-4', { signal });
    expect(calls[0]).toEqual({
      client: 'authentication',
      config: {
        headers: { Authorization: 'Bearer token-4' },
        signal,
        withCredentials: true,
      },
      data: undefined,
      method: 'post',
      url: '/system/auth/logout',
    });

    await logoutApi('token-5', { includeRefreshCookie: false, signal });
    expect(calls[1]).toEqual({
      client: 'authentication',
      config: {
        adapter: 'fetch',
        headers: { Authorization: 'Bearer token-5' },
        signal,
        withCredentials: false,
      },
      data: undefined,
      method: 'post',
      url: '/system/auth/logout',
    });

    await expect(
      logoutApi(null, { includeRefreshCookie: false }),
    ).rejects.toThrow(TypeError);
    expect(calls).toHaveLength(2);
  });

  it('权限信息一次取回并投影为 Vben UserInfo，homePath 由应用偏好提供', async () => {
    const { defaultHomePath } = preferences.app;
    onTestFinished(() => updatePreferences({ app: { defaultHomePath } }));
    updatePreferences({ app: { defaultHomePath: '/home' } });

    replies.value = permissionInfoBody();
    const info = await getPermissionInfoApi();
    expect(calls[0]).toMatchObject({
      client: 'request',
      method: 'get',
      url: '/system/auth/get-permission-info',
    });
    expect(info.user).toEqual({
      avatar: '',
      desc: '',
      homePath: '/home',
      realName: '渡山管理员',
      roles: ['super_admin'],
      token: '',
      userId: '10000000000001',
      username: 'admin',
    });
    expect(info.permissions).toEqual(['system:user:query']);
    expect(info.menus).toMatchObject([
      { component: '/system/user/index.vue', order: 0, title: '用户管理' },
    ]);
  });

  it('权限信息缺少必填字段时报协议错误，不产生半个登录态', async () => {
    for (const body of [
      { ...permissionInfoBody(), roles: [''] },
      { ...permissionInfoBody(), user: { id: '1' } },
      { ...permissionInfoBody(), permissions: ['ok', 1] },
      { ...permissionInfoBody(), menus: [{ id: '1' }] },
      null,
    ]) {
      replies.value = body;
      // 协议校验失败即 zod 解析错误；测试目录不解析 @vben/common-ui，按错误名断言。
      await expect(getPermissionInfoApi()).rejects.toThrow(
        expect.objectContaining({ name: 'ZodError' }),
      );
    }
  });

  it('字典打 /system/dict/data/simple-list 并透传取消信号', async () => {
    replies.value = [];
    const signal = new AbortController().signal;
    await getDictionaryDataApi(signal);
    expect(calls[0]).toMatchObject({
      client: 'request',
      config: { signal },
      method: 'get',
      url: '/system/dict/data/simple-list',
    });
  });
});
