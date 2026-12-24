import { createApp, defineComponent, h, nextTick } from 'vue';

import { preferences, updatePreferences } from '@vben/preferences';
import { useAccessStore, useUserStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import BasicLayoutPage from '../../dushan-frontend/apps/web-ele/src/layouts/basic.vue';
import { overridesPreferences } from '../../dushan-frontend/apps/web-ele/src/preferences';

const captured = vi.hoisted(() => ({
  info: vi.fn(),
  routes: vi.fn(),
  replace: vi.fn(),
  capture: vi.fn(),
  logout: vi.fn(),
  subscribe: vi.fn(() => vi.fn()),
  headerConfirm: vi.fn(),
  dropdownConfirm: vi.fn(),
  avatars: {} as Record<string, string | undefined>,
}));

vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({
    capture: captured.capture,
    subscribe: captured.subscribe,
  }),
}));
vi.mock('vue-router', () => ({
  useRouter: () => ({
    push: vi.fn(),
    getRoutes: captured.routes,
    currentRoute: {
      value: { name: 'menu-9', path: '/users', query: {}, hash: '' },
    },
    replace: captured.replace,
  }),
}));
vi.mock('../../dushan-frontend/packages/effects/hooks/src/index.ts', () => ({
  useWatermark: () => ({
    destroyWatermark: vi.fn(),
    updateWatermark: vi.fn(),
  }),
}));
vi.mock('../../dushan-frontend/packages/effects/layouts/src/index.ts', () => {
  const BasicLayout = defineComponent({
    name: 'BasicLayoutStub',
    props: {
      avatar: { default: undefined, type: String },
      text: { default: undefined, type: String },
    },
    setup(props, { attrs, slots }) {
      captured.headerConfirm = attrs.onLogout as typeof captured.headerConfirm;
      return () => {
        captured.avatars.basicLayout = props.avatar;
        return h('div', [
          slots['user-dropdown']?.(),
          slots.extra?.(),
          slots['lock-screen']?.(),
        ]);
      };
    },
  });
  const UserDropdown = defineComponent({
    name: 'UserDropdownStub',
    props: {
      avatar: { default: undefined, type: String },
    },
    setup(props, { attrs }) {
      captured.dropdownConfirm =
        attrs.onLogout as typeof captured.dropdownConfirm;
      return () => {
        captured.avatars.userDropdown = props.avatar;
        return null;
      };
    },
  });
  const LockScreen = defineComponent({
    name: 'LockScreenStub',
    props: {
      avatar: { default: undefined, type: String },
    },
    setup(props) {
      return () => {
        captured.avatars.lockScreen = props.avatar;
        return null;
      };
    },
  });
  return { BasicLayout, LockScreen, UserDropdown };
});
vi.mock('../../dushan-frontend/packages/effects/common-ui/src/index.ts', () => {
  const AuthenticationLoginExpiredModal = defineComponent({
    name: 'LoginExpiredModalStub',
    props: {
      avatar: { default: undefined, type: String },
      open: { default: false, type: Boolean },
    },
    setup(props) {
      return () => {
        captured.avatars.loginExpiredModal = props.avatar;
        return null;
      };
    },
  });
  return { AuthenticationLoginExpiredModal };
});
vi.mock('#/api/core/auth', () => ({
  getPermissionInfoApi: captured.info,
}));
vi.mock('#/api/core/qr-login', () => ({
  isQrLoginEnabled: vi.fn(async () => false),
}));
vi.mock('#/locales', () => ({
  $t: (key: string) => key,
}));
vi.mock('#/services/qr-login', () => ({
  isMobileWeb: () => false,
}));
vi.mock('#/store', () => ({
  useAuthStore: () => ({ logout: captured.logout }),
}));
vi.mock('#/views/_core/authentication/login.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/components/notification-center.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/components/readonly-demo-badge.vue', () => ({
  default: { render: () => null },
}));
vi.mock('#/services/realtime', () => ({
  useRealtime: () => null,
}));

const cleanups: Array<() => void> = [];

