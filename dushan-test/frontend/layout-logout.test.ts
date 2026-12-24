import { createApp, defineComponent, h, nextTick, ref } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { updatePreferences } from '@vben/preferences';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import BasicLayout from '../../dushan-frontend/packages/effects/layouts/src/basic/layout.vue';

vi.mock('../../dushan-frontend/packages/effects/hooks/src/index.ts', () => ({
  useRefresh: () => ({ refresh: vi.fn() }),
}));

vi.mock('@vben/locales', () => ({
  $t: (key: string) => key,
  i18n: {
    global: {
      locale: ref('zh-CN'),
    },
  },
}));

vi.mock(
  '../../dushan-frontend/packages/@core/ui-kit/layout-ui/src/index.ts',
  () => ({
    VbenAdminLayout: defineComponent({
      name: 'VbenAdminLayoutStub',
      setup(_props, { slots }) {
        return () => h('div', { 'data-test': 'header-slot' }, slots.header?.());
      },
    }),
  }),
);

vi.mock(
  '../../dushan-frontend/packages/effects/layouts/src/basic/menu/index.ts',
  () => {
    const EmptyStub = defineComponent({
      name: 'MenuStub',
      setup: () => () => null,
    });
    return {
      LayoutExtraMenu: EmptyStub,
      LayoutMenu: EmptyStub,
      LayoutMixedMenu: EmptyStub,
      useExtraMenu: () => ({
        extraActiveMenu: ref(''),
        extraMenus: ref([]),
        handleDefaultSelect: vi.fn(),
        handleMenuMouseEnter: vi.fn(),
        handleMixedMenuSelect: vi.fn(),
        handleSideMouseLeave: vi.fn(),
        sidebarExtraVisible: ref(false),
      }),
      useMixedMenu: () => ({
        handleMenuOpen: vi.fn(),
        handleMenuSelect: vi.fn(),
        headerActive: ref(''),
        headerMenus: ref([]),
        mixHeaderMenus: ref([]),
        sidebarActive: ref(''),
        sidebarMenus: ref([]),
        sidebarVisible: ref(false),
      }),
    };
  },
);

vi.mock(
  '../../dushan-frontend/packages/effects/layouts/src/widgets/index.ts',
  () => {
    const EmptyStub = defineComponent({
      name: 'LayoutWidgetStub',
      setup: () => () => null,
    });
    return {
      Breadcrumb: EmptyStub,
      CheckUpdates: EmptyStub,
      GlobalSearch: EmptyStub,
      LanguageToggle: EmptyStub,
      LockScreenModal: EmptyStub,
      Preferences: EmptyStub,
      PreferencesButton: EmptyStub,
      ThemeToggle: EmptyStub,
      TimezoneButton: EmptyStub,
    };
  },
);

const cleanups: Array<() => void> = [];

async function mountBasicLayout(onLogout?: () => void) {
  const pinia = createPinia();
  setActivePinia(pinia);

  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      {
        component: defineComponent({ render: () => null }),
        path: '/',
      },
    ],
  });
  await router.push('/');
  await router.isReady();

  const props = onLogout ? { onLogout } : {};
  const app = createApp(BasicLayout, props);
  app.use(pinia);
  app.use(router);

  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });

  await nextTick();
  return { host };
}

beforeEach(() => {
  updatePreferences({
    app: {
      enableCheckUpdates: false,
      preferencesButtonPosition: 'fixed',
    },
    breadcrumb: {
      enable: false,
    },
    footer: {
      enable: false,
    },
    logo: {
      enable: false,
    },
    tabbar: {
      enable: false,
    },
    widget: {
      fullscreen: false,
      globalSearch: false,
      languageToggle: false,
      lockScreen: false,
      notification: false,
      refresh: false,
      themeToggle: false,
      timezone: false,
    },
  });
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

describe('基础布局页头退出确认', () => {
  it('传入退出监听时，点击页头退出按钮并确认后恰好触发一次退出回调', async () => {
    const onLogout = vi.fn();
    const { host } = await mountBasicLayout(onLogout);

    const headerButtons = [...host.querySelectorAll('button')];
    expect(headerButtons).toHaveLength(1);

    headerButtons[0]!.click();
    await nextTick();
    await nextTick();

    const confirmButton = [...document.body.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === 'common.confirm',
    );
    expect(confirmButton).toBeDefined();

    confirmButton!.click();
    await nextTick();

    expect(onLogout).toHaveBeenCalledTimes(1);
  });

  it('未传入退出监听时，页头不渲染退出按钮', async () => {
    const { host } = await mountBasicLayout();

    const headerButtons = [...host.querySelectorAll('button')];
    expect(headerButtons).toHaveLength(0);
  });
});
