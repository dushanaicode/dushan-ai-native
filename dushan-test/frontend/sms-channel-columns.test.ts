import { createApp, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useGridColumns } from '../../dushan-frontend/apps/web-ele/src/views/system/sms/channel/data';
import SmsChannelForm from '../../dushan-frontend/apps/web-ele/src/views/system/sms/channel/modules/form.vue';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '阿里云', value: 'ALIYUN' },
      { label: '开启', value: 1 },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('100');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

it('短信渠道列表不渲染后端已脱敏移除的 apiKey 和 apiSecret 列', () => {
  const columns = useGridColumns() ?? [];
  const fields = columns
    .map((column) => ('field' in column ? column.field : undefined))
    .filter(Boolean);

  expect(fields).not.toContain('apiKey');
  expect(fields).not.toContain('apiSecret');
  expect(fields).toContain('signature');
  expect(fields).toContain('code');
});

it('编辑短信渠道时 apiKey 与 apiSecret 展示留空保持原值提示，留空保存不覆盖原凭据', async () => {
  const detail = {
    callbackUrl: 'https://example.com/cb',
    code: 'ALIYUN',
    createTime: '2026-01-01T00:00:00',
    id: '42',
    remark: '测试通道',
    signature: '渡山科技',
    status: 1,
  };
  get.mockResolvedValue(detail);

  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: SmsChannelForm });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  modal.setData({ id: detail.id }).open();
  await vi.dynamicImportSettled();

  await vi.waitFor(() => {
    const placeholders = [...document.querySelectorAll('input')].map(
      (input) => input.placeholder,
    );
    expect(
      placeholders.filter((text) => text.includes('留空保持原值')),
    ).toHaveLength(2);
  });

  await nextTick();
  modal.onConfirm();

  await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  const payload = put.mock.calls[0]![1] as Record<string, unknown>;
  expect(payload.id).toBe('42');
  expect(payload.apiKey).toBeUndefined();
  expect(payload.apiSecret).toBeUndefined();
});
