import { createApp, defineComponent, h, nextTick } from 'vue';

import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { useGridFormSchema as useFileConfigGridFormSchema } from '#/views/infra/fileConfig/data';
import FileConfigPage from '#/views/infra/fileConfig/index.vue';
import JobPage from '#/views/infra/job/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

interface CapturedAction {
  disabled?: boolean;
  label?: string;
  onClick?: () => unknown;
  popConfirm?: { confirm?: () => unknown; title?: string };
}

const mocks = vi.hoisted(() => ({
  confirm: vi.fn(),
  deleteFileConfig: vi.fn(),
  deleteFileConfigList: vi.fn(),
  deleteJob: vi.fn(),
  deleteJobList: vi.fn(),
  getFileConfigPage: vi.fn(),
  getJobPage: vi.fn(),
  gridOptionsList: [] as Array<Record<string, any>>,
  gridQuery: vi.fn(),
  loadingClose: vi.fn(),
  messageSuccess: vi.fn(),
  messageWarning: vi.fn(),
  openWindow: vi.fn(),
  rowActions: [] as CapturedAction[],
  rowDropDownActions: [] as CapturedAction[],
  testFileConfig: vi.fn(),
  toolbarActions: [] as CapturedAction[],
}));

vi.mock('../../dushan-frontend/packages/effects/common-ui/src/index', () => ({
  confirm: mocks.confirm.mockResolvedValue(undefined),
  Page: defineComponent({
    setup(_, { slots }) {
      return () => h('div', slots.default?.());
    },
  }),
  useVbenModal: () => [
    defineComponent({
      emits: ['success'],
      setup() {
        return () => null;
      },
    }),
    { open: vi.fn(), setData: vi.fn().mockReturnThis() },
  ],
}));

vi.mock('@vben/utils', () => ({
  isEmpty: (value: unknown) =>
    Array.isArray(value) ? value.length === 0 : !value,
  openWindow: mocks.openWindow,
}));

vi.mock('element-plus', () => ({
  ElLoading: { service: () => ({ close: mocks.loadingClose }) },
  ElMessage: {
    success: mocks.messageSuccess,
    warning: mocks.messageWarning,
  },
}));

vi.mock('vue-router', () => ({
  useRouter: () => ({ currentRoute: { value: { name: 'InfraJob' } }, push: vi.fn() }),
}));

vi.mock('#/locales', () => ({
  $t: (key: string) => key,
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '开启',
    getDictOptions: () => [],
  }),
}));

vi.mock('#/components', () => ({
  useExportModal: () => ({
    ExportModal: defineComponent({ setup: () => () => null }),
  }),
}));

vi.mock('#/adapter/vxe-table', () => ({
  ACTION_ICON: {
    ADD: 'add',
    DELETE: 'delete',
    DOWNLOAD: 'download',
    EDIT: 'edit',
    LOG: 'log',
    REFRESH: 'refresh',
    VIEW: 'view',
  },
  TableAction: defineComponent({
    props: {
      actions: { default: () => [], type: Array },
      dropDownActions: { default: () => [], type: Array },
    },
    setup(props) {
      return () => {
        const actions = props.actions as CapturedAction[];
        const dropDown = props.dropDownActions as CapturedAction[];
        if (actions.some((item) => item.label === 'ui.actionTitle.deleteBatch')) {
          mocks.toolbarActions = actions;
        } else {
          mocks.rowActions = actions;
          mocks.rowDropDownActions = dropDown;
        }
        return h('div');
      };
    },
  }),
  useVbenVxeGrid: (options: Record<string, any>) => {
    mocks.gridOptionsList.push(options);
    const Grid = defineComponent({
      setup(_, { slots }) {
        return () =>
          h('div', [
            slots['toolbar-tools']?.(),
            slots.actions?.({
              row: { id: '101', master: false, name: '测试条目' },
            }),
          ]);
      },
    });
    const gridApi = {
      formApi: { getValues: vi.fn().mockResolvedValue({}) },
      query: mocks.gridQuery,
    };
    return [Grid, gridApi];
  },
}));

vi.mock('#/api/infra/file-config', () => ({
  deleteFileConfig: mocks.deleteFileConfig,
  deleteFileConfigList: mocks.deleteFileConfigList,
  getFileConfigPage: mocks.getFileConfigPage,
  testFileConfig: mocks.testFileConfig,
  updateFileConfigMaster: vi.fn(),
}));