beforeEach(() => {
  captured.avatars = {};
  captured.logout.mockClear();
  captured.capture.mockReturnValue({
    generation: 'one',
    token: 'old',
    userId: '1',
  });
  vi.stubEnv('VITE_DOC_ALERT_ENABLED', 'false');
  vi.stubEnv('VITE_DOC_SITE_URL', '');
  vi.stubEnv('VITE_DEEP_DIVE_SITE_URL', '');
  updatePreferences({
    app: {
      defaultAvatar: overridesPreferences.app?.defaultAvatar,
      watermark: false,
    },
  });
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
  vi.unstubAllEnvs();
});

function mountBasicLayout() {
  const pinia = createPinia();
  setActivePinia(pinia);
  const userStore = useUserStore(pinia);
  const app = createApp(BasicLayoutPage);
  app.use(pinia);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return { userStore };
}

it.each(['headerConfirm', 'dropdownConfirm'] as const)(
  '旧页头确认回调 %s 不清除同人重登的新会话',
  async (entry) => {
    mountBasicLayout();
    const confirm = captured[entry];
    captured.capture.mockReturnValue({
      generation: 'two',
      token: 'new',
      userId: '1',
    });
    await confirm();
    expect(captured.logout).not.toHaveBeenCalled();
  },
);

it('当前页头确认把原代显式交给注销入口', async () => {
  mountBasicLayout();
  await captured.headerConfirm();
  expect(captured.logout).toHaveBeenCalledExactlyOnceWith(
    false,
    captured.capture(),
  );
});

it('切换语言时仅应用最后一次返回的当前会话菜单名', async () => {
  updatePreferences({ app: { locale: 'zh-CN' } });
  mountBasicLayout();
  const route = { name: 'menu-9', path: '/users', meta: { title: '用户' } };
  captured.routes.mockReturnValue([route]);
  const store = useAccessStore();
  store.setAccessMenus([{ name: '用户', path: '/users' }]);
  const pending = Promise.withResolvers<unknown>();
  const result = (title: string) => ({
    menus: [{ id: '9', title, children: [] }],
    user: { userId: '1' },
  });
  captured.info
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValueOnce(result('用户管理'));
  updatePreferences({ app: { locale: 'en-US' } });
  await nextTick();
  updatePreferences({ app: { locale: 'zh-CN' } });
  await nextTick();
  pending.resolve(result('Users'));
  await nextTick();
  expect(route.meta.title).toBe('用户管理');
  expect(store.getMenuByPath('/users')?.name).toBe('用户管理');
  expect(captured.replace).toHaveBeenCalledOnce();
});

describe('顶栏默认头像空字符串回退', () => {
  it('用户 avatar 为空字符串时回退到本地默认头像，非空时保留原头像', async () => {
    const { userStore } = mountBasicLayout();
    const expectedDefault = preferences.app.defaultAvatar;
    expect(expectedDefault).toMatch(/\/default-avatar\.svg$/);

    // 后端对未设头像用户返回 avatar: ""
    userStore.setUserInfo({
      avatar: '',
      desc: '',
      homePath: '/home',
      realName: '管理员',
      roles: ['admin'],
      token: 'token',
      userId: '1',
      username: 'admin',
    });
    await nextTick();

    expect(captured.avatars).toEqual({
      basicLayout: expectedDefault,
      lockScreen: expectedDefault,
      loginExpiredModal: expectedDefault,
      userDropdown: expectedDefault,
    });

    // 自定义非空头像保持原值
    userStore.setUserInfo({
      avatar: '/uploads/custom-avatar.png',
      desc: '',
      homePath: '/home',
      realName: '管理员',
      roles: ['admin'],
      token: 'token',
      userId: '1',
      username: 'admin',
    });
    await nextTick();

    expect(captured.avatars).toEqual({
      basicLayout: '/uploads/custom-avatar.png',
      lockScreen: '/uploads/custom-avatar.png',
      loginExpiredModal: '/uploads/custom-avatar.png',
      userDropdown: '/uploads/custom-avatar.png',
    });

    // userInfo 为空时同样回退到默认头像
    userStore.setUserInfo(null);
    await nextTick();

    expect(captured.avatars).toEqual({
      basicLayout: expectedDefault,
      lockScreen: expectedDefault,
      loginExpiredModal: expectedDefault,
      userDropdown: expectedDefault,
    });
  });
});
