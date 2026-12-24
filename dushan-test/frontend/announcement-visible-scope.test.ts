import { createApp, defineComponent, h, nextTick } from 'vue';

import { ElLoading } from 'element-plus';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { DICT_TYPE } from '../../dushan-frontend/apps/web-ele/src/constants/dict-types';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import {
  useFormSchema,
  useGridColumns,
  useGridFormSchema,
} from '../../dushan-frontend/apps/web-ele/src/views/system/announcement/data';
import AnnouncementForm from '../../dushan-frontend/apps/web-ele/src/views/system/announcement/modules/form.vue';
import AnnouncementPreview from '../../dushan-frontend/apps/web-ele/src/views/system/announcement/modules/preview.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import {
  globalShareState,
  useVbenModal,
} from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));

const dictMap: Record<string, Array<{ label: string; value: boolean | number }>> =
  {
    infra_boolean_string: [
      { label: '是', value: true },
      { label: '否', value: false },
    ],
    system_announcement_category: [
      { label: '系统通知', value: 1 },
      { label: '版本更新', value: 2 },
    ],
    system_announcement_status: [
      { label: '草稿', value: 0 },
      { label: '待发布', value: 1 },
      { label: '已发布', value: 2 },
      { label: '已过期', value: 3 },
    ],
    system_announcement_visible_scope: [
      { label: '全部', value: 0 },
      { label: '仅会员', value: 1 },
      { label: '仅管理员', value: 2 },
    ],
  };

const getDictOptionsSpy = vi.hoisted(() =>
  vi.fn((type: string) => dictMap[type] ?? []),
);

vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
vi.mock('@vben/plugins/tiptap', () => ({
  VbenTiptapPreview: defineComponent({
    name: 'StubTiptapPreview',
    props: { content: { default: '', type: String } },
    setup(props) {
      return () => h('div', { class: 'stub-tiptap-preview' }, props.content);
    },
  }),
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    ensure: vi.fn(async () => {}),
    getDictData: (type: string, value: unknown) => {
      const matched = (dictMap[type] ?? []).find(
        (item) => String(item.value) === String(value),
      );
      return matched
        ? {
            colorType: 'primary',
            label: matched.label,
            value: String(matched.value),
          }
        : undefined;
    },
    getDictLabel: (type: string, value: unknown) => {
      const matched = (dictMap[type] ?? []).find(
        (item) => String(item.value) === String(value),
      );
      return matched ? matched.label : String(value);
    },
    getDictOptions: getDictOptionsSpy,
    status: 'ready',
    version: 1,
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('9001');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

async function mountModal(component: any, onSuccess?: () => void) {
  await initComponentAdapter();
  globalShareState.setComponents({
    ...globalShareState.getComponents(),
    RichTextarea: {
      emits: ['update:modelValue'],
      props: ['modelValue'],
      render(this: { modelValue?: string }) {
        return h('textarea', { value: this.modelValue ?? '' });
      },
    },
  });
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({
    render: () => h(Modal, onSuccess ? { onSuccess } : undefined),
  });
  app.use(ElLoading);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { host, modal };
}

function captureMountedForms() {
  const forms: FormApi[] = [];
  const origMount = FormApi.prototype.mount;
  const spy = vi
    .spyOn(FormApi.prototype, 'mount')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!forms.includes(this)) forms.push(this);
      return origMount.apply(this, args);
    });
  onTestFinished(() => spy.mockRestore());
  return forms;
}

