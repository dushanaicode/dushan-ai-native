import { createApp, h, nextTick, ref } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import DataGrid from '#/views/system/dict/modules/data-grid.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const dictDataApi = vi.hoisted(() => ({
  deleteDictData: vi.fn(),
  deleteDictDataList: vi.fn(),
  exportDictData: vi.fn(),
  getDictDataPage: vi.fn(),
  getExportDictDataFields: vi.fn(),
  updateDictDataStatus: vi.fn(),
}));

vi.mock('#/api/system/dict/data', () => dictDataApi);
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '',
    getDictOptions: () => [],
    invalidate: vi.fn(),
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
  dictDataApi.getDictDataPage.mockResolvedValue({ items: [], total: 0 });
  dictDataApi.getExportDictDataFields.mockResolvedValue([
    { field: 'id', title: '字典编码' },
    { field: 'label', title: '字典标签' },
  ]);
  dictDataApi.exportDictData.mockResolvedValue(new Blob(['xlsx']));
});

async function mountDataGrid(initialDictType: string) {
  const createObjectUrl = vi
    .spyOn(URL, 'createObjectURL')
    .mockReturnValue('blob:dict-export');
  const revokeObjectUrl = vi
    .spyOn(URL, 'revokeObjectURL')
    .mockImplementation(() => undefined);
  const anchorClick = vi
    .spyOn(HTMLAnchorElement.prototype, 'click')
    .mockImplementation(() => undefined);
  onTestFinished(() => {
    createObjectUrl.mockRestore();
    revokeObjectUrl.mockRestore();
    anchorClick.mockRestore();
  });

  await initComponentAdapter();
  await initSetupVbenForm();

  const dictType = ref(initialDictType);
  const pinia = createPinia();
  useAccessStore(pinia).setAccessCodes(['system:dict:export']);

  const app = createApp({
    render: () => h(DataGrid, { dictType: dictType.value }),
  });
  app.use(pinia);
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
    expect(dictDataApi.getDictDataPage).toHaveBeenCalled();
  });

  async function triggerExport() {
    const exportButton = await vi.waitFor(() => {
      const button = [...host.querySelectorAll('button')].find((item) =>
        /(导出|Export)/i.test(item.textContent?.trim() ?? ''),
      );
      expect(button).toBeTruthy();
      return button!;
    });
    exportButton.click();

    const confirmButton = await vi.waitFor(() => {
      const button = document.querySelector<HTMLButtonElement>(
        '[role="dialog"] .el-button--primary',
      );
      expect(button).not.toBeNull();
      return button!;
    });
    confirmButton.click();
    await vi.waitFor(() => expect(dictDataApi.exportDictData).toHaveBeenCalled());
  }

  return { dictType, host, triggerExport };
}

describe('字典数据导出参数', () => {
  it('导出字典数据时合并当前选中的 dictType 与搜索条件', async () => {
    const { host, triggerExport } = await mountDataGrid('system_user_sex');

    const labelInput = await vi.waitFor(() => {
      const input = host.querySelector<HTMLInputElement>(
        'input[placeholder="请输入字典标签"]',
      );
      expect(input).not.toBeNull();
      return input!;
    });
    labelInput.value = '男';
    labelInput.dispatchEvent(new Event('input', { bubbles: true }));
    labelInput.dispatchEvent(new Event('change', { bubbles: true }));
    await nextTick();

    await triggerExport();

    const [params] = dictDataApi.exportDictData.mock.lastCall!;
    expect(params).toMatchObject({
      dictType: 'system_user_sex',
      fields: ['id', 'label'],
      label: '男',
    });
  });

  it('切换选中的 dictType 后导出参数携带新的 dictType', async () => {
    const { dictType, host, triggerExport } =
      await mountDataGrid('system_user_sex');

    dictDataApi.getDictDataPage.mockClear();
    dictDataApi.getDictDataPage.mockImplementation(
      async (params: { dictType: string }) =>
        params.dictType === 'common_status'
          ? {
              items: [
                {
                  dictType: 'common_status',
                  id: 'common-status-1',
                  label: '开启状态',
                  status: 0,
                  value: '1',
                },
              ],
              total: 1,
            }
          : { items: [], total: 0 },
    );
    dictType.value = 'common_status';
    await nextTick();
    await vi.waitFor(
      () => {
        expect(dictDataApi.getDictDataPage).toHaveBeenCalledWith(
          expect.objectContaining({ dictType: 'common_status' }),
        );
      },
      { timeout: 3000 },
    );
    // 列表加载完成（新类型数据已渲染）后才允许导出
    await vi.waitFor(() => expect(host.textContent).toContain('开启状态'), {
      timeout: 3000,
    });

    await triggerExport();

    const [params] = dictDataApi.exportDictData.mock.lastCall!;
    expect(params).toMatchObject({
      dictType: 'common_status',
      fields: ['id', 'label'],
    });
  });
});
