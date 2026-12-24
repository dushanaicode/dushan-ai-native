import { createApp, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import SmsLogPage from '#/views/system/sms/log/index.vue';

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
vi.mock('#/api/system/sms/channel', () => ({
  getSimpleSmsChannelList: async () => [],
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountSearch() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const app = createApp(SmsLogPage);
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
  const input = await vi.waitFor(() => {
    const field = host.querySelector<HTMLInputElement>(
      'input[placeholder="请输入模板编号"]',
    );
    expect(field).toBeTruthy();
    return field!;
  });
  const search = [...host.querySelectorAll('button')].find((button) =>
    /^(搜索|查询|Search)$/i.test(button.textContent?.trim() ?? ''),
  )!;
  async function searchTemplateId(value: string) {
    input.focus();
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    input.blur();
    await nextTick();
    sent.mockClear();
    search.click();
    await vi.waitFor(() => expect(sent).toHaveBeenCalled());
    const [params, uri] = sent.mock.lastCall!;
    const url = new URL(uri, 'https://request.test');
    expect(url.pathname).toBe('/system/sms/log/page');
    return { params, query: url.searchParams };
  }
  return { input, search: searchTemplateId };
}

it('短信日志分页请求保留长模板编号的原始字符串', async () => {
  const { input, search } = await mountSearch();
  const id = '9007199254740993';
  const { params, query } = await search(id);
  expect(params.templateId).toBe(id);
  expect(query.get('templateId')).toBe(id);
  expect(input.type).toBe('text');
  expect(input.getAttribute('inputmode')).toBe('numeric');
  expect(input.closest('.el-input-number')).toBeNull();
});

it('清空模板编号后分页请求省略 templateId', async () => {
  const { search } = await mountSearch();
  const id = '33002';
  expect((await search(id)).query.get('templateId')).toBe(id);
  const cleared = await search('');
  expect(cleared.params.templateId).toBeUndefined();
  expect(cleared.query.has('templateId')).toBe(false);
});
