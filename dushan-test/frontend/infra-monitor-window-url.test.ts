import { createApp, nextTick } from 'vue';

import { setupI18n } from '@vben/locales';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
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
    expect(host.textContent).toContain(urls.jaeger);
  });
  await nextTick();

  const link = host.querySelector<HTMLAnchorElement>('a[target="_blank"]');
  expect(link).toBeTruthy();
  return { errors, host, link: link! };
}

it('配置成 javascript: 地址时，新窗口按钮禁用且不带 href', async () => {
  const { link } = await mountMonitor({
    jaeger: 'javascript:alert(1)',
    tempo: 'https://tempo.example.com/explore',
  });
  expect(link.classList.contains('is-disabled')).toBe(true);
  expect(link.hasAttribute('href')).toBe(false);
});

it('配置成带用户名口令的地址时，新窗口按钮禁用且不带 href', async () => {
  const { link } = await mountMonitor({
    jaeger: 'https://user:pass@monitor.example.com/jaeger',
    tempo: 'https://tempo.example.com/explore',
  });
  expect(link.classList.contains('is-disabled')).toBe(true);
  expect(link.hasAttribute('href')).toBe(false);
});

it('配置成正常的 https:// 地址时，新窗口按钮可用且 href 为该地址', async () => {
  const url = 'https://monitor.example.com/jaeger';
  const { errors, link } = await mountMonitor({
    jaeger: url,
    tempo: 'https://tempo.example.com/explore',
  });
  expect(errors).toEqual([]);
  expect(link.classList.contains('is-disabled')).toBe(false);
  expect(link.getAttribute('href')).toBe(url);
});
