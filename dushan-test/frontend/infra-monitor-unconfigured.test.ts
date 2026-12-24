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

async function mountMonitor(
  resolver: (key: string) => Promise<null | string>,
) {
  const iframeSrc = vi
    .spyOn(HTMLIFrameElement.prototype, 'src', 'set')
    .mockImplementation(() => undefined);
  onTestFinished(() => iframeSrc.mockRestore());

  const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  onTestFinished(() => warn.mockRestore());

  getConfigValueByKey.mockReset();
  getConfigValueByKey.mockImplementation(resolver);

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

  return { errors, host, iframeSrc };
}

it('未配置监控地址时显示中文配置指引且不渲染 iframe 或回退 localhost', async () => {
  const { errors, host, iframeSrc } = await mountMonitor(async (key) => {
    if (key === 'url.jaeger') return null;
    if (key === 'url.tempo') return '   ';
    return null;
  });

  expect(errors).toEqual([]);
  expect(host.querySelector('iframe')).toBeNull();
  expect(iframeSrc).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain('localhost:16686');
  expect(host.textContent).not.toContain('localhost:3000');
  expect(host.textContent).toContain('配置管理');
  expect(host.textContent).toContain('url.jaeger');

  const link = host.querySelector<HTMLAnchorElement>('a[target="_blank"]');
  expect(link).toBeTruthy();
  expect(link?.classList.contains('is-disabled')).toBe(true);
  expect(link?.hasAttribute('href')).toBe(false);

  const tempoRadio = Array.from(
    host.querySelectorAll<HTMLInputElement>('input[type="radio"]'),
  ).find((input) => input.value === 'tempo');
  expect(tempoRadio).toBeTruthy();
  tempoRadio!.click();
  await nextTick();
  await nextTick();

  expect(host.querySelector('iframe')).toBeNull();
  expect(iframeSrc).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain('localhost:3000');
  expect(host.textContent).toContain('配置管理');
  expect(host.textContent).toContain('url.tempo');
  expect(link?.classList.contains('is-disabled')).toBe(true);
  expect(link?.hasAttribute('href')).toBe(false);
});

it('已配置 Jaeger 但未配置 Tempo 时，前者照旧加载 iframe，切换后者显示配置指引', async () => {
  const jaegerUrl = 'https://monitor.example.com/jaeger';
  const { errors, host, iframeSrc } = await mountMonitor(async (key) => {
    if (key === 'url.jaeger') return jaegerUrl;
    return null;
  });

  expect(errors).toEqual([]);
  const iframe = host.querySelector('iframe');
  expect(iframe).not.toBeNull();
  expect(iframeSrc).toHaveBeenCalled();
  expect(String(iframeSrc.mock.calls.at(-1)?.[0] ?? '')).toContain(jaegerUrl);

  const link = host.querySelector<HTMLAnchorElement>('a[target="_blank"]');
  expect(link?.classList.contains('is-disabled')).toBe(false);
  expect(link?.getAttribute('href')).toBe(jaegerUrl);

  const tempoRadio = Array.from(
    host.querySelectorAll<HTMLInputElement>('input[type="radio"]'),
  ).find((input) => input.value === 'tempo');
  expect(tempoRadio).toBeTruthy();
  tempoRadio!.click();
  await nextTick();
  await nextTick();

  expect(host.querySelector('iframe')).toBeNull();
  expect(host.textContent).toContain('配置管理');
  expect(host.textContent).toContain('url.tempo');
  expect(link?.classList.contains('is-disabled')).toBe(true);
  expect(link?.hasAttribute('href')).toBe(false);
});

it('读取配置失败时不回退 localhost 也不渲染 iframe', async () => {
  const { errors, host, iframeSrc } = await mountMonitor(async () => {
    throw new Error('网络异常');
  });

  expect(errors).toEqual([]);
  expect(host.querySelector('iframe')).toBeNull();
  expect(iframeSrc).not.toHaveBeenCalled();
  expect(host.textContent).not.toContain('localhost:16686');
  expect(host.querySelector('.el-alert')).not.toBeNull();
});
