import { createApp } from 'vue';

import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import AccessLog from '../../dushan-frontend/apps/web-ele/src/views/infra/apiAccessLog/index.vue';
import ErrorLog from '../../dushan-frontend/apps/web-ele/src/views/infra/apiErrorLog/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { getApiAccessLogPage, getApiErrorLogPage, useVbenVxeGrid } = vi.hoisted(
  () => ({
    getApiAccessLogPage: vi.fn(),
    getApiErrorLogPage: vi.fn(),
    useVbenVxeGrid: vi.fn().mockReturnValue([() => null, {}]),
  }),
);

vi.mock('#/adapter/vxe-table', () => ({ useVbenVxeGrid }));
vi.mock('#/api/infra/api-access-log', () => ({ getApiAccessLogPage }));
vi.mock('#/api/infra/api-error-log', () => ({ getApiErrorLogPage }));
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
  ['访问日志', AccessLog, getApiAccessLogPage],
  ['错误日志', ErrorLog, getApiErrorLogPage],
] as const)(
  '%s 将手输的长用户编号原样传给分页接口',
  async (_, page, getPage) => {
    const app = createApp(page);
    app.mount(document.createElement('div'));
    onTestFinished(() => app.unmount());

    const [options] = useVbenVxeGrid.mock.lastCall!;
    const field = options.formOptions.schema.find(
      (item: { fieldName: string }) => item.fieldName === 'userId',
    );
    expect(field.component).toBe('Input');

    const userId = '910000000000000101';
    await options.gridOptions.proxyConfig.ajax.query(
      { page: { currentPage: 1, pageSize: 10 } },
      { userId: field.valueFormat(userId) },
    );
    expect(getPage).toHaveBeenLastCalledWith(
      expect.objectContaining({ userId }),
    );
    expect(field.valueFormat('')).toBeUndefined();
  },
);
