import { createApp, nextTick, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import LockScreen from '../../dushan-frontend/packages/effects/layouts/src/widgets/lock-screen/lock-screen.vue';

vi.mock('@vben/locales', () => ({
  $t: (key: string) => key,
  useI18n: () => ({ locale: ref('zh-CN') }),
}));

const cleanups: Array<() => void> = [];

function mountLockScreen(password: string) {
  const pinia = createPinia();
  setActivePinia(pinia);
  const accessStore = useAccessStore(pinia);
  accessStore.lockScreen(password);

  const errors: unknown[] = [];
  const onError = (event: ErrorEvent) => {
    errors.push(event.error ?? event.message);
  };
  const onRejection = (event: PromiseRejectionEvent) => {
    event.preventDefault();
    errors.push(event.reason);
  };
  window.addEventListener('error', onError);
  window.addEventListener('unhandledrejection', onRejection);

  const app = createApp(LockScreen, { avatar: '' });
  app.config.errorHandler = (err) => {
    errors.push(err);
  };
  app.use(pinia);

  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);

  cleanups.push(() => {
    window.removeEventListener('error', onError);
    window.removeEventListener('unhandledrejection', onRejection);
    app.unmount();
    host.remove();
  });

  return { accessStore, errors, host };
}

async function openUnlockForm(host: HTMLElement) {
  const unlockTrigger = [...host.querySelectorAll('span')].find(
    (node) => node.textContent?.trim() === 'ui.widgets.lockScreen.unlock',
  )?.parentElement;
  expect(unlockTrigger).toBeTruthy();
  unlockTrigger!.click();
  await nextTick();
  await vi.waitFor(() => {
    expect(host.querySelector('input[name="password"]')).not.toBeNull();
  });
}

async function fillAndSubmitPassword(host: HTMLElement, value: string) {
  const input = host.querySelector<HTMLInputElement>('input[name="password"]');
  expect(input).not.toBeNull();
  input!.value = value;
  input!.dispatchEvent(new Event('input', { bubbles: true }));
  input!.dispatchEvent(new Event('change', { bubbles: true }));
  await nextTick();

  const submitButton = [...host.querySelectorAll('button')].find(
    (node) => node.textContent?.trim() === 'ui.widgets.lockScreen.entry',
  );
  expect(submitButton).toBeTruthy();
  submitButton!.click();
  await nextTick();
}

beforeEach(() => {
  localStorage.clear();
});

afterEach(() => {
  for (const cleanup of cleanups.splice(0)) cleanup();
});

describe('锁屏解锁表单', () => {
  it('输入错误密码时显示密码错误提示，保持锁屏且不抛出异常', async () => {
    const { accessStore, errors, host } = mountLockScreen('secret-123');
    await openUnlockForm(host);

    await fillAndSubmitPassword(host, 'wrong-pass');

    await vi.waitFor(() => {
      expect(host.textContent).toContain('authentication.passwordErrorTip');
    });
    expect(errors).toEqual([]);
    expect(accessStore.isLockScreen).toBe(true);
  });

  it('输入正确密码时能成功解锁且不抛出异常', async () => {
    const { accessStore, errors, host } = mountLockScreen('secret-123');
    await openUnlockForm(host);

    await fillAndSubmitPassword(host, 'secret-123');

    await vi.waitFor(() => {
      expect(accessStore.isLockScreen).toBe(false);
    });
    expect(errors).toEqual([]);
  });
});
