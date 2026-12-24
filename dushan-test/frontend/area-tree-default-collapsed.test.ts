import { createApp, nextTick } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import AreaPage from '#/views/system/area/index.vue';

const areaApi = vi.hoisted(() => ({
  getAreaByIp: vi.fn(),
  getAreaTree: vi.fn(),
}));

vi.mock('#/api/system/area', () => areaApi);

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
});

it('地区树默认折叠只显示省级节点，工具栏按钮与状态一致并支持手动展开与收缩', async () => {
  areaApi.getAreaTree.mockResolvedValueOnce([
    {
      children: [
        {
          children: [{ id: 110_101, name: '东城区' }],
          id: 110_100,
          name: '市辖区',
        },
      ],
      id: 110_000,
      name: '北京市',
    },
    {
      children: [
        {
          children: [{ id: 320_102, name: '玄武区' }],
          id: 320_100,
          name: '南京市',
        },
      ],
      id: 320_000,
      name: '江苏省',
    },
  ]);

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

  await vi.waitFor(() => {
    expect(areaApi.getAreaTree).toHaveBeenCalledTimes(1);
    expect(host.textContent).toContain('北京市');
    expect(host.textContent).toContain('江苏省');
  });
  await nextTick();

  // 默认折叠：不展开市、区级子节点，按钮显示“展开”
  expect(host.textContent).not.toContain('市辖区');
  expect(host.textContent).not.toContain('东城区');
  expect(host.textContent).not.toContain('南京市');
  expect(host.textContent).not.toContain('玄武区');

  const findToggleButton = () =>
    [...host.querySelectorAll('button')].find(
      (btn) =>
        btn.textContent?.trim() === '展开' ||
        btn.textContent?.trim() === '收缩',
    );
  expect(findToggleButton()?.textContent?.trim()).toBe('展开');

  // 点击“展开”后展开全部节点，按钮切换为“收缩”
  findToggleButton()!.click();
  await vi.waitFor(() => {
    expect(host.textContent).toContain('市辖区');
    expect(host.textContent).toContain('东城区');
    expect(host.textContent).toContain('南京市');
    expect(host.textContent).toContain('玄武区');
    expect(findToggleButton()?.textContent?.trim()).toBe('收缩');
  });

  // 再次点击“收缩”后恢复折叠，按钮切换回“展开”
  findToggleButton()!.click();
  await vi.waitFor(() => {
    expect(host.textContent).not.toContain('东城区');
    expect(host.textContent).not.toContain('玄武区');
    expect(findToggleButton()?.textContent?.trim()).toBe('展开');
  });
});
