import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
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
import { SwitchStatus } from '#/constants/status';
import { setupI18n } from '#/locales';
import ImportTable from '#/views/infra/codegen/modules/import-table.vue';

import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const mocks = vi.hoisted(() => ({
  createCodegenList: vi.fn(),
  getDataSourceConfigListByStatus: vi.fn(),
  getSchemaTableList: vi.fn(),
}));

vi.mock('#/api/infra/data-source-config', () => ({
  getDataSourceConfigListByStatus: mocks.getDataSourceConfigListByStatus,
}));

vi.mock('#/api/infra/codegen', () => ({
  createCodegenList: mocks.createCodegenList,
  getSchemaTableList: mocks.getSchemaTableList,
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
});

async function openImportModal() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: ImportTable });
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

  modal.open();
  await vi.dynamicImportSettled();
  await nextTick();
  return { host, modal };
}

describe('代码生成导入数据库表弹窗', () => {
  it('没有可用数据源时弹窗显示引导提示', async () => {
    mocks.getDataSourceConfigListByStatus.mockResolvedValue([]);
    mocks.getSchemaTableList.mockResolvedValue([]);

    await openImportModal();

    await vi.waitFor(() => {
      expect(mocks.getDataSourceConfigListByStatus).toHaveBeenCalledWith(
        SwitchStatus.ENABLED,
      );
      const alert = document.querySelector('[role="dialog"] .el-alert');
      expect(alert).not.toBeNull();
      expect(alert?.textContent).toContain(
        '暂无可用数据源，请先到“基础设施 / 数据源配置”新增并启用',
      );
    });
  });

  it('没有数据源直接确认时优先提示选择数据源，而不是提示选择表', async () => {
    mocks.getDataSourceConfigListByStatus.mockResolvedValue([]);
    mocks.getSchemaTableList.mockResolvedValue([]);
    const warning = vi
      .spyOn(ElMessage, 'warning')
      .mockImplementation(() => ({ close: vi.fn() }) as any);
    onTestFinished(() => warning.mockRestore());

    const { modal } = await openImportModal();

    await vi.waitFor(() => {
      expect(mocks.getDataSourceConfigListByStatus).toHaveBeenCalledWith(
        SwitchStatus.ENABLED,
      );
    });

    modal.onConfirm();
    await vi.waitFor(() => {
      expect(warning).toHaveBeenCalledTimes(1);
    });
    expect(warning).toHaveBeenCalledWith('请选择数据源');
    expect(mocks.createCodegenList).not.toHaveBeenCalled();
  });

  it('有可用数据源时不显示空提示，未勾选表时确认提示选择需要导入的表', async () => {
    mocks.getDataSourceConfigListByStatus.mockResolvedValue([
      { id: '1', name: '主数据源' },
    ]);
    mocks.getSchemaTableList.mockResolvedValue([
      { comment: '测试表', name: 'demo_table' },
    ]);
    const warning = vi
      .spyOn(ElMessage, 'warning')
      .mockImplementation(() => ({ close: vi.fn() }) as any);
    onTestFinished(() => warning.mockRestore());

    const { modal } = await openImportModal();

    await vi.waitFor(() => {
      expect(mocks.getSchemaTableList).toHaveBeenCalledWith(
        expect.objectContaining({ dataSourceConfigId: '1' }),
      );
    });
    expect(document.querySelector('[role="dialog"] .el-alert')).toBeNull();

    modal.onConfirm();
    await vi.waitFor(() => {
      expect(warning).toHaveBeenCalledTimes(1);
    });
    expect(warning).toHaveBeenCalledWith('请选择需要导入的表');
    expect(mocks.createCodegenList).not.toHaveBeenCalled();
  });
});
