import { createApp } from 'vue';

import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import JobLog from '../../dushan-frontend/apps/web-ele/src/views/infra/job-log/index.vue';

const { getJobLogPage, route, useVbenVxeGrid } = vi.hoisted(() => ({
  getJobLogPage: vi.fn(),
  route: { query: {} as { jobId?: string } },
  useVbenVxeGrid: vi.fn().mockReturnValue([() => null, {}]),
}));

vi.mock('vue-router', () => ({ useRoute: () => route }));
vi.mock('#/adapter/vxe-table', () => ({ useVbenVxeGrid }));
vi.mock('#/api/infra/job/log', () => ({ getJobLogPage }));
vi.mock('#/components', () => ({
  useExportModal: () => ({ ExportModal: () => null }),
}));
vi.mock('#/services/dictionary/context', () => ({ useDictionary: () => ({}) }));
vi.mock('../../dushan-frontend/packages/effects/common-ui/src/index', () => ({
  Page: () => null,
  useVbenModal: () => [() => null, {}],
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

const pagination = { page: { currentPage: 1, pageSize: 10 } };

function mountLogPage(jobId?: string) {
  route.query = { jobId };
  const app = createApp(JobLog);
  app.mount(document.createElement('div'));
  onTestFinished(() => app.unmount());
  const [options] = useVbenVxeGrid.mock.lastCall!;
  return {
    field: options.formOptions.schema.find(
      (field: { fieldName: string }) => field.fieldName === 'jobId',
    ),
    query: options.gridOptions.proxyConfig.ajax.query,
  };
}

it('路由中的长任务编号原样填入表单并传给分页接口', async () => {
  const jobId = '910000000000000101';
  const { field, query } = mountLogPage(jobId);
  expect.soft(field.defaultValue).toBe(jobId);
  await query(pagination, { jobId: field.defaultValue });
  expect(getJobLogPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ jobId }),
  );
});

it('手输的任务编号以字符串传给分页接口', async () => {
  const jobId = '41';
  const { field, query } = mountLogPage();
  expect.soft(field.component).toBe('Input');
  await query(pagination, { jobId });
  expect(getJobLogPage).toHaveBeenLastCalledWith(
    expect.objectContaining({ jobId }),
  );
});
