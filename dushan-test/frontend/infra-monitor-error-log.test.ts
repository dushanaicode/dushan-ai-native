import { createApp, nextTick } from 'vue';

import { setupI18n } from '@vben/locales';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { BusinessError } from '#/api/business-error';
import InfraMonitorPage from '#/views/infra/monitor/index.vue';

const getConfigValueByKey = vi.hoisted(() => vi.fn());
vi.mock('#/api/infra/config/data', () => ({
  getConfigValueByKey,
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

function containsSecret(
  value: unknown,
  secret: string,
  seen = new WeakSet<object>(),
): boolean {
  if (typeof value === 'string') return value.includes(secret);
  if (typeof value !== 'object' || value === null) return false;
  if (seen.has(value)) return false;
  seen.add(value);
  if (
    typeof (value as { message?: unknown }).message === 'string' &&
    (value as { message: string }).message.includes(secret)
  ) {
    return true;
  }
  if (
    typeof (value as { stack?: unknown }).stack === 'string' &&
    (value as { stack: string }).stack.includes(secret)
  ) {
    return true;
  }
  if (
    'cause' in value &&
    containsSecret((value as { cause?: unknown }).cause, secret, seen)
  ) {
    return true;
  }
  if (
    'errors' in value &&
    containsSecret((value as { errors?: unknown }).errors, secret, seen)
  ) {
    return true;
  }
  for (const key of Reflect.ownKeys(value)) {
    if (typeof key === 'string' && key.includes(secret)) return true;
    try {
      if (containsSecret(Reflect.get(value, key), secret, seen)) return true;
    } catch {
      // 跳过只读或抛错的访问器属性
    }
  }
  return false;
}

async function mountWithFailure(error: unknown) {
  const iframeSrc = vi
    .spyOn(HTMLIFrameElement.prototype, 'src', 'set')
    .mockImplementation(() => undefined);
  onTestFinished(() => iframeSrc.mockRestore());

  getConfigValueByKey.mockReset();
  getConfigValueByKey.mockRejectedValue(error);

  const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  onTestFinished(() => warn.mockRestore());

  await initComponentAdapter();
  const app = createApp(InfraMonitorPage);
  app.use(createPinia());
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  await vi.dynamicImportSettled();
  await vi.waitFor(() => {
    expect(warn).toHaveBeenCalled();
  });
  await nextTick();
  return { host, warn };
}

it('读取配置失败时 console.warn 所有参数都不含请求凭据', async () => {
  const token = 'synth-monitor-bearer-token-4f91c2a7';
  const error = Object.assign(new Error('Request failed'), {
    config: {
      headers: {
        Authorization: `Bearer ${token}`,
      },
    },
  });
  const { warn } = await mountWithFailure(error);

  for (const call of warn.mock.calls) {
    for (const arg of call) {
      expect(containsSecret(arg, token)).toBe(false);
    }
  }
});

it('读取配置失败后页面告警仍显示后端业务错误消息', async () => {
  const token = 'synth-monitor-biz-token-9b31e8c4';
  const message = '监控地址配置不存在';
  const error = new BusinessError(
    {
      code: 1_001_010_003,
      message,
      data: null,
      error: null,
    },
    {
      headers: {
        Authorization: `Bearer ${token}`,
      },
    },
  );
  const { host, warn } = await mountWithFailure(error);

  for (const call of warn.mock.calls) {
    for (const arg of call) {
      expect(containsSecret(arg, token)).toBe(false);
    }
  }

  const alert = host.querySelector('.el-alert');
  expect(alert).not.toBeNull();
  expect(alert?.textContent).toContain(message);
});
