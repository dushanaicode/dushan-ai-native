import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { setupI18n } from '@vben/locales';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import CodegenPage from '#/views/infra/codegen/index.vue';

import { registerLoadingDirective } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const sent = vi.hoisted(() => vi.fn());
vi.mock('#/api/request', async () => {
  const { RequestClient } = await import('@vben/request');
  const requestClient = new RequestClient({
    adapter: async (config) => {
      const uri = requestClient.instance.getUri(config);
      const pathname = new URL(uri, 'https://request.test').pathname;
      if (pathname === '/infra/data-source/list-by-status') {
        return {
          config,
          data: [],
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      }
      sent(config.params, uri);
      return {
        config,
        data: { items: [], total: 0 },
        headers: {},
        status: 200,
        statusText: 'OK',
      };
    },
  });
  requestClient.addResponseInterceptor({
    fulfilled: (response) => response.data,
  });
  return { requestClient };
});
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

it('代码生成分页请求携带创建时间范围，清空后不带', async () => {
  sent.mockClear();
  await initComponentAdapter();
  await initSetupVbenForm();
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/infra/codegen', component: { render: () => null } }],
  });
  await router.push('/infra/codegen');
  await router.isReady();
  const app = createApp(CodegenPage);
  app.use(createPinia());
  app.use(router);
  registerLoadingDirective(app);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();

  const editor = await vi.waitFor(() => {
    const el = host.querySelector<HTMLElement>('.el-date-editor');
    expect(el).toBeTruthy();
    return el!;
  });
  await vi.waitFor(() => expect(sent).toHaveBeenCalled());

  const searchButton = [...host.querySelectorAll('button')].find((button) =>
    /^(搜索|查询|Search)$/i.test(button.textContent?.trim() ?? ''),
  )!;

  async function queryOnce() {
    sent.mockClear();
    searchButton.click();
    await vi.waitFor(() => expect(sent).toHaveBeenCalled());
    const [params, uri] = sent.mock.lastCall!;
    const url = new URL(uri, 'https://request.test');
    expect(url.pathname).toBe('/infra/codegen/table/page');
    return { params, query: url.searchParams };
  }

  editor.click();
  await nextTick();
  const shortcut = await vi.waitFor(() => {
    const btn = document.querySelector<HTMLButtonElement>(
      '.el-picker-panel__shortcut',
    );
    expect(btn).toBeTruthy();
    return btn!;
  });
  shortcut.click();
  await nextTick();
  await vi.waitFor(() => {
    const inputs = [
      ...editor.querySelectorAll<HTMLInputElement>('input.el-range-input'),
    ];
    expect(inputs.length).toBe(2);
    expect(inputs.every((input) => input.value.length > 0)).toBe(true);
  });

  const filtered = await queryOnce();
  const createTime = filtered.query.getAll('createTime');
  expect(createTime).toHaveLength(2);
  expect(createTime.every((item) => !Number.isNaN(Date.parse(item)))).toBe(
    true,
  );

  editor.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true }));
  await nextTick();
  const clearIcon = await vi.waitFor(() => {
    const icon = editor.querySelector<HTMLElement>(
      '.el-range__close-icon, .clear-icon',
    );
    expect(icon).toBeTruthy();
    return icon!;
  });
  clearIcon.click();
  await nextTick();
  await vi.waitFor(() => {
    const inputs = [
      ...editor.querySelectorAll<HTMLInputElement>('input.el-range-input'),
    ];
    expect(inputs.every((input) => input.value === '')).toBe(true);
  });

  const cleared = await queryOnce();
  expect(cleared.params.createTime).toBeUndefined();
  expect(cleared.query.has('createTime')).toBe(false);
});