vi.mock('#/api/infra/job', () => ({
  deleteJob: mocks.deleteJob,
  deleteJobList: mocks.deleteJobList,
  exportJob: vi.fn(),
  getExportJobFields: vi.fn(),
  getJobPage: mocks.getJobPage,
  syncJob: vi.fn(),
  triggerJob: vi.fn(),
  updateJobStatus: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
  mocks.gridOptionsList.length = 0;
  mocks.toolbarActions = [];
  mocks.rowActions = [];
  mocks.rowDropDownActions = [];
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

function mountPage(component: any) {
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(component);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return mocks.gridOptionsList.at(-1)!;
}

it('存储配置搜索表单不包含后端缺失的状态筛选项', () => {
  const fields = useFileConfigGridFormSchema().map((item) => item.fieldName);
  expect(fields).not.toContain('status');
});

it('存储配置测试成功后仅提示连接测试成功，不弹确认框也不打开已删文件地址', async () => {
  mocks.testFileConfig.mockResolvedValue('https://files.example.test/deleted.txt');
  mountPage(FileConfigPage);
  await nextTick();

  const testAction = mocks.rowDropDownActions.find(
    (item) => item.label === 'common.test',
  );
  expect(testAction?.onClick).toBeTypeOf('function');
  await testAction!.onClick!();

  expect(mocks.testFileConfig).toHaveBeenCalledExactlyOnceWith('101');
  expect(mocks.messageSuccess).toHaveBeenCalledWith('page.infra.fileConfig.testSucceeded');
  expect(mocks.confirm).not.toHaveBeenCalled();
  expect(mocks.openWindow).not.toHaveBeenCalled();
});

it('存储配置单条删除和列表刷新后清空批量删除勾选状态', async () => {
  mocks.deleteFileConfig.mockResolvedValue(true);
  mocks.getFileConfigPage.mockResolvedValue({ items: [], total: 0 });
  const gridOptions = mountPage(FileConfigPage);
  await nextTick();

  const batchDelete = () =>
    mocks.toolbarActions.find(
      (item) => item.label === 'ui.actionTitle.deleteBatch',
    );
  const singleDelete = () =>
    mocks.rowActions.find((item) => item.label === 'common.delete');

  gridOptions.gridEvents.checkboxChange({
    records: [{ id: '101', master: false, name: '配置一' }],
  });
  await nextTick();
  expect(batchDelete()?.disabled).toBe(false);

  await singleDelete()!.popConfirm!.confirm!();
  await nextTick();
  expect(batchDelete()?.disabled).toBe(true);

  gridOptions.gridEvents.checkboxChange({
    records: [{ id: '102', master: false, name: '配置二' }],
  });
  await nextTick();
  expect(batchDelete()?.disabled).toBe(false);

  await gridOptions.gridOptions.proxyConfig.ajax.query(
    { page: { currentPage: 1, pageSize: 10 } },
    {},
  );
  await nextTick();
  expect(batchDelete()?.disabled).toBe(true);
});

it('定时任务单条删除和列表刷新后清空批量删除勾选状态', async () => {
  mocks.deleteJob.mockResolvedValue(true);
  mocks.getJobPage.mockResolvedValue({ items: [], total: 0 });
  const gridOptions = mountPage(JobPage);
  await nextTick();

  const batchDelete = () =>
    mocks.toolbarActions.find(
      (item) => item.label === 'ui.actionTitle.deleteBatch',
    );
  const singleDelete = () =>
    mocks.rowActions.find((item) => item.label === 'common.delete');

  gridOptions.gridEvents.checkboxChange({
    records: [{ id: '201', name: '任务一' }],
  });
  await nextTick();
  expect(batchDelete()?.disabled).toBe(false);

  await singleDelete()!.popConfirm!.confirm!();
  await nextTick();
  expect(batchDelete()?.disabled).toBe(true);

  gridOptions.gridEvents.checkboxChange({
    records: [{ id: '202', name: '任务二' }],
  });
  await nextTick();
  expect(batchDelete()?.disabled).toBe(false);

  await gridOptions.gridOptions.proxyConfig.ajax.query(
    { page: { currentPage: 1, pageSize: 10 } },
    {},
  );
  await nextTick();
  expect(batchDelete()?.disabled).toBe(true);
});
