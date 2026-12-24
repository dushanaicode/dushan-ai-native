import { createApp, h, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { setupI18n } from '#/locales';
import AreaPage from '#/views/system/area/index.vue';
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

function createNotInitializedError() {
  return new BusinessError(
    {
      code: 1_003_002,
      message: 'IP 资源尚未初始化或已经关闭',
      data: null,
      error: null,
    },
    {},
  );
}

async function mountAreaPage() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const app = createApp(AreaPage);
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
  return { host };
}

function isElementHidden(element: HTMLElement | null): boolean {
  let current = element;
  while (current) {
    if (getComputedStyle(current).display === 'none') {
      return true;
    }
    current = current.parentElement;
  }
  return false;
}

describe('地区管理页未启用提示', () => {
  it('收到 1003002 时显示地区与 IP 查询未启用提示且不展示空白表格，重试成功后恢复', async () => {
    areaApi.getAreaTree.mockRejectedValueOnce(createNotInitializedError());
    const { host } = await mountAreaPage();

    await vi.waitFor(() => {
      const alert = host.querySelector('.el-alert');
      expect(alert).not.toBeNull();
      expect(alert?.textContent).toContain('地区与 IP 查询未启用');
    });

    const grid = host.querySelector<HTMLElement>('.vxe-grid');
    expect(isElementHidden(grid)).toBe(true);

    areaApi.getAreaTree.mockResolvedValueOnce([
      { id: '110000', name: '北京市', children: [] },
    ]);
    const retryButton = [...host.querySelectorAll('button')].find((button) =>
      button.textContent?.includes('重新加载'),
    );
    expect(retryButton).toBeTruthy();
    retryButton!.click();

    await vi.waitFor(() => {
      expect(areaApi.getAreaTree).toHaveBeenCalledTimes(2);
      expect(host.querySelector('.el-alert')).toBeNull();
    });
    expect(isElementHidden(host.querySelector<HTMLElement>('.vxe-grid'))).toBe(
      false,
    );
  });

  it('收到非 1003002 错误时不误显示地区与 IP 查询未启用提示', async () => {
    areaApi.getAreaTree.mockRejectedValueOnce(
      new BusinessError(
        {
          code: 500,
          message: '系统异常',
          data: null,
          error: null,
        },
        {},
      ),
    );
    const { host } = await mountAreaPage();

    await vi.waitFor(() => {
      expect(areaApi.getAreaTree).toHaveBeenCalledTimes(1);
    });
    await nextTick();

    const alerts = [...host.querySelectorAll('.el-alert')];
    expect(
      alerts.some((item) =>
        item.textContent?.includes('地区与 IP 查询未启用'),
      ),
    ).toBe(false);
    expect(isElementHidden(host.querySelector<HTMLElement>('.vxe-grid'))).toBe(
      false,
    );
  });

  it('IP 查询弹窗收到 1003002 时显示地区与 IP 查询未启用提示', async () => {
    areaApi.getAreaByIp.mockRejectedValueOnce(createNotInitializedError());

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

    const input = await vi.waitFor(() => {
      const field = document.querySelector<HTMLInputElement>(
        'input[placeholder="请输入 IP 地址"]',
      );
      expect(field).not.toBeNull();
      return field!;
    });
    input.value = '114.114.114.114';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();

    modal.onConfirm();
    await vi.waitFor(() => {
      expect(areaApi.getAreaByIp).toHaveBeenCalledWith('114.114.114.114');
      const alert = document.querySelector('[role="dialog"] .el-alert');
      expect(alert).not.toBeNull();
      expect(alert?.textContent).toContain('地区与 IP 查询未启用');
    });
  });
});
