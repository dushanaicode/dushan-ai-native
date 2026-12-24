import type { Component } from 'vue';

import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { setupI18n } from '@vben/locales';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import MqPage from '#/views/infra/mq/index.vue';
import MqLogPage from '#/views/infra/mq/logger/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const sent = vi.hoisted(() => vi.fn());
vi.mock('#/api/request', async () => {
  const { RequestClient } = await import('@vben/request');
  const requestClient = new RequestClient({
    adapter: async (config) => {
      sent(config.params, requestClient.instance.getUri(config));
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

async function mountPage(page: Component, path: string, endpoint: string) {
  sent.mockClear();
  await initComponentAdapter();
  await initSetupVbenForm();
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path, component: { render: () => null } }],
  });
  await router.push(path);
  await router.isReady();
  const app = createApp(page);
  app.use(createPinia());
  app.use(router);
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

  async function selectShortcutRange() {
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
  }

  async function clearRange() {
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
  }

  async function queryOnce() {
    sent.mockClear();
    searchButton.click();
    await vi.waitFor(() => expect(sent).toHaveBeenCalled());
    const [params, uri] = sent.mock.lastCall!;
    const url = new URL(uri, 'https://request.test');
    expect(url.pathname).toBe(endpoint);
    return { params, query: url.searchParams };
  }

  return { clearRange, queryOnce, selectShortcutRange };
}

it('消息定义分页请求携带创建时间范围，清空后不带', async () => {
  const { clearRange, queryOnce, selectShortcutRange } = await mountPage(
    MqPage,
    '/infra/mq',
    '/infra/mq/page',
  );

  await selectShortcutRange();
  const filtered = await queryOnce();
  const createTime = filtered.query.getAll('createTime');
  expect(createTime).toHaveLength(2);
  expect(createTime.every((item) => !Number.isNaN(Date.parse(item)))).toBe(
    true,
  );

  await clearRange();
  const cleared = await queryOnce();
  expect(cleared.params.createTime).toBeUndefined();
  expect(cleared.query.has('createTime')).toBe(false);
});

it('消费日志分页请求携带消费时间范围，清空后不带', async () => {
  const { clearRange, queryOnce, selectShortcutRange } = await mountPage(
    MqLogPage,
    '/infra/mq/log',
    '/infra/mq/log/page',
  );

  await selectShortcutRange();
  const filtered = await queryOnce();
  const beginTime = filtered.query.get('beginTime');
  const endTime = filtered.query.get('endTime');
  expect(beginTime).toBeTruthy();
  expect(endTime).toBeTruthy();
  expect(Number.isNaN(Date.parse(beginTime!))).toBe(false);
  expect(Number.isNaN(Date.parse(endTime!))).toBe(false);

  await clearRange();
  const cleared = await queryOnce();
  expect(cleared.params.beginTime).toBeUndefined();
  expect(cleared.params.endTime).toBeUndefined();
  expect(cleared.query.has('beginTime')).toBe(false);
  expect(cleared.query.has('endTime')).toBe(false);
});
