import { createApp } from 'vue';

import { afterAll, expect, it, vi } from 'vitest';

import DataSourceConfig from '../../dushan-frontend/apps/web-ele/src/views/infra/dataSourceConfig/index.vue';
import FileConfig from '../../dushan-frontend/apps/web-ele/src/views/infra/fileConfig/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { getDataSourceConfigPage, getFileConfigPage, useVbenVxeGrid } =
  vi.hoisted(() => ({
    getDataSourceConfigPage: vi.fn(),
    getFileConfigPage: vi.fn(),
    useVbenVxeGrid: vi.fn().mockReturnValue([() => null, {}]),
  }));

vi.mock('#/adapter/vxe-table', () => ({ useVbenVxeGrid }));
vi.mock('#/api/infra/data-source-config', () => ({ getDataSourceConfigPage }));
vi.mock('#/api/infra/file-config', () => ({ getFileConfigPage }));
vi.mock('#/components', () => ({
  useExportModal: () => ({ ExportModal: () => null }),
}));
vi.mock('#/services/dictionary/context', () => ({ useDictionary: () => ({}) }));
vi.mock('../../dushan-frontend/packages/effects/common-ui/src/index', () => ({
  Page: () => null,
  useVbenModal: () => [() => null, {}],
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

it.each([
  { name: '数据源', page: DataSourceConfig, getPage: getDataSourceConfigPage },
  { name: '存储配置', page: FileConfig, getPage: getFileConfigPage },
])('$name分页请求保留创建时间范围', async ({ page, getPage }) => {
  const start = new Date('2026-06-01T00:00:00.000Z');
  const end = new Date('2026-06-01T23:59:59.999Z');
  const app = createApp(page);
  app.mount(document.createElement('div'));
  try {
    const [options] = useVbenVxeGrid.mock.lastCall!;
    await options.gridOptions.proxyConfig.ajax.query(
      { page: { currentPage: 1, pageSize: 10 } },
      { createTime: [start, end] },
    );
    expect(getPage).toHaveBeenCalledWith(
      expect.objectContaining({ createTime: [start, end] }),
    );
  } finally {
    app.unmount();
  }
});
