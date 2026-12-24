import { createApp, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { setupI18n } from '#/locales';
import InfraDocsPage from '#/views/infra/docs/index.vue';

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountDocsPage(fetchResponse: () => Promise<Response>) {
  const iframeSrc = vi
    .spyOn(HTMLIFrameElement.prototype, 'src', 'set')
    .mockImplementation(() => undefined);
  onTestFinished(() => iframeSrc.mockRestore());

  const fetchSpy = vi
    .spyOn(globalThis, 'fetch')
    .mockImplementation(() => fetchResponse());
  onTestFinished(() => fetchSpy.mockRestore());

  await initComponentAdapter();
  const app = createApp(InfraDocsPage);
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
  await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
  await nextTick();

  return { errors, fetchSpy, host, iframeSrc };
}

it('上线配置回退 SPA 首页 HTML 时，显示未开放提示且不渲染 iframe', async () => {
  const { errors, fetchSpy, host, iframeSrc } = await mountDocsPage(async () =>
    new Response(
      '<!doctype html><html><body><div id="app"></div></body></html>',
      {
        headers: { 'content-type': 'text/html; charset=utf-8' },
        status: 200,
      },
    ),
  );

  expect(errors).toEqual([]);
  expect(fetchSpy).toHaveBeenCalledWith(
    '/openapi.json',
    expect.objectContaining({ cache: 'no-store' }),
  );
  expect(host.textContent).toContain('当前环境未开放接口文档');
  expect(host.querySelector('iframe')).toBeNull();
  expect(iframeSrc).not.toHaveBeenCalled();

  const link = host.querySelector<HTMLAnchorElement>('a[target="_blank"]');
  expect(link).toBeTruthy();
  expect(link?.classList.contains('is-disabled')).toBe(true);
  expect(link?.hasAttribute('href')).toBe(false);
});

it('后端关闭接口文档返回 404 时，显示未开放提示且不渲染 iframe', async () => {
  const { errors, host, iframeSrc } = await mountDocsPage(async () =>
    new Response(JSON.stringify({ code: 404, message: 'Not Found' }), {
      headers: { 'content-type': 'application/json; charset=utf-8' },
      status: 404,
    }),
  );

  expect(errors).toEqual([]);
  expect(host.textContent).toContain('当前环境未开放接口文档');
  expect(host.querySelector('iframe')).toBeNull();
  expect(iframeSrc).not.toHaveBeenCalled();
});

it('返回无 openapi 字段的 HTTP 200 业务异常 JSON 时，判定不可用且不渲染 iframe', async () => {
  const { errors, host, iframeSrc } = await mountDocsPage(async () =>
    new Response(
      JSON.stringify({ code: 404, data: null, message: 'Not Found' }),
      {
        headers: { 'content-type': 'application/json' },
        status: 200,
      },
    ),
  );

  expect(errors).toEqual([]);
  expect(host.textContent).toContain('当前环境未开放接口文档');
  expect(host.querySelector('iframe')).toBeNull();
  expect(iframeSrc).not.toHaveBeenCalled();
});

it('OpenAPI 文档可用时，正常渲染 iframe 并支持切换 ReDoc 与新窗口打开', async () => {
  const { errors, fetchSpy, host, iframeSrc } = await mountDocsPage(async () =>
    new Response(
      JSON.stringify({
        info: { title: 'Dushan API', version: '1.0.0' },
        openapi: '3.1.0',
        paths: {},
      }),
      {
        headers: { 'content-type': 'application/json; charset=utf-8' },
        status: 200,
      },
    ),
  );

  expect(errors).toEqual([]);
  expect(fetchSpy).toHaveBeenCalledWith(
    '/openapi.json',
    expect.objectContaining({ cache: 'no-store' }),
  );
  expect(host.textContent).not.toContain('当前环境未开放接口文档');

  const iframe = host.querySelector('iframe');
  expect(iframe).not.toBeNull();
  expect(iframeSrc).toHaveBeenLastCalledWith(`${window.location.origin}/docs`);

  const link = host.querySelector<HTMLAnchorElement>('a[target="_blank"]');
  expect(link?.classList.contains('is-disabled')).toBe(false);
  expect(link?.getAttribute('href')).toBe('/docs');

  const redocRadio = Array.from(
    host.querySelectorAll<HTMLInputElement>('input[type="radio"]'),
  ).find((input) => input.value === 'redoc');
  expect(redocRadio).toBeTruthy();
  redocRadio!.click();
  await nextTick();
  await nextTick();

  expect(iframeSrc).toHaveBeenLastCalledWith(`${window.location.origin}/redoc`);
  expect(link?.getAttribute('href')).toBe('/redoc');
});
