import {
  afterEach,
  assert,
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest';
import { createApp, nextTick } from 'vue';
import { initStores } from '@vben/stores';
import CodeLogin from '../../dushan-frontend/apps/web-ele/src/views/_core/authentication/code-login.vue';

const stubs = vi.hoisted(() => ({
  send: vi.fn(),
  login: vi.fn(),
  sessionSnapshot: { generation: 'sms-gen', token: null, userId: null },
  verify: vi.fn(),
  schema: [] as any[],
  values: {} as Record<string, string>,
  submit: undefined as undefined | ((values: Record<string, string>) => void),
}));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({
    assertCurrent: (expected: unknown) => expected,
    capture: () => stubs.sessionSnapshot,
  }),
}));
vi.mock('#/api/core/auth', () => ({
  sendLoginSmsApi: stubs.send,
}));
vi.mock('#/store', () => ({
  useAuthStore: () => ({ authSmsLogin: stubs.login, loginLoading: false }),
}));
vi.mock('#/services/captcha/ports', () => ({ createCaptchaPorts: () => ({}) }));
vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock('element-plus', () => ({
  ElMessage: { success: vi.fn(), error: vi.fn() },
}));
vi.mock('#/components', async () => {
  const { defineComponent, h } = await import('vue');
  return {
    UnifiedCaptcha: defineComponent({
      setup(_, { expose }) {
        expose({ verify: stubs.verify });
        return () => h('div');
      },
    }),
  };
});
vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/ui/authentication/code-login.vue',
  async () => {
    const { defineComponent, h, watchEffect } = await import('vue');
    return {
      default: defineComponent({
        props: ['formSchema', 'loading'],
        emits: ['submit'],
        setup(props, { emit, expose }) {
          watchEffect(() => {
            stubs.schema = props.formSchema;
          });
          stubs.submit = (values) => emit('submit', values);
          expose({
            getFormApi: () => ({
              setFieldValue: (name: string, value: string) => {
                stubs.values[name] = value;
              },
              getValues: async () => ({ ...stubs.values }),
              validateField: async () => {},
              isFieldValid: async () => true,
            }),
          });
          return () => h('div');
        },
      }),
    };
  },
);

const cleanups: Array<() => void> = [];
async function mountLogin() {
  const app = createApp(CodeLogin);
  await initStores(app, { namespace: 'sms-login-test' });
  const element = document.createElement('div');
  app.mount(element);
  cleanups.push(() => app.unmount());
  await nextTick();
}
beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  stubs.send.mockResolvedValue(4);
  stubs.verify.mockResolvedValue({ verification: 'proof' });
  stubs.login.mockResolvedValue(undefined);
  stubs.values = { mobile: '13800001001', code: '8888' };
});
afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

describe('实际手机号登录页', () => {
  it('人机验证通过后发送，使用服务端验证码长度并清空旧码', async () => {
    stubs.send.mockResolvedValue(6);
    await mountLogin();
    await stubs.schema
      .find((field) => field.fieldName === 'code')
      .componentProps.handleSendCode();
    await nextTick();
    expect(stubs.send).toHaveBeenCalledExactlyOnceWith({
      mobile: '13800001001',
      verification: 'proof',
    });
    const code = stubs.schema.find((field) => field.fieldName === 'code');
    expect(code.componentProps.codeLength).toBe(6);
    expect(code.rules.safeParse('8888').success).toBe(false);
    expect(code.rules.safeParse('123456').success).toBe(true);
    expect(stubs.values.code).toBe('');
  });
  it('取消人机验证不发送短信', async () => {
    stubs.verify.mockRejectedValue(new Error('cancelled'));
    await mountLogin();
    await expect(
      stubs.schema
        .find((field) => field.fieldName === 'code')
        .componentProps.handleSendCode(),
    ).rejects.toThrow('cancelled');
    expect(stubs.send).not.toHaveBeenCalled();
  });
  it('校验过程中切换手机号不改变本次发送目标', async () => {
    const pending = Promise.withResolvers<{ verification: string }>();
    stubs.verify.mockReturnValue(pending.promise);
    await mountLogin();
    const operation = stubs.schema
      .find((field) => field.fieldName === 'code')
      .componentProps.handleSendCode();
    await vi.waitFor(() => expect(stubs.verify).toHaveBeenCalled());
    stubs.values.mobile = '13800001002';
    pending.resolve({ verification: 'proof' });
    await operation;
    expect(stubs.send).toHaveBeenCalledExactlyOnceWith({
      mobile: '13800001001',
      verification: 'proof',
    });
  });
  it('手机号登录只提交手机号与验证码', async () => {
    await mountLogin();
    assert(stubs.submit);
    stubs.submit({ mobile: '13800001001', code: '8888' });
    await nextTick();
    expect(stubs.login).toHaveBeenCalledExactlyOnceWith(
      {
        mobile: '13800001001',
        code: '8888',
      },
      stubs.sessionSnapshot,
    );
  });
});
