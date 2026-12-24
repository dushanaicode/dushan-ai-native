import { createApp, defineComponent, h, nextTick, ref } from 'vue';

import { afterEach, describe, expect, it, vi } from 'vitest';

import { useVbenDrawer } from '../../dushan-frontend/packages/@core/ui-kit/popup-ui/src/index.ts';
import PreferencesButton from '../../dushan-frontend/packages/effects/layouts/src/widgets/preferences/preferences-button.vue';

vi.mock('@vben/locales', () => ({
  $t: (key: string) => key,
  loadLocaleMessages: vi.fn(),
}));

vi.mock(
  '../../dushan-frontend/packages/effects/layouts/src/widgets/preferences/preferences-drawer.vue',
  () => ({
    default: defineComponent({
      name: 'PreferencesDrawerStub',
      setup() {
        const isOpen = ref(false);
        const [Drawer] = useVbenDrawer({
          onOpenChange(open) {
            isOpen.value = open;
          },
        });
        return () =>
          h(Drawer, null, {
            default: () =>
              h('div', {
                'data-open': String(isOpen.value),
                'data-testid': 'preferences-drawer-state',
              }),
          });
      },
    }),
  }),
);

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

describe('顶栏偏好设置按钮', () => {
  it('点击齿轮按钮能打开偏好设置抽屉', async () => {
    const app = createApp(PreferencesButton);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    cleanups.push(() => {
      app.unmount();
      host.remove();
    });

    await nextTick();

    const button = host.querySelector('button');
    expect(button).not.toBeNull();
    expect(
      document.querySelector('[data-testid="preferences-drawer-state"]'),
    ).toBeNull();

    button!.click();
    await nextTick();

    await vi.waitFor(() => {
      const marker = document.querySelector<HTMLElement>(
        '[data-testid="preferences-drawer-state"]',
      );
      expect(marker?.dataset.open).toBe('true');
    });
  });
});
