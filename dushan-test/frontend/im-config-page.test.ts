import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElLoading } from 'element-plus';
import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import ImConfigPage from '../../dushan-frontend/apps/web-ele/src/views/im/config/index.vue';
import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: { get, put } }));

const query = 'im:config:query';
const save = 'im:config:save';
const initial = {
  assignmentMode: 'claim',
  maxConcurrentPerAgent: 3,
  version: 1,
};
const latest = { assignmentMode: 'auto', maxConcurrentPerAgent: 7, version: 2 };

beforeEach(() => {
  vi.stubEnv('VITE_DOC_ALERT_ENABLED', 'true');
  vi.stubEnv('VITE_DEEP_DIVE_SITE_URL', '');
  vi.stubEnv('VITE_DOC_SITE_URL', '');
  onTestFinished(() => vi.unstubAllEnvs());
  get.mockReset().mockResolvedValue(initial);
  put.mockReset().mockResolvedValue(true);
});

async function mount(
  codes = [query, save],
  defaultLocale: 'en-US' | 'zh-CN' = 'zh-CN',
) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const pinia = createPinia();
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes(codes);
  const app = createApp({ render: () => h(ImConfigPage) });
  app.use(pinia);
  app.use(ElLoading);
  await setupI18n(app, { defaultLocale });
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();
  await nextTick();
  const find = (label: string) =>
    [...host.querySelectorAll('button')].find((b) =>
      b.textContent?.includes(label),
    );
  return {
    host,
    find,
    capacity: () =>
      host.querySelector<HTMLInputElement>('.el-input-number input')!,
    submit: () => find('保存配置')!,
  };
}

it('仅有保存权限时不读取配置，也不提供操作入口', async () => {
  const page = await mount([save]);
  expect(page.host.textContent).toContain('没有查看 IM 配置的权限');
  expect(get).not.toHaveBeenCalled();
  expect(page.submit()).toBeUndefined();
});

it('仅有查询权限时两项均只读，空文档站不显示链接', async () => {
  const page = await mount([query]);
  await vi.waitFor(() => expect(page.capacity().value).toBe('3'));
  expect(page.host.textContent).toContain('仅有查看权限');
  expect(page.host.querySelector('a')).toBeNull();
  expect(page.host.textContent).toContain('切换方式不影响在手会话');
  expect(page.host.textContent).toContain('调低上限不会结束已有会话');
  expect(page.capacity().disabled).toBe(true);
  expect(
    page.host.querySelector<HTMLInputElement>('input[type=radio]')!.disabled,
  ).toBe(true);
  expect(page.submit()).toBeUndefined();
  expect(page.find('重置')).toBeUndefined();
});

it.each([
  ['zh-CN', 'zh-hans', '查看说明'],
  ['en-US', 'en', 'View guide'],
] as const)(
  'IM 配置按 %s 显示两项说明，保留子路径且只传文档 UTM',
  async (locale, lang, label) => {
    vi.stubEnv('VITE_DOC_SITE_URL', 'https://docs.example.org/manual');
    const page = await mount([query, save], locale);
    await vi.waitFor(() => expect(page.capacity().value).toBe('3'));
    const links = page.host.querySelectorAll('a');
    expect(links).toHaveLength(2);
    for (const [index, topic] of ['assignment', 'capacity'].entries()) {
      const link = links[index]!;
      const path = `${lang}/dushan-ai-native/modules/im/${topic}`;
      const url = new URL(link.href);
      expect(link.textContent).toBe(label);
      expect(link.target).toBe('_blank');
      expect(link.rel).toBe('noopener noreferrer');
      expect(url.origin + url.pathname).toBe(
        `https://docs.example.org/manual/${path}`,
      );
      expect([...url.searchParams]).toEqual([
        ['utm_source', 'dushan-ai-native'],
        ['utm_medium', 'admin'],
        ['utm_campaign', 'doc_alert'],
        ['utm_content', path],
      ]);
      expect(url.hash).toBe('');
    }
  },
);

it('读取失败或返回值缺版本时禁保存，重试成功后才能提交', async () => {
  get.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({
    assignmentMode: 'claim',
    maxConcurrentPerAgent: 3,
  });
  const page = await mount();
  for (const count of [1, 2]) {
    await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(count));
    await vi.waitFor(() =>
      expect(page.host.textContent).toContain('读取 IM 配置失败'),
    );
    expect(page.submit().disabled).toBe(true);
    page.submit().click();
    expect(put).not.toHaveBeenCalled();
    page.find('重试')!.click();
  }
  await vi.waitFor(() => expect(page.submit().disabled).toBe(false));
});

it('提交时防重，只传两项及已读版本，重读成功才解锁', async () => {
  let resolveReload!: (value: typeof latest) => void;
  const reload = new Promise<typeof latest>((resolve) => {
    resolveReload = resolve;
  });
  get.mockResolvedValueOnce(initial).mockReturnValueOnce(reload);
  const page = await mount();
  await vi.waitFor(() => expect(page.submit().disabled).toBe(false));
  const input = page.capacity();
  expect(input.getAttribute('aria-disabled')).not.toBe('true');
  input.value = '7';
  input.dispatchEvent(new Event('input'));
  input.dispatchEvent(new Event('change'));
  await nextTick();
  page.submit().click();
  page.submit().click();
  await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(put).toHaveBeenCalledExactlyOnceWith(
    '/im/config/save',
    { ...initial, maxConcurrentPerAgent: 7 },
    expect.objectContaining({
      __session: signedInSession,
      allowAuthReplay: false,
    }),
  );
  expect(page.submit().disabled).toBe(true);
  resolveReload(latest);
  await vi.waitFor(() => expect(page.submit().disabled).toBe(false));
  page.submit().click();
  await vi.waitFor(() => expect(put.mock.calls[1]?.[1]).toEqual(latest));
});

it.each([
  [
    '其他运营人员已更新配置',
    new BusinessError(
      { code: 1_005_004_000, message: 'conflict', data: null, error: null },
      {},
    ),
  ],
  [
    '保存 IM 配置失败',
    new BusinessError(
      { code: 1_004_007, message: 'denied', data: null, error: null },
      {},
    ),
  ],
  ['无法确认保存结果', new Error('connection lost')],
] as const)('出现“%s”时刷新最新值并等待人工确认', async (message, error) => {
  get.mockResolvedValueOnce(initial).mockResolvedValue(latest);
  put.mockRejectedValueOnce(error);
  const page = await mount();
  await vi.waitFor(() => expect(page.submit().disabled).toBe(false));
  page.submit().click();
  await vi.waitFor(() => expect(page.host.textContent).toContain(message));
  expect(page.capacity().value).toBe('7');
  expect(put).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledTimes(2);
  page.submit().click();
  await vi.waitFor(() => expect(put.mock.calls[1]?.[1]).toEqual(latest));
});
