import { createApp, defineComponent, h, nextTick } from 'vue';

import { updatePreferences } from '@vben/preferences';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useVbenModal } from '../../dushan-frontend/packages/@core/ui-kit/popup-ui/src/index.ts';
import LayoutHeader from '../../dushan-frontend/packages/effects/layouts/src/basic/header/header.vue';

const trace = vi.hoisted(() => ({
  activeElementAtOpen: null as Element | null,
  events: [] as string[],
}));

vi.mock('../../dushan-frontend/packages/effects/hooks/src/index.ts', () => ({
  useRefresh: () => ({ refresh: vi.fn() }),
}));

vi.mock('@vben/locales', () => ({
  $t: (key: string) => key,
}));

vi.mock(
  '../../dushan-frontend/packages/effects/layouts/src/widgets/index.ts',
  () => {
    const EmptyStub = defineComponent({
      name: 'HeaderWidgetStub',
      setup: () => () => null,
    });
    const LockScreenModal = defineComponent({
      name: 'LockScreenModalStub',
      setup() {
        const [Modal] = useVbenModal({
          onOpenChange(isOpen) {
            if (isOpen) {
              trace.events.push('open');
              trace.activeElementAtOpen = document.activeElement;
            }
          },
        });
        return () => h(Modal);
      },
    });
    return {
      GlobalSearch: EmptyStub,
      LanguageToggle: EmptyStub,
      LockScreenModal,
      PreferencesButton: EmptyStub,
      ThemeToggle: EmptyStub,
      TimezoneButton: EmptyStub,
    };
  },
);

const cleanups: Array<() => void> = [];

beforeEach(() => {
  trace.events = [];
  trace.activeElementAtOpen = null;
  updatePreferences({
    widget: {
      fullscreen: false,
      globalSearch: false,
      languageToggle: false,
      lockScreen: true,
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

describe('顶栏锁屏按钮失焦', () => {
  it('点击锁屏按钮时先让按钮失焦，再打开锁屏弹窗', async () => {
    const pinia = createPinia();
    setActivePinia(pinia);

    const app = createApp(LayoutHeader, {
      text: '管理员',
    });
    app.use(pinia);

    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
    });

    await nextTick();

    const buttons = [...host.querySelectorAll('button')];
    expect(buttons).toHaveLength(1);
    const lockButton = buttons[0]!;

    lockButton.focus();
    expect(document.activeElement).toBe(lockButton);

    const nativeBlur = lockButton.blur.bind(lockButton);
    vi.spyOn(lockButton, 'blur').mockImplementation(() => {
      trace.events.push('blur');
      nativeBlur();
    });

    lockButton.click();
    await nextTick();

    expect(trace.events).toEqual(['blur', 'open']);
    expect(trace.activeElementAtOpen).not.toBe(lockButton);
    expect(document.activeElement).not.toBe(lockButton);
  });
});
