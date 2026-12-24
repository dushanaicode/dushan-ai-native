import { createApp, defineComponent, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { afterAll, beforeEach, expect, it, onTestFinished, vi } from 'vitest';

import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import RolePage from '../../dushan-frontend/apps/web-ele/src/views/system/role/index.vue';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { exportModalOpen, exportModalSetData, get, getFormValues } = vi.hoisted(
  () => ({
    exportModalOpen: vi.fn(),
    exportModalSetData: vi.fn(),
    get: vi.fn(),
    getFormValues: vi.fn(),
  }),
);

vi.mock('#/api/request', () => ({
  requestClient: {
    delete: vi.fn(),
    download: vi.fn(),
    get,
    post: vi.fn(),
    put: vi.fn(),
  },
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: () => '启用',
    getDictOptions: () => [],
  }),
}));

vi.mock('@vben/common-ui', () => ({
  Page: defineComponent({
    name: 'MockPage',
    setup(_props, { slots }) {
      return () => h('div', slots.default?.());
    },
  }),
  confirm: vi.fn(),
  useVbenModal: () => [
    defineComponent({ name: 'MockModal', setup: () => () => null }),
    { open: vi.fn(), setData: vi.fn().mockReturnThis() },
  ],
}));

vi.mock('#/adapter/vxe-table', () => ({
  ACTION_ICON: {
    ADD: 'add',
    DELETE: 'delete',
    DOWNLOAD: 'download',
    EDIT: 'edit',
  },
  TableAction: defineComponent({
    name: 'MockTableAction',
    props: {
      actions: {
        default: () => [],
        type: Array,
      },
    },
    setup(props) {
      return () =>
        h(
          'div',
          (
            props.actions as Array<{ label: string; onClick?: () => void }>
          ).map((action) =>
            h(
              'button',
              {
                onClick: action.onClick,
                type: 'button',
              },
              action.label,
            ),
          ),
        );
    },
  }),
  useVbenVxeGrid: () => [
    defineComponent({
      name: 'MockGrid',
      setup(_props, { slots }) {
        return () => h('div', slots['toolbar-tools']?.());
      },
    }),
    {
      formApi: { getValues: getFormValues },
      query: vi.fn(),
    },
  ],
}));

vi.mock('#/components', () => ({
  useExportModal: () => ({
    ExportModal: defineComponent({
      name: 'MockExportModal',
      setup(_props, { expose }) {
        expose({
          open: exportModalOpen,
          setData: exportModalSetData,
        });
        return () => h('div');
      },
    }),
  }),
}));

vi.mock(
  '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-data-permission-form.vue',
  () => ({ default: defineComponent({ setup: () => () => null }) }),
);
vi.mock(
  '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/assign-menu-form.vue',
  () => ({ default: defineComponent({ setup: () => () => null }) }),
);
vi.mock(
  '../../dushan-frontend/apps/web-ele/src/views/system/role/modules/form.vue',
  () => ({ default: defineComponent({ setup: () => () => null }) }),
);

beforeEach(() => {
  vi.clearAllMocks();
  getFormValues.mockResolvedValue({ name: '审计员' });
  get.mockResolvedValue([{ field: 'name', title: '角色名称' }]);
});

afterAll(() => vi.dynamicImportSettled());

async function mountRolePage() {
  const app = createApp({ render: () => h(RolePage) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  const vm = app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { host, vm };
}

function findExportButton(host: HTMLElement) {
  const buttons = [...host.querySelectorAll<HTMLButtonElement>('button')];
  const target = buttons.find((el) => el.textContent?.includes('导出'));
  expect(target).toBeDefined();
  return target!;
}

it('导出弹窗实例未就绪时点击导出报错且不调用导出弹窗方法', async () => {
  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());

  const { host, vm } = await mountRolePage();
  const roleComponent = vm.$.subTree.component!;
  roleComponent.setupState.exportTableRef = null;
  await nextTick();

  findExportButton(host).click();
  await vi.waitFor(() =>
    expect(errorSpy).toHaveBeenCalledWith('导出弹窗未就绪，无法打开导出'),
  );
  expect(get).not.toHaveBeenCalled();
  expect(exportModalSetData).not.toHaveBeenCalled();
  expect(exportModalOpen).not.toHaveBeenCalled();
});

it('异步获取导出字段后导出弹窗实例丢失时报错且不调用 setData 或 open', async () => {
  const errorSpy = vi.spyOn(ElMessage, 'error');
  onTestFinished(() => errorSpy.mockRestore());

  let resolveFields!: (value: Array<{ field: string; title: string }>) => void;
  get.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        resolveFields = resolve;
      }),
  );

  const { host, vm } = await mountRolePage();
  const roleComponent = vm.$.subTree.component!;

  findExportButton(host).click();
  await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(1));

  roleComponent.setupState.exportTableRef = null;
  resolveFields([{ field: 'name', title: '角色名称' }]);

  await vi.waitFor(() =>
    expect(errorSpy).toHaveBeenCalledWith('导出弹窗未就绪，无法打开导出'),
  );
  expect(exportModalSetData).not.toHaveBeenCalled();
  expect(exportModalOpen).not.toHaveBeenCalled();
});

it('导出弹窗就绪时点击导出注入配置并打开弹窗', async () => {
  const { host } = await mountRolePage();

  findExportButton(host).click();
  await vi.waitFor(() => expect(exportModalOpen).toHaveBeenCalledTimes(1));
  expect(exportModalSetData).toHaveBeenCalledWith(
    expect.objectContaining({
      columns: [{ field: 'name', title: '角色名称' }],
      fileName: '角色数据.xlsx',
      searchParams: { name: '审计员' },
    }),
  );
});
