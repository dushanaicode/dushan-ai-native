import { createApp, nextTick } from 'vue';

import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { SessionCoordinator } from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import SocialLogin from '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/social-login.vue';

const stubs = vi.hoisted(() => ({
  context: {
    type: 20,
    codeParameter: 'code',
    returnPath: '/workbench',
  } as Record<string, unknown>,
  user: { userId: '501', homePath: '/home' },
  session: {
    generation: 'current',
    userId: '501' as null | string,
    token: 'token' as null | string,
  },
  consume: vi.fn(),
  social: vi.fn(),
  login: vi.fn(),
  bind: vi.fn(),
  begin: vi.fn(),
  replace: vi.fn(),
  info: vi.fn(),
  verify: vi.fn(),
  purpose: '',
  submit: undefined as ((values: Record<string, unknown>) => void) | undefined,
}));
vi.mock('#/store', () => ({
  useAuthStore: () => ({
    authSocialLogin: stubs.social,
    authLogin: stubs.login,
    fetchUserInfo: stubs.info,
  }),
}));
vi.mock('@vben/stores', () => ({
  useUserStore: () => ({ userInfo: stubs.user }),
}));
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: { code: 'once-code', state: 'once-state' } }),
  useRouter: () => ({ replace: stubs.replace }),
}));
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/api/system/social/user', () => ({ bindSocialUser: stubs.bind }));
let session: SessionCoordinator;
vi.mock('#/services/session/runtime', () => ({ getSession: () => session }));
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock(
  '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/social-oauth',
  async (original) => ({
    ...(await original<object>()),
    consumeSocialContext: stubs.consume,
    beginSocialOAuth: stubs.begin,
  }),
);
vi.mock('#/api/core/auth', () => ({ socialAuthRedirectApi: vi.fn() }));
vi.mock('#/components', async () => {
  const { defineComponent, h } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      props: { purpose: String },
      setup(props, { expose }) {
        stubs.purpose = props.purpose!;
        expose({ verify: stubs.verify });
        return () => h('div');
      },
    }),
  };
});
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/ui/authentication/login.vue',
  async () => {
    const { defineComponent, h } = await import('vue');
    return {
      default: defineComponent({
        emits: ['submit'],
        setup(_, { emit }) {
          stubs.submit = (values) => emit('submit', values);
          return () => h('div', { 'data-binding-form': '' });
        },
      }),
    };
  },
);
const cleanups: Array<() => void> = [];
beforeEach(() => {
  vi.clearAllMocks();
  stubs.context = {
    type: 20,
    codeParameter: 'code',
    returnPath: '/workbench',
    sessionGeneration: 'current',
  };
  stubs.session = { generation: 'current', userId: '501', token: 'token' };
  session = new SessionCoordinator({
    read: () => stubs.session,
    write: vi.fn(),
    expire: vi.fn(),
    refresh: vi.fn(),
    lock: vi.fn(),
    subscribe: vi.fn(),
  });
  stubs.consume.mockImplementation(() => stubs.context);
  stubs.info.mockResolvedValue(stubs.user);
  stubs.verify.mockResolvedValue({ verification: 'proof' });
  stubs.login.mockImplementation(async (_, success) => {
    await success();
  });
  stubs.social.mockImplementation(async (_, success) => {
    await success();
  });
});
afterEach(() => {
  for (const close of cleanups.splice(0)) close();
  session.dispose();
});
async function mount() {
  const element = document.createElement('div');
  const app = createApp(SocialLogin);
  app.mount(element);
  cleanups.push(() => app.unmount());
  await nextTick();
  return element;
}

it('已绑定回调只调用社交登录，并复用返回路径', async () => {
  await mount();
  await vi.waitFor(() =>
    expect(stubs.replace).toHaveBeenCalledWith('/workbench'),
  );
  expect(stubs.consume).toHaveBeenCalledExactlyOnceWith('once-state');
  expect(stubs.social).toHaveBeenCalledExactlyOnceWith(
    { type: 20, code: 'once-code', state: 'once-state' },
    expect.any(Function),
    stubs.session,
  );
  expect(stubs.bind).not.toHaveBeenCalled();
});

it('未绑定后验证已有账号，再发起全新授权，不重放旧code/state', async () => {
  stubs.social.mockRejectedValueOnce(
    new BusinessError(
      { code: 1_002_000_005, message: 'not bound', data: null, error: null },
      {},
    ),
  );
  const element = await mount();
  await vi.waitFor(() =>
    expect(element.querySelector('[data-binding-form]')).not.toBeNull(),
  );
  expect(stubs.purpose).toBe('login');
  stubs.submit!({ username: 'admin', password: 'Password123' });
  await vi.waitFor(() =>
    expect(stubs.begin).toHaveBeenCalledExactlyOnceWith(
      {
        type: 20,
        codeParameter: 'code',
        returnPath: '/workbench',
        bindingAccountId: '501',
      },
      stubs.session,
    ),
  );
  expect(stubs.login).toHaveBeenCalledExactlyOnceWith(
    { username: 'admin', password: 'Password123', verification: 'proof' },
    expect.any(Function),
    stubs.session,
  );
  expect(stubs.bind).not.toHaveBeenCalled();
});