describe('公告可见范围：字典、Schema、表单与预览', () => {
  it('DICT_TYPE 注册 system_announcement_visible_scope，Schema 与表格列完整对齐', async () => {
    await setupI18n(createApp(() => null));
    expect(DICT_TYPE.SYSTEM_ANNOUNCEMENT_VISIBLE_SCOPE).toBe(
      'system_announcement_visible_scope',
    );

    const formSchema = useFormSchema();
    const fieldNames = formSchema.map((item) => item.fieldName);
    const categoryIdx = fieldNames.indexOf('category');
    expect(fieldNames[categoryIdx + 1]).toBe('visibleScope');

    const titleField = formSchema.find((item) => item.fieldName === 'title');
    const contentField = formSchema.find(
      (item) => item.fieldName === 'content',
    );
    expect(titleField?.formItemClass).toBe('col-span-2');
    expect(contentField?.formItemClass).toBe('col-span-2');

    const singleColFields = formSchema.filter(
      (item) =>
        item.fieldName !== 'id' &&
        item.formItemClass !== 'col-span-2',
    );
    expect(singleColFields.length % 2).toBe(0);

    // 每个全宽项之间的单栏字段区段都必须两两成对，避免两列网格出现半行空缺
    const singleColSegments: number[] = [];
    let contiguousSingleCount = 0;
    for (const item of formSchema) {
      if (item.fieldName === 'id') continue;
      if (item.formItemClass === 'col-span-2') {
        singleColSegments.push(contiguousSingleCount);
        contiguousSingleCount = 0;
      } else {
        contiguousSingleCount += 1;
      }
    }
    singleColSegments.push(contiguousSingleCount);
    expect(singleColSegments.map((count) => count % 2)).toEqual(
      singleColSegments.map(() => 0),
    );

    const statusField = formSchema.find((item) => item.fieldName === 'status');
    expect(statusField).toBeDefined();
    expect(statusField?.component).toBe('Select');
    expect(statusField?.label).toBe('公告状态');
    expect(statusField?.formItemClass).toBeUndefined();
    expect(typeof statusField?.componentProps).toBe('function');
    const resolvedStatusProps =
      typeof statusField?.componentProps === 'function'
        ? (statusField.componentProps as () => Record<string, unknown>)()
        : {};
    expect(resolvedStatusProps.placeholder).toBe('请选择公告状态');
    expect(resolvedStatusProps.clearable).not.toBe(true);
    expect(resolvedStatusProps.options).toEqual(
      dictMap.system_announcement_status.filter((item) => item.value === 0),
    );
    expect(getDictOptionsSpy).toHaveBeenCalledWith(
      'system_announcement_status',
      'number',
    );

    const visibleScopeField = formSchema[categoryIdx + 1]!;
    expect(visibleScopeField.component).toBe('RadioGroup');
    expect(visibleScopeField.label).toBe('可见范围');
    expect(visibleScopeField.defaultValue).toBe(2);
    expect(typeof visibleScopeField.componentProps).toBe('function');
    const resolvedFormProps = (
      visibleScopeField.componentProps as () => Record<string, unknown>
    )();
    expect(resolvedFormProps.isButton).toBe(true);
    expect(getDictOptionsSpy).toHaveBeenCalledWith(
      'system_announcement_visible_scope',
      'number',
    );

    const gridFormSchema = useGridFormSchema();
    const filterField = gridFormSchema.find(
      (item) => item.fieldName === 'visibleScope',
    );
    expect(filterField?.component).toBe('Select');
    expect(filterField?.label).toBe('可见范围');
    expect(typeof filterField?.componentProps).toBe('function');

    const columns = useGridColumns() ?? [];
    const colCategoryIdx = columns.findIndex((col) => col.field === 'category');
    expect(columns[colCategoryIdx + 1]).toMatchObject({
      cellRender: {
        name: 'CellDict',
        props: { type: 'system_announcement_visible_scope' },
      },
      field: 'visibleScope',
      minWidth: 110,
      title: '可见范围',
    });
  });

  it('公告表单新建默认可见范围为仅管理员(2)，提交带 visibleScope，编辑后再新建回到默认值 2', async () => {
    const forms = captureMountedForms();
    const onSuccess = vi.fn();
    get.mockResolvedValue({
      category: 1,
      content: '<p>会员专享公告</p>',
      createTime: '2026-12-10T10:00:00',
      id: '8001',
      isTop: true,
      publisher: '管理员',
      sort: 1,
      status: 0,
      title: '会员公告',
      visibleScope: 1,
    });

    const { modal } = await mountModal(AnnouncementForm, onSuccess);
    modal.setData(null).open();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));
    const formApi = forms.at(-1)!;

    await vi.waitFor(async () => {
      expect((await formApi.getValues()).visibleScope).toBe(2);
    });

    await formApi.setValues({
      category: 1,
      content: '<p>默认仅管理员可见</p>',
      publisher: '运营管理员',
      title: '内部维护公告',
    });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(post).toHaveBeenCalledOnce());
    expect(post).toHaveBeenLastCalledWith(
      '/system/announcement/create',
      expect.objectContaining({
        category: 1,
        content: '<p>默认仅管理员可见</p>',
        publisher: '运营管理员',
        title: '内部维护公告',
        visibleScope: 2,
      }),
      { __session: signedInSession },
    );

    // 编辑一条 visibleScope=1 的公告并修改为 0（全部）后提交
    modal.setData({ id: '8001' }).open();
    await vi.waitFor(async () => {
      expect((await formApi.getValues()).visibleScope).toBe(1);
    });
    await formApi.setValues({ visibleScope: 0 });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(put).toHaveBeenCalledOnce());
    expect(put).toHaveBeenLastCalledWith(
      '/system/announcement/update',
      expect.objectContaining({
        id: '8001',
        visibleScope: 0,
      }),
      { __session: signedInSession },
    );

    // 再次以新建模式打开，visibleScope 必须重置回默认值 2
    modal.setData(null).open();
    await vi.waitFor(async () => {
      expect((await formApi.getValues()).visibleScope).toBe(2);
    });
  });

  it('公告表单公告状态渲染为单行下拉框，默认值、编辑撤回草稿与重置行为一致', async () => {
    const forms = captureMountedForms();
    const onSuccess = vi.fn();
    get.mockResolvedValue({
      category: 1,
      content: '<p>待发布公告正文</p>',
      createTime: '2026-12-10T10:00:00',
      id: '8003',
      isTop: false,
      publisher: '管理员',
      sort: 0,
      status: 1,
      title: '待发布公告',
      visibleScope: 2,
    });

    const { modal } = await mountModal(AnnouncementForm, onSuccess);
    modal.setData(null).open();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0), {
      timeout: 5000,
    });
    const formApi = forms.at(-1);
    expect(formApi).toBeDefined();
    if (!formApi) {
      return;
    }

    await vi.waitFor(async () => {
      expect((await formApi.getValues()).status).toBe(0);
    });

    await vi.waitFor(
      () => {
        const labels = [...document.querySelectorAll('[role="dialog"] label')];
        const findItemByLabel = (label: string) =>
          labels.find((el) => el.textContent?.includes(label))?.parentElement;

        const statusItem = findItemByLabel('公告状态');
        expect(statusItem).toBeDefined();
        expect(statusItem?.querySelector('.el-select')).not.toBeNull();
        expect(statusItem?.querySelector('.el-radio-group')).toBeNull();
        expect(statusItem?.textContent).toContain('草稿');

        expect(
          findItemByLabel('可见范围')?.querySelector('.el-radio-group'),
        ).not.toBeNull();
        expect(
          findItemByLabel('是否置顶')?.querySelector('.el-radio-group'),
        ).not.toBeNull();
      },
      { timeout: 5000 },
    );

    await formApi.setValues({
      category: 1,
      content: '<p>默认草稿状态公告</p>',
      publisher: '运营管理员',
      title: '草稿状态测试公告',
    });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(post).toHaveBeenCalledOnce());
    expect(post).toHaveBeenLastCalledWith(
      '/system/announcement/create',
      expect.objectContaining({
        status: 0,
        title: '草稿状态测试公告',
      }),
      { __session: signedInSession },
    );

    // 编辑待发布公告时撤回并锁定为草稿(0)后提交
    modal.setData({ id: '8003' }).open();
    await vi.waitFor(
      async () => {
        const values = await formApi.getValues();
        expect(values.title).toBe('待发布公告');
        expect(values.status).toBe(0);
      },
      { timeout: 5000 },
    );
    await formApi.setValues({ title: '待发布公告已更新' });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(put).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
    expect(put).toHaveBeenLastCalledWith(
      '/system/announcement/update',
      expect.objectContaining({
        id: '8003',
        status: 0,
        title: '待发布公告已更新',
      }),
      { __session: signedInSession },
    );

    // 再次以新建模式打开，status 必须重置回默认草稿(0)
    modal.setData(null).open();
    await vi.waitFor(async () => {
      expect((await formApi.getValues()).status).toBe(0);
    });
  });

  it('公告预览弹窗在元信息区渲染可见范围字典标签', async () => {
    get.mockResolvedValue({
      category: 1,
      content: '<p>活动公告正文内容</p>',
      createTime: '2026-12-10T10:00:00',
      id: '8002',
      isTop: false,
      publisher: '系统运营',
      publishTime: '2026-12-10T12:00:00',
      sort: 0,
      status: 2,
      title: '会员活动公告',
      visibleScope: 1,
    });

    const { modal } = await mountModal(AnnouncementPreview);
    modal.setData({ id: '8002' }).open();

    await vi.waitFor(() => {
      const tags = [
        ...document.querySelectorAll('[role="dialog"] .el-tag'),
      ].map((el) => el.textContent?.trim());
      expect(tags).toContain('系统通知');
      expect(tags).toContain('仅会员');
      expect(tags).toContain('已发布');
    });
  });
});
