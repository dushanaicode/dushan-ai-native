import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { createApp } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { useAccessStore, useUserStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { installSessionAccess } from '../../dushan-frontend/apps/web-ele/src/router/session-access';
import {
  SessionCoordinator,
  type SessionSnapshot,
} from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';
import { useAuthStore } from '../../dushan-frontend/apps/web-ele/src/store/auth';
import ResetPassword from '../../dushan-frontend/apps/web-ele/src/views/_core/profile/modules/reset-pwd.vue';

const stubs = vi.hoisted(() => ({
  handleSubmit: undefined as
    | undefined
    | ((values: Record<string, unknown>) => Promise<void>),
  logoutApi: vi.fn(),
  messageSuccess: vi.fn(),
  resetForm: vi.fn(),
  session: undefined as unknown as SessionCoordinator,
  updatePassword: vi.fn(),
}));

vi.mock('#/api', () => ({
  getPermissionInfoApi: vi.fn(),
  loginApi: vi.fn(),
  logoutApi: stubs.logoutApi,
  registerApi: vi.fn(),
  smsLoginApi: vi.fn(),
  socialLoginApi: vi.fn(),
}));
vi.mock('#/api/core/profile', () => ({
  updateUserProfilePassword: stubs.updatePassword,
}));
vi.mock('#/services/session/runtime', () => ({
  getSession: () => stubs.session,
}));
vi.mock('#/services/password-policy', () => ({
  checkPasswordLength: () => null,
  loadPasswordPolicy: vi.fn(async () => ({ maxBytes: 72, minLength: 8 })),
  passwordLengthMessage: () => '',
}));
vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('element-plus', () => ({
  ElAlert: { render: () => null },
  ElButton: { render: () => null },
  ElMessage: { success: stubs.messageSuccess },
  ElNotification: vi.fn(),
}));
vi.mock('#/adapter/form', async () => {
  const { z } =
    await import('../../dushan-frontend/packages/@core/ui-kit/form-ui/src/index.ts');
  return {
    useVbenForm: (options: any) => {
      stubs.handleSubmit = options.handleSubmit;
      return [{ render: () => null }, { resetForm: stubs.resetForm }];
    },
    z,
  };
});

const cleanups: Array<() => void> = [];

beforeEach(() => {
  vi.resetAllMocks();
  stubs.handleSubmit = undefined;
  stubs.logoutApi.mockResolvedValue(true);
  stubs.updatePassword.mockResolvedValue(true);
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

async function mountResetPassword() {
  let snapshot: SessionSnapshot = {
    generation: 'active-gen',
    userId: '1',
    token: 'old-access-token',
  };
  const session = new SessionCoordinator({
    expire: async () => {},
    lock: (operation) => operation(),
    read: () => snapshot,
    refresh: async () => ({ accessToken: 'refreshed', userId: '1' }),
    subscribe: () => () => {},
    write: (next) => {
      snapshot = next;
    },
  });
  stubs.session = session;

  const pinia = createPinia();
  setActivePinia(pinia);
  const coreRoutes = [
    { name: 'Profile', path: '/profile', component: { render: () => null } },
    { name: 'Login', path: '/auth/login', component: { render: () => null } },
  ];
  const router = createRouter({
    history: createMemoryHistory(),
    routes: coreRoutes,
  });
  await router.push('/profile');
  await router.isReady();

  const app = createApp(ResetPassword);
  app.use(pinia);
  app.use(router);

  const authStore = useAuthStore(pinia);
  const userStore = useUserStore(pinia);
  const accessStore = useAccessStore(pinia);
  userStore.setUserInfo({
    avatar: '',
    desc: '',
    homePath: '/home',
    realName: '测试用户',
    roles: ['admin'],
    token: 'old-access-token',
    userId: '1',
    username: 'tester',
  });
  accessStore.setAccessCodes(['system:user:query']);

  const releaseAccess = installSessionAccess({
    clear: () => authStore.clearSessionAccess(),
    onExternalChange: () => {},
    router,
    routes: coreRoutes,
    session,
  });

  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);

  cleanups.push(() => {
    app.unmount();
    host.remove();
    releaseAccess();
    session.dispose();
  });

  return { accessStore, router, session, userStore };
}

describe('个人中心修改密码后登出并跳转登录页', () => {
  it('表单重置期间同人重登，旧的改密回调不能注销新会话', async () => {
    const { session } = await mountResetPassword();
    const { requestClient, authenticationClient } =
      await import('#/api/request');
    const { updateUserProfilePassword } =
      await vi.importActual<typeof import('#/api/core/profile')>(
        '#/api/core/profile',
      );
    const { logoutApi } = await import('#/api/core/auth');
    stubs.updatePassword.mockImplementation(updateUserProfilePassword);
    stubs.logoutApi.mockImplementation(logoutApi);
    const sent: string[] = [];
    const original = requestClient.instance.defaults.adapter;
    const originalAuth = authenticationClient.instance.defaults.adapter;
    cleanups.push(() => {
      requestClient.instance.defaults.adapter = original;
      authenticationClient.instance.defaults.adapter = originalAuth;
    });
    requestClient.instance.defaults.adapter = async (config) => {
      sent.push(`${config.method} ${config.url}`);
      return {
        config,
        data: { code: 0, data: true, error: null, message: '' },
        headers: { 'content-type': 'application/json' },
        status: 200,
        statusText: 'OK',
      };
    };
    authenticationClient.instance.defaults.adapter =
      requestClient.instance.defaults.adapter;
    const reset = Promise.withResolvers<void>();
    stubs.resetForm.mockReturnValueOnce(reset.promise);
    const pending = stubs.handleSubmit!({
      newPassword: 'new',
      oldPassword: 'old',
    });
    await vi.waitFor(() => expect(stubs.resetForm).toHaveBeenCalledOnce());
    const next = await session.replace({
      accessToken: 'old-access-token',
      userId: '1',
    });
    reset.resolve();
    await pending;
    expect(stubs.logoutApi).not.toHaveBeenCalled();
    expect(sent).toEqual(['put /system/user/profile/update-password']);
    expect(session.capture()).toEqual(next);
  }, 5000);

  it('改密成功后提示重新登录、重置表单、清理本地会话并跳到登录页', async () => {
    const { accessStore, router, session, userStore } =
      await mountResetPassword();

    await stubs.handleSubmit!({
      confirmPassword: 'NewPassword@123',
      newPassword: 'NewPassword@123',
      oldPassword: 'OldPassword@123',
    });

    expect(stubs.updatePassword).toHaveBeenCalledExactlyOnceWith(
      {
        newPassword: 'NewPassword@123',
        oldPassword: 'OldPassword@123',
      },
      {
        __session: {
          generation: 'active-gen',
          userId: '1',
          token: 'old-access-token',
        },
      },
    );
    expect(stubs.messageSuccess).toHaveBeenCalledExactlyOnceWith(
      'authentication.changePassword.successRelogin',
    );
    expect(stubs.resetForm).toHaveBeenCalledOnce();
    expect(stubs.logoutApi).toHaveBeenCalledExactlyOnceWith(
      'old-access-token',
      {
        signal: expect.any(AbortSignal),
      },
    );
    expect(session.capture().token).toBeNull();
    expect(userStore.userInfo).toBeNull();
    expect(accessStore.accessCodes).toEqual([]);
    expect(router.currentRoute.value.path).toBe('/auth/login');
    expect(router.currentRoute.value.query).toEqual({});

    for (const locale of ['zh-CN', 'en-US'] as const) {
      const localeFile = resolve(
        import.meta.dirname,
        `../../dushan-frontend/apps/web-ele/src/locales/langs/${locale}/authentication.json`,
      );
      expect(existsSync(localeFile), localeFile).toBe(true);
      const parsed = JSON.parse(readFileSync(localeFile, 'utf8'));
      expect(parsed.changePassword?.successRelogin).toBeTruthy();
    }
  });

  it('改密请求失败时不清理会话也不跳转登录页', async () => {
    const { router, session, userStore } = await mountResetPassword();
    stubs.updatePassword.mockRejectedValueOnce(new Error('旧密码不正确'));

    await expect(
      stubs.handleSubmit!({
        confirmPassword: 'NewPassword@123',
        newPassword: 'NewPassword@123',
        oldPassword: 'WrongPassword',
      }),
    ).rejects.toThrow('旧密码不正确');

    expect(stubs.messageSuccess).not.toHaveBeenCalled();
    expect(stubs.logoutApi).not.toHaveBeenCalled();
    expect(session.capture().token).toBe('old-access-token');
    expect(userStore.userInfo?.username).toBe('tester');
    expect(router.currentRoute.value.path).toBe('/profile');
  });
});
