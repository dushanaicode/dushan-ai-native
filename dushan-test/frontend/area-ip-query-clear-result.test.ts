import { createApp, h, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { setupI18n } from '#/locales';
import IpQueryForm from '#/views/system/area/modules/form.vue';

import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const areaApi = vi.hoisted(() => ({
  getAreaByIp: vi.fn(),
  getAreaTree: vi.fn(),
}));

vi.mock('#/api/system/area', () => areaApi);

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
});

async function openIpQueryModal() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: IpQueryForm });
  const app = createApp({ render: () => h(Modal) });
  app.use(createPinia());
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  modal.setData(null).open();
  await vi.dynamicImportSettled();

  const ipInput = await vi.waitFor(() => {
    const field = document.querySelector<HTMLInputElement>(
      'input[placeholder="请输入 IP 地址"]',
    );
    expect(field).not.toBeNull();
    return field!;
  });
  const resultInput = await vi.waitFor(() => {
    const field = document.querySelector<HTMLInputElement>(
      'input[placeholder="展示查询 IP 结果"]',
    );
    expect(field).not.toBeNull();
    return field!;
  });
  const confirm = () =>
    (modal as unknown as { api: { onConfirm?: () => Promise<void> } }).api
      .onConfirm!();
  return { confirm, ipInput, resultInput };
}

it('再次发起 IP 查询前先清空旧地址结果，非法 IP 报错后不残留上次地址', async () => {
  const invalidIpError = new BusinessError(
    {
      code: 400,
      data: null,
      error: null,
      message: '请求参数不正确（ip：IP地址无效）',
    },
    {},
  );
  const pending = Promise.withResolvers<string>();
  areaApi.getAreaByIp
    .mockResolvedValueOnce('江苏-南京')
    .mockReturnValueOnce(pending.promise);

  const { confirm, ipInput, resultInput } = await openIpQueryModal();

  ipInput.value = '114.114.114.114';
  ipInput.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();

  await confirm();
  await vi.waitFor(() => {
    expect(areaApi.getAreaByIp).toHaveBeenCalledWith('114.114.114.114');
    expect(resultInput.value).toBe('江苏-南京');
  });

  ipInput.value = '999.999.999.999';
  ipInput.dispatchEvent(new Event('input', { bubbles: true }));
  await nextTick();

  const secondConfirm = confirm();
  await vi.waitFor(() => {
    expect(areaApi.getAreaByIp).toHaveBeenLastCalledWith('999.999.999.999');
  });
  await nextTick();
  // 发起新查询前即已清空上次结果
  expect(resultInput.value).toBe('');

  pending.reject(invalidIpError);
  // 业务异常仍原样向上抛出，不私自吞掉
  await expect(secondConfirm).rejects.toBe(invalidIpError);
  await nextTick();
  expect(resultInput.value).toBe('');
});
