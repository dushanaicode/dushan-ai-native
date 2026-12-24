import { createApp, h, nextTick, reactive } from 'vue';

import { afterEach, assert, beforeEach, expect, it, vi } from 'vitest';

import SocialLoginOptions from '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/social-login-options.vue';

const stubs = vi.hoisted(() => ({
  providers: vi.fn(),
  begin: vi.fn(),
  sessionSnapshot: { generation: 'gen-login', token: null, userId: null },
}));
vi.mock('#/api/core/auth', () => ({ getSocialProvidersApi: stubs.providers }));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: () => stubs.sessionSnapshot }),
}));
vi.mock('vue-router', () => ({
  useRoute: () => ({ query: { redirect: '/workbench' } }),
}));
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock(
  '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/social-oauth',
  async (original) => ({
    ...(await original<object>()),
    beginSocialOAuth: stubs.begin,
  }),
);
const cleanups: Array<() => void> = [];
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv('VITE_APP_SOCIAL_LOGIN_ENABLE', 'true');
});
afterEach(() => {
  for (const close of cleanups.splice(0)) close();
  vi.unstubAllEnvs();
});
function mount() {
  const props = reactive({ disabled: false });
  const element = document.createElement('div');
  const app = createApp(() => h(SocialLoginOptions, props));
  app.mount(element);
  cleanups.push(() => app.unmount());
  return { props, element };
}

it('读取渠道并使用本站流程发起授权', async () => {
  stubs.providers.mockResolvedValue([
    {
      type: 20,
      source: 'DINGTALK',
      name: '钉钉',
      mode: 'browser',
      codeParameter: 'code',
    },
    {
      type: 30,
      source: 'WECHAT_ENTERPRISE',
      name: '企业微信',
      mode: 'browser',
      codeParameter: 'code',
    },
  ]);
  const { element } = mount();
  expect(stubs.providers).toHaveBeenCalledExactlyOnceWith();
  await vi.waitFor(() =>
    expect(element.querySelectorAll('button')).toHaveLength(2),
  );
  expect(element.textContent).toContain('钉钉');
  expect(element.textContent).toContain('企业微信');
  element
    .querySelector<HTMLButtonElement>('button[aria-label="钉钉"]')!
    .click();
  await vi.waitFor(() =>
    expect(stubs.begin).toHaveBeenCalledExactlyOnceWith(
      {
        type: 20,
        codeParameter: 'code',
        returnPath: '/workbench',
      },
      stubs.sessionSnapshot,
    ),
  );
});

it('关闭开关不查询、不渲染入口或错误', async () => {
  vi.stubEnv('VITE_APP_SOCIAL_LOGIN_ENABLE', 'false');
  const { element } = mount();
  await nextTick();
  expect(stubs.providers).not.toHaveBeenCalled();
  expect(element.textContent).toBe('');
});

it('禁用期间丢弃迟到的有效渠道，重新启用后只显示本次结果', async () => {
  const provider = {
    type: 20,
    name: '钉钉',
    source: 'DINGTALK',
    mode: 'browser',
    codeParameter: 'code',
  };
  const pending = Promise.withResolvers<(typeof provider)[]>();
  stubs.providers
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValueOnce([provider]);
  const { props, element } = mount();
  expect(stubs.providers).toHaveBeenCalledExactlyOnceWith();
  props.disabled = true;
  await nextTick();
  pending.resolve([{ ...provider, name: '旧渠道' }]);
  await pending.promise;
  await nextTick();
  expect(element.textContent).toBe('');
  expect(stubs.providers).toHaveBeenCalledOnce();

  props.disabled = false;
  await vi.waitFor(() => expect(element.textContent).toContain('钉钉'));
  expect(stubs.providers.mock.calls).toStrictEqual([[], []]);
  expect(element.textContent).not.toContain('旧渠道');
});

it('加载渠道失败时显示重试入口，重试成功后清除提示', async () => {
  stubs.providers
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValueOnce([]);
  const { element } = mount();
  await vi.waitFor(() =>
    expect(element.textContent).toContain('socialLogin.loadFailed'),
  );
  const retry = element.querySelector('button');
  assert(retry);
  expect(retry.textContent).toContain('socialLogin.retry');
  retry.click();
  await vi.waitFor(() => expect(stubs.providers).toHaveBeenCalledTimes(2));
  expect(element.textContent).toBe('');
});
