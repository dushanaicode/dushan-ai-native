import { createApp, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import MailLogPage from '#/views/system/mail/log/index.vue';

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
vi.mock('#/api/system/mail/account', () => ({
  getSimpleMailAccountList: async () => [],
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({ getDictOptions: () => [] }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountSearch(placeholder: string) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const app = createApp(MailLogPage);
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
      `input[placeholder="${placeholder}"]`,
    );
    expect(field).toBeTruthy();
    return field!;
  });
  const search = [...host.querySelectorAll('button')].find((button) =>
    /^(搜索|查询|Search)$/i.test(button.textContent?.trim() ?? ''),
  )!;
  return async (value: string) => {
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
    expect(url.pathname).toBe('/system/mail/log/page');
    return { params, query: url.searchParams };
  };
}

it('邮件日志分页请求保留长用户编号的原始字符串', async () => {
  const search = await mountSearch('请输入用户编号');
  const id = '9007199254740993';
  const { params, query } = await search(id);
  expect(params.userId).toBe(id);
  expect(query.get('userId')).toBe(id);
});

it('清空收件邮箱后分页请求省略 toMail', async () => {
  const search = await mountSearch('请输入收件邮箱');
  const email = 'reader@example.com';
  expect((await search(email)).query.get('toMail')).toBe(email);
  expect((await search('')).query.has('toMail')).toBe(false);
});
