import { createApp, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { setupI18n } from '#/locales';
import InfraMonitorPage from '#/views/infra/monitor/index.vue';

const getConfigValueByKey = vi.hoisted(() => vi.fn());
vi.mock('#/api/infra/config/data', () => ({
  getConfigValueByKey,
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountMonitor(urls: { jaeger: string; tempo: string }) {
  const iframeSrc = vi
    .spyOn(HTMLIFrameElement.prototype, 'src', 'set')
    .mockImplementation(() => undefined);
  onTestFinished(() => iframeSrc.mockRestore());

  getConfigValueByKey.mockReset();
  getConfigValueByKey.mockImplementation(async (key: string) => {
    if (key === 'url.jaeger') return urls.jaeger;
    if (key === 'url.tempo') return urls.tempo;
    return null;
  });

  await initComponentAdapter();
  const app = createApp(InfraMonitorPage);
  const errors: unknown[] = [];
  app.config.errorHandler = (error) => {
    errors.push(error);
  };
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
    expect(getConfigValueByKey).toHaveBeenCalledTimes(2);
  });
  await nextTick();
  await nextTick();
  return { errors, host };
}

it.each([
  { label: '非法语法地址', url: 'http://[' },
  { label: '非 HTTP 协议地址', url: 'javascript:alert(1)' },
  { label: '带凭据地址', url: 'https://user:pass@monitor.example.com/jaeger' },
])('Jaeger 配置为$label时页面不崩溃且显示错误提示', async ({ url }) => {
  const { errors, host } = await mountMonitor({
    jaeger: url,
    tempo: 'https://tempo.example.com/explore',
  });

  expect(errors).toEqual([]);
  expect(host.querySelector('iframe')).toBeNull();
  const link = host.querySelector<HTMLAnchorElement>('a[target="_blank"]');
  expect(link?.classList.contains('is-disabled')).toBe(true);
  expect(link?.hasAttribute('href')).toBe(false);
  const alert = host.querySelector('.el-alert');
  expect(alert).not.toBeNull();
  expect(alert?.textContent).toContain('地址');
});

it('切换到非法配置的 Tempo 地址时页面不崩溃且显示错误提示', async () => {
  const { errors, host } = await mountMonitor({
    jaeger: 'https://jaeger.example.com',
    tempo: 'http://[',
  });

  const tempoRadio = Array.from(
    host.querySelectorAll<HTMLInputElement>('input[type="radio"]'),
  ).find((input) => input.value === 'tempo');
  expect(tempoRadio).toBeTruthy();
  tempoRadio!.click();
  await nextTick();
  await nextTick();

  expect(errors).toEqual([]);
  expect(host.querySelector('iframe')).toBeNull();
  const alert = host.querySelector('.el-alert');
  expect(alert).not.toBeNull();
  expect(alert?.textContent).toContain('地址');
});