it('绑定回调核对现有账号，并把同一会话代次传给请求', async () => {
  stubs.context.bindingAccountId = '501';
  await mount();
  await vi.waitFor(() =>
    expect(stubs.bind).toHaveBeenCalledExactlyOnceWith(
      { type: 20, code: 'once-code', state: 'once-state' },
      stubs.session,
    ),
  );
  expect(stubs.social).not.toHaveBeenCalled();
  expect(stubs.replace).toHaveBeenCalledWith('/workbench');
});

it('绑定期间同账号重新登录导致会话换代时拒绝绑定', async () => {
  stubs.context.bindingAccountId = '501';
  stubs.context.sessionGeneration = 'before-relogin';
  const element = await mount();
  await vi.waitFor(() =>
    expect(element.textContent).toContain('socialLogin.sessionChanged'),
  );
  expect(stubs.info).not.toHaveBeenCalled();
  expect(stubs.bind).not.toHaveBeenCalled();
});

it('绑定期间账号变化时拒绝绑定', async () => {
  stubs.context.bindingAccountId = 'another-account';
  const element = await mount();
  await vi.waitFor(() =>
    expect(element.textContent).toContain('socialLogin.sessionChanged'),
  );
  expect(stubs.bind).not.toHaveBeenCalled();
});

it('绑定回调缺少有效会话时不查询账号、不发起绑定', async () => {
  stubs.context.bindingAccountId = '501';
  stubs.session.token = null;
  const element = await mount();
  await vi.waitFor(() =>
    expect(element.textContent).toContain('socialLogin.sessionChanged'),
  );
  expect(stubs.info).not.toHaveBeenCalled();
  expect(stubs.bind).not.toHaveBeenCalled();
  expect(stubs.replace).not.toHaveBeenCalled();
});

it.each(['查询账号', '提交绑定'])(
  '%s期间会话换代时不采用旧结果',
  async (step) => {
    stubs.context.bindingAccountId = '501';
    const pending = Promise.withResolvers<typeof stubs.user | string>();
    const request = step === '查询账号' ? stubs.info : stubs.bind;
    request.mockReturnValueOnce(pending.promise);
    const element = await mount();
    await vi.waitFor(() => expect(request).toHaveBeenCalledOnce());
    stubs.session = { generation: 'next', userId: '502', token: 'new-token' };
    pending.resolve(step === '查询账号' ? stubs.user : 'bound-id');
    await vi.waitFor(() =>
      expect(element.textContent).toContain('socialLogin.sessionChanged'),
    );
    expect(stubs.bind).toHaveBeenCalledTimes(step === '查询账号' ? 0 : 1);
    expect(stubs.replace).not.toHaveBeenCalled();
  },
);

it('没有本标签页的state上下文时不调用后端、不显示绑定表单', async () => {
  stubs.consume.mockImplementation(() => {
    throw new Error('missing context');
  });
  const element = await mount();
  await vi.waitFor(() =>
    expect(element.textContent).toContain('socialLogin.failed'),
  );
  expect(element.querySelector('[data-binding-form]')).toBeNull();
  expect(stubs.social).not.toHaveBeenCalled();
  expect(stubs.bind).not.toHaveBeenCalled();
});

it('未绑定表单取消验证码不报失败且不提交登录，续绑请求失败保留错误与返回按钮', async () => {
  stubs.social.mockRejectedValueOnce(
    new BusinessError(
      { code: 1_002_000_005, message: 'not bound', data: null, error: null },
      {},
    ),
  );
  const element = await mount();
  await vi.waitFor(() =>
    expect(element.querySelector('[data-binding-form]')).not.toBeNull(),
  );

  stubs.verify.mockRejectedValueOnce(new DOMException('cancelled', 'AbortError'));
  stubs.submit!({ username: 'admin', password: 'Fixture-Passw0rd!' });
  await nextTick();
  expect(element.querySelector('[role="alert"]')).toBeNull();
  expect(stubs.login).not.toHaveBeenCalled();

  stubs.verify.mockResolvedValueOnce({ verification: 'proof' });
  stubs.login.mockRejectedValueOnce(new Error('network down'));
  stubs.submit!({ username: 'admin', password: 'Fixture-Passw0rd!' });
  await vi.waitFor(() =>
    expect(element.querySelector('[role="alert"]')?.textContent).toContain(
      'socialLogin.failed',
    ),
  );
  expect(
    [...element.querySelectorAll('button')].some(
      (btn) => btn.textContent?.trim() === 'authentication.goToLogin',
    ),
  ).toBe(true);
});
