import type { VNode } from 'vue';

import { createApp, defineComponent, h, isVNode, nextTick, ref } from 'vue';

import { useAccessStore, useUserStore } from '@vben/stores';

import { ElLoading, ElMessage } from 'element-plus';
import { createPinia, setActivePinia } from 'pinia';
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
import { DictTag } from '../../dushan-frontend/apps/web-ele/src/components';
import { DICT_TYPE } from '../../dushan-frontend/apps/web-ele/src/constants/dict-types';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import MemberExperienceRecordDetail from '../../dushan-frontend/apps/web-ele/src/views/member/experience-record/modules/detail.vue';
import MemberLevelRecordDetail from '../../dushan-frontend/apps/web-ele/src/views/member/level-record/modules/detail.vue';
import { useDetailSchema as usePointRecordDetailSchema } from '../../dushan-frontend/apps/web-ele/src/views/member/point-record/data';
import MemberPointRecordDetail from '../../dushan-frontend/apps/web-ele/src/views/member/point-record/modules/detail.vue';
import MemberSegmentRuleGroupEditor from '../../dushan-frontend/apps/web-ele/src/views/member/segment/modules/rule-group-editor.vue';
import {
  useDetailSchema,
  useGridColumns as useMemberUserGridColumns,
} from '../../dushan-frontend/apps/web-ele/src/views/member/user/data';
import MemberUserPage from '../../dushan-frontend/apps/web-ele/src/views/member/user/index.vue';
import MemberUserBatchTagForm from '../../dushan-frontend/apps/web-ele/src/views/member/user/modules/batch-tag-form.vue';
import MemberUserDetail from '../../dushan-frontend/apps/web-ele/src/views/member/user/modules/detail.vue';
import MemberUserLevelForm from '../../dushan-frontend/apps/web-ele/src/views/member/user/modules/level-form.vue';
import MemberUserPointForm from '../../dushan-frontend/apps/web-ele/src/views/member/user/modules/point-form.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, gridClearCheckboxRow, gridQuery, post, put, sampleRow } =
  vi.hoisted(() => ({
    get: vi.fn(),
    gridClearCheckboxRow: vi.fn(),
    gridQuery: vi.fn(),
    post: vi.fn(),
    put: vi.fn(),
    sampleRow: {
      areaId: null,
      areaName: null,
      avatar: null,
      birthday: null,
      createTime: '2026-12-01T00:00:00',
      email: null,
      experience: 80,
      groupId: null,
      groupName: null,
      id: '1001',
      levelId: '4001',
      levelName: '白银会员',
      loginDate: null,
      loginIp: null,
      mark: null,
      mobile: '13800138000',
      name: '渡山',
      nickname: '渡山',
      point: 120,
      registerIp: null,
      registerTerminal: 20,
      sex: 1,
      status: 1,
      tagIds: [],
      tagNames: [],
      username: 'member_user',
    },
  }));

const getDictOptionsSpy = vi.hoisted(() =>
  vi.fn((type: string) => {
    if (type === 'terminal') {
      return [
        { label: '未知', value: 0 },
        { label: '微信小程序', value: 10 },
        { label: '微信公众号', value: 11 },
        { label: 'H5 网页', value: 20 },
        { label: '手机 App', value: 31 },
      ];
    }
    if (type === 'system_user_sex') {
      return [
        { label: '男', value: 1 },
        { label: '女', value: 2 },
      ];
    }
    return [
      { label: '启用', value: 1 },
      { label: '禁用', value: 0 },
    ];
  }),
);

vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));

const operator = {
  avatar: '',
  realName: '操作员',
  userId: 'op-point',
  username: 'operator',
};

vi.mock(
  '../../dushan-frontend/packages/@core/ui-kit/popup-ui/src/alert/AlertBuilder',
  async (importOriginal) => {
    const actual = await importOriginal<Record<string, unknown>>();
    return {
      ...actual,
      vbenConfirm: vi.fn(async () => {}),
    };
  },
);
vi.mock('@vben/icons', async (importOriginal) => {
  const actual =
    await importOriginal<
      typeof import('../../dushan-frontend/packages/icons/src/index')
    >();
  return {
    ...actual,
    IconifyIcon: defineComponent({
      name: 'StubIconifyIcon',
      props: { icon: { default: '', type: String } },
      setup(props) {
        return () => h('span', { 'data-icon': props.icon });
      },
    }),
  };
});
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    ensure: vi.fn(async () => {}),
    getDictData: () => undefined,
    getDictLabel: (_type: string, value: unknown) => String(value),
    getDictOptions: getDictOptionsSpy,
    status: 'ready',
    version: 1,
  }),
}));
let latestGridEvents:
  | undefined
  | {
      checkboxAll?: (params: { records: (typeof sampleRow)[] }) => void;
      checkboxChange?: (params: { records: (typeof sampleRow)[] }) => void;
    };
let latestGridColumns: Array<{ cellRender?: { props?: { change?: any } }; field?: string }> | undefined;

const activeRow = ref({ ...sampleRow });

vi.mock('#/adapter/vxe-table', async (importOriginal) => {
  const actual =
    await importOriginal<
      typeof import('../../dushan-frontend/apps/web-ele/src/adapter/vxe-table')
    >();
  return {
    ...actual,
    useVbenVxeGrid: (options?: {
      gridEvents?: typeof latestGridEvents;
      gridOptions?: { columns?: typeof latestGridColumns };
    }) => {
      latestGridEvents = options?.gridEvents;
      latestGridColumns = options?.gridOptions?.columns;
      const StubGrid = defineComponent({
        name: 'StubVxeGrid',
        setup(_props, { slots }) {
          return () =>
            h('div', { 'data-testid': 'member-user-grid' }, [
              h(
                'div',
                { 'data-testid': 'toolbar-tools' },
                slots['toolbar-tools']?.(),
              ),
              h(
                'div',
                { 'data-testid': 'row-tags' },
                slots.tags?.({ row: activeRow.value }),
              ),
              h(
                'div',
                { 'data-testid': 'row-actions' },
                slots.actions?.({ row: activeRow.value }),
              ),
            ]);
        },
      });
      return [
        StubGrid,
        {
          grid: { clearCheckboxRow: gridClearCheckboxRow },
          query: gridQuery,
        },
      ];
    },
  };
});

beforeEach(() => {
  vi.clearAllMocks();
  latestGridEvents = undefined;
  latestGridColumns = undefined;
  activeRow.value = { ...sampleRow, tagIds: [], tagNames: [] };
  post.mockResolvedValue(true);
  put.mockResolvedValue(true);
  get.mockImplementation(async (url: string) => {
    if (url === '/member/user/get') {
      return { ...sampleRow };
    }
    if (url === '/member/level/simple-list') {
      return [
        { icon: null, id: '4001', name: '白银会员' },
        { icon: null, id: '4002', name: '黄金会员' },
      ];
    }
    if (url === '/member/tag/simple-list') {
      return [
        { createTime: '2026-12-01T00:00:00', id: '3001', name: '体验会员' },
      ];
    }
    return [];
  });
});

afterAll(() => vi.dynamicImportSettled());

async function mountModal(component: any, onSuccess?: () => void) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({
    render: () => h(Modal, onSuccess ? { onSuccess } : undefined),
  });
  if (component === MemberUserPointForm) {
    const pinia = createPinia();
    app.use(pinia);
    useUserStore(pinia).setUserInfo(operator);
  }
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

function captureForms() {
  const forms: FormApi[] = [];
  const origSetValues = FormApi.prototype.setValues;
  const spy = vi
    .spyOn(FormApi.prototype, 'setValues')
    .mockImplementation(function (this: FormApi, ...args) {
      if (!forms.includes(this)) forms.push(this);
      return origSetValues.apply(this, args);
    });
  onTestFinished(() => spy.mockRestore());
  return forms;
}

describe('会员调等级弹窗（MemberUserLevelForm）', () => {
  it('加载会员详情后提交新等级与裁剪后的修改原因', async () => {
    const forms = captureForms();
    const onSuccess = vi.fn();
    const { modal } = await mountModal(MemberUserLevelForm, onSuccess);

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    expect(get).toHaveBeenCalledWith(
      '/member/user/get',
      expect.objectContaining({
        params: { id: '1001' },
        signal: expect.any(AbortSignal),
      }),
    );

    await forms[0]!.setFieldValue('levelId', '4002');
    await forms[0]!.setFieldValue('reason', '  运营升级  ');
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update-level',
        { id: '1001', levelId: '4002', reason: '运营升级' },
        { __session: signedInSession },
      ),
    );
    expect(onSuccess).toHaveBeenCalledTimes(1);
  });

  it('清空等级时显式提交 levelId: null 以取消会员等级', async () => {
    const forms = captureForms();
    const { modal } = await mountModal(MemberUserLevelForm);

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    await forms[0]!.setFieldValue('levelId', undefined);
    await forms[0]!.setFieldValue('reason', '取消等级');
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update-level',
        { id: '1001', levelId: null, reason: '取消等级' },
        { __session: signedInSession },
      ),
    );
  });

  it('修改原因为纯空白时阻止提交', async () => {
    const forms = captureForms();
    const { modal } = await mountModal(MemberUserLevelForm);

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    await forms[0]!.setFieldValue('levelId', '4002');
    await forms[0]!.setFieldValue('reason', '   ');
    await nextTick();
    await modal.onConfirm();

    expect(put).not.toHaveBeenCalled();
  });

  it('缺少会员编号或详情加载失败时明确报错、禁用确认且阻断提交', async () => {
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    const missing = await mountModal(MemberUserLevelForm);
    missing.modal.setData({}).open();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(missing.modal.state.confirmDisabled).toBe(true);
    expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('缺少'));
    expect(get).not.toHaveBeenCalledWith('/member/user/get', expect.anything());
    missing.modal.onConfirm();
    await nextTick();
    expect(put).not.toHaveBeenCalled();

    errorSpy.mockClear();
    get.mockRejectedValue(new Error('load user failed'));
    const failed = await mountModal(MemberUserLevelForm);
    failed.modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
    await nextTick();
    expect(failed.modal.state.confirmDisabled).toBe(true);
    await failed.modal.onConfirm();
    expect(put).not.toHaveBeenCalled();
  });
});

describe('批量打标弹窗与详情弹窗目标缺失快速失败', () => {
  it('批量打标弹窗缺少目标会员或列表为空时明确报错、禁用确认且禁止静默跳过', async () => {
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    for (const payload of [undefined, {}, { userIds: [] }, { userIds: ['  '] }]) {
      errorSpy.mockClear();
      post.mockClear();
      const { modal } = await mountModal(MemberUserBatchTagForm);
      modal.setData(payload).open();
      await vi.dynamicImportSettled();
      await nextTick();

      expect(modal.state.confirmDisabled).toBe(true);
      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('会员'));
      errorSpy.mockClear();
      await modal.onConfirm();
      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('会员'));
      expect(post).not.toHaveBeenCalled();
    }
  });

  it('会员详情与经验/等级/积分记录详情缺失目标编号时明确报错且不发请求', async () => {
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    const pinia = createPinia();
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes(['member:user:query']);

    const mountWithPinia = async (component: any) => {
      await initComponentAdapter();
      const [Modal, modal] = useVbenModal({ connectedComponent: component });
      const app = createApp({ render: () => h(Modal) });
      app.use(pinia);
      app.use(ElLoading);
      await setupI18n(app);
      const host = document.createElement('div');
      document.body.append(host);
      app.mount(host);
      onTestFinished(() => {
        app.unmount();
        host.remove();
      });
      return { modal };
    };

    for (const component of [
      MemberUserDetail,
      MemberExperienceRecordDetail,
      MemberLevelRecordDetail,
      MemberPointRecordDetail,
    ]) {
      errorSpy.mockClear();
      get.mockClear();
      const { modal } = await mountWithPinia(component);
      modal.setData({}).open();
      await vi.dynamicImportSettled();
      await nextTick();

      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('缺少'));
      expect(get).not.toHaveBeenCalled();
    }
  });
});

describe('会员调积分弹窗（MemberUserPointForm）', () => {
  it('输入正整数增加积分且不发送多余字段', async () => {
    const forms = captureForms();
    const onSuccess = vi.fn();
    const { modal } = await mountModal(MemberUserPointForm, onSuccess);

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    const loaded = await forms[0]!.getValues();
    expect(loaded.currentPoint).toBe('120');

    await forms[0]!.setFieldValue('changePoint', 50);
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update-point',
        {
          bizId: expect.stringMatching(/^adj-[0-9a-f]{32}$/),
          id: '1001',
          changePoint: 50,
        },
        { __session: signedInSession, errorMessageMode: 'form' },
      ),
    );
    expect(onSuccess).toHaveBeenCalledTimes(1);
  });

  it('输入负整数扣减积分', async () => {
    const forms = captureForms();
    const { modal } = await mountModal(MemberUserPointForm);

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    await forms[0]!.setFieldValue('changePoint', -30);
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update-point',
        {
          bizId: expect.stringMatching(/^adj-[0-9a-f]{32}$/),
          id: '1001',
          changePoint: -30,
        },
        { __session: signedInSession, errorMessageMode: 'form' },
      ),
    );
  });

  it('变动积分为 0 时表单校验拦截不提交', async () => {
    const forms = captureForms();
    const { modal } = await mountModal(MemberUserPointForm);

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    await forms[0]!.setFieldValue('changePoint', 0);
    await nextTick();
    await modal.onConfirm();

    expect(put).not.toHaveBeenCalled();
  });
});

describe('会员列表权限按钮显隐（MemberUser）', () => {
  async function mountUserPage(accessCodes: string[]) {
    await initComponentAdapter();
    await initSetupVbenForm();
    const pinia = createPinia();
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes(accessCodes);
    useUserStore(pinia).setUserInfo(operator);

    const app = createApp(MemberUserPage);
    app.use(pinia);
    app.use(ElLoading);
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

  it('仅有查询权限时隐藏编辑、批量打标以及调等级/调积分下拉菜单', async () => {
    const { host } = await mountUserPage(['member:user:query']);
    const toolbar = host.querySelector('[data-testid="toolbar-tools"]')!;
    const actions = host.querySelector('[data-testid="row-actions"]')!;

    expect(toolbar.textContent).not.toContain('批量打标');
    expect(actions.textContent).toContain('详情');
    expect(actions.textContent).not.toContain('修改');
    expect(actions.textContent).not.toContain('更多');
    expect(document.body.textContent).not.toContain('调等级');
    expect(document.body.textContent).not.toContain('调积分');
  });

  it('仅有 member:user:update-level 时仅显示调等级并可打开弹窗', async () => {
    const { host } = await mountUserPage([
      'member:user:query',
      'member:user:update-level',
    ]);
    const actions = host.querySelector('[data-testid="row-actions"]')!;

    expect(actions.textContent).toContain('更多');
    const moreButton = actions.querySelectorAll('button')[1];
    moreButton?.click();
    await nextTick();

    const menuItems = [...document.querySelectorAll('.el-dropdown-menu__item')];
    const labels = menuItems.map((el) => el.textContent?.trim());
    expect(labels).toEqual(['调等级']);

    (menuItems[0] as HTMLElement).click();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        '/member/user/get',
        expect.objectContaining({ params: { id: '1001' } }),
      ),
    );
  });

  it('仅有 member:user:update-point 时仅显示调积分并可打开弹窗', async () => {
    const { host } = await mountUserPage([
      'member:user:query',
      'member:user:update-point',
    ]);
    const actions = host.querySelector('[data-testid="row-actions"]')!;

    expect(actions.textContent).toContain('更多');
    const moreButton = actions.querySelectorAll('button')[1];
    moreButton?.click();
    await nextTick();

    const menuItems = [...document.querySelectorAll('.el-dropdown-menu__item')];
    const labels = menuItems.map((el) => el.textContent?.trim());
    expect(labels).toEqual(['调积分']);

    (menuItems[0] as HTMLElement).click();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        '/member/user/get',
        expect.objectContaining({ params: { id: '1001' } }),
      ),
    );
  });

  it('具备全部会员操作权限时同时显示批量打标、详情、编辑、调等级与调积分', async () => {
    const { host } = await mountUserPage([
      'member:user:query',
      'member:user:update',
      'member:user:update-level',
      'member:user:update-point',
      'member:tag:update',
    ]);
    const toolbar = host.querySelector('[data-testid="toolbar-tools"]')!;
    const actions = host.querySelector('[data-testid="row-actions"]')!;

    expect(toolbar.textContent).toContain('批量打标');
    expect(actions.textContent).toContain('详情');
    expect(actions.textContent).toContain('修改');
    expect(actions.textContent).toContain('更多');

    const buttons = [...actions.querySelectorAll('button')];
    const moreButton = buttons.find((btn) => btn.textContent?.includes('更多'));
    moreButton?.click();
    await nextTick();

    const menuItems = [...document.querySelectorAll('.el-dropdown-menu__item')];
    const labels = menuItems.map((el) => el.textContent?.trim());
    expect(labels).toEqual(['调等级', '调积分']);
  });

  it('批量打标提交成功后清空表格勾选状态并禁用批量打标按钮', async () => {
    const forms = captureForms();
    const { host } = await mountUserPage([
      'member:user:query',
      'member:tag:update',
    ]);
    const toolbar = host.querySelector('[data-testid="toolbar-tools"]')!;
    const getBatchButton = () =>
      [...toolbar.querySelectorAll('button')].find((btn) =>
        btn.textContent?.includes('批量打标'),
      )!;

    expect(getBatchButton().disabled).toBe(true);

    latestGridEvents?.checkboxChange?.({ records: [sampleRow] });
    await nextTick();
    expect(getBatchButton().disabled).toBe(false);

    getBatchButton().click();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));

    await forms[0]!.setFieldValue('tagIds', ['3001']);
    await nextTick();

    const confirmButton = [
      ...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button'),
    ].find((btn) => btn.textContent?.includes('确认'));
    expect(confirmButton).toBeTruthy();
    confirmButton!.click();

    await vi.waitFor(() =>
      expect(post).toHaveBeenCalledExactlyOnceWith(
        '/member/tag/update-user-tag',
        { action: 'add', tagIds: ['3001'], userIds: ['1001'] },
        { __session: signedInSession },
      ),
    );
    await vi.waitFor(() => expect(gridQuery).toHaveBeenCalledTimes(1));
    expect(gridClearCheckboxRow).toHaveBeenCalledTimes(1);
    expect(getBatchButton().disabled).toBe(true);
  });

  it('会员标签列单行展示、超出 2 个折叠为 +N 且禁用表格自带溢出提示', async () => {
    activeRow.value = {
      ...sampleRow,
      tagIds: ['3001', '3002', '3003'],
      tagNames: ['体验会员', '桌面端测试', '超长测试标签名称'],
    };
    const { host } = await mountUserPage(['member:user:query']);
    const tagsCell = host.querySelector('[data-testid="row-tags"]')!;
    const container = tagsCell.querySelector('div')!;
    const tagElements = [...tagsCell.querySelectorAll('.el-tag')];
    const tags = tagElements.map((el) => el.textContent?.trim());

    expect(container.className).toContain('flex-nowrap');
    expect(container.className).not.toContain('flex-wrap');
    expect(tags).toEqual(['体验会员', '桌面端测试', '+1']);

    for (const tagEl of tagElements.slice(0, 2)) {
      expect(tagEl.classList.contains('overflow-hidden')).toBe(true);
      expect(tagEl.classList.contains('min-w-0')).toBe(true);
      expect(
        tagEl.classList.contains(String.raw`[&_.el-tag\_\_content]:min-w-0`),
      ).toBe(true);
      expect(
        tagEl.classList.contains(String.raw`[&_.el-tag\_\_content]:truncate`),
      ).toBe(true);
      expect(tagEl.className).not.toContain('[&_.el-tag__content]');
    }
    expect(tagElements[2]?.classList.contains('shrink-0')).toBe(true);

    const columns = useMemberUserGridColumns(async () => true)!;
    const tagColumn = columns.find((col) => col.field === 'tagNames')!;
    expect(tagColumn.showOverflow).toBe(false);
  });

  it('会员列表切换状态仅发送 id 与 status，不携带其他资料或标签字段', async () => {
    await mountUserPage(['member:user:query', 'member:user:update']);
    const statusCol = latestGridColumns?.find((col) => col.field === 'status');
    expect(statusCol?.cellRender?.props?.change).toBeTypeOf('function');

    const ok = await statusCol!.cellRender!.props!.change(0, {
      ...sampleRow,
      nickname: '不应回放的昵称',
      tagIds: ['3001'],
    });
    expect(ok).toBe(true);
    expect(put).toHaveBeenCalledExactlyOnceWith(
      '/member/user/update',
      { id: '1001', status: 0 },
      { __session: signedInSession },
    );
  });
});

describe('积分记录详情长业务编码断行（MemberPointRecordDetail）', () => {
  it('复用公共描述列表固定标签列宽与长值换行，不再做页面级就地修补', async () => {
    const detailSchema = usePointRecordDetailSchema();
    const bizIdItem = detailSchema.find((item) => item.field === 'bizId')!;
    expect(bizIdItem.contentStyle).toBeUndefined();

    const { modal } = await mountModal(MemberPointRecordDetail);
    const longBizId = 'admin:10100000010001:8e304bb182534889aed2f7b0ea418f79';
    modal
      .setData({
        action: 2,
        bizId: longBizId,
        bizType: 2,
        createTime: '2026-12-11T02:16:48',
        description: '管理员修改 -10 积分',
        expireTime: null,
        id: '786416095166500864',
        nickname: '后台示例会员',
        point: -10,
        remainingPoint: 0,
        title: '管理员修改',
        totalPoint: 20,
        userId: '10400000040002',
      })
      .open();
    await vi.dynamicImportSettled();
    await nextTick();

    const dialog = document.querySelector('[role="dialog"]')!;
    const wrapper = dialog.querySelector('table')?.parentElement as
      | HTMLElement
      | null;
    expect(wrapper).toBeTruthy();
    expect(wrapper!.classList.contains('mx-4')).toBe(false);
    expect(wrapper!.className).toBe('min-w-0');
    expect(wrapper!.classList.contains('w-full')).toBe(false);

    const table = dialog.querySelector('table')!;
    expect(table.classList.contains('table-fixed')).toBe(true);
    expect(table.rows[0].cells[0].classList.contains('py-2.5')).toBe(true);
    const labelCols = [
      ...table.querySelectorAll('colgroup col:nth-child(odd)'),
    ] as HTMLElement[];
    expect(labelCols.map((col) => col.style.width)).toEqual(['120px', '120px']);

    const bizIdCell = [...dialog.querySelectorAll('td')].find(
      (el) => el.textContent?.trim() === longBizId,
    ) as HTMLElement | undefined;
    expect(bizIdCell).toBeTruthy();
    expect(bizIdCell!.classList.contains('wrap-anywhere')).toBe(true);
  });
});

describe('终端显示与分群选项改用 terminal 字典', () => {
  it('会员详情 schema 使用 DictTag(DICT_TYPE.TERMINAL) 渲染终端并正确处理 0 与 null', () => {
    const schema = useDetailSchema();
    const item = schema.find((entry) => entry.field === 'registerTerminal')!;
    expect(item).toBeDefined();

    const renderedH5 = (
      item.content as (data: Record<string, unknown>) => unknown
    )({ registerTerminal: 20 });
    expect(isVNode(renderedH5)).toBe(true);
    expect((renderedH5 as VNode).type).toBe(DictTag);
    expect((renderedH5 as VNode).props).toEqual({
      type: DICT_TYPE.TERMINAL,
      value: 20,
    });

    const renderedUnknown = (
      item.content as (data: Record<string, unknown>) => unknown
    )({ registerTerminal: 0 });
    expect(isVNode(renderedUnknown)).toBe(true);
    expect((renderedUnknown as VNode).type).toBe(DictTag);
    expect((renderedUnknown as VNode).props).toEqual({
      type: DICT_TYPE.TERMINAL,
      value: 0,
    });

    const renderedNull = (
      item.content as (data: Record<string, unknown>) => unknown
    )({ registerTerminal: null });
    expect(renderedNull).toBe('-');
  });

  it('分群规则编辑器从 dictionary.getDictOptions(DICT_TYPE.TERMINAL, "number") 读取终端选项', async () => {
    const group = ref({
      conditions: [
        {
          field: 'register_terminal',
          operator: 'eq' as const,
          uid: 'cond-1',
          value: 20,
        },
      ],
      groups: [],
      logicalOperator: 'and' as const,
      uid: 'group-1',
    });

    const app = createApp({
      render: () =>
        h(MemberSegmentRuleGroupEditor, {
          group: group.value,
          'onUpdate:group': (next: typeof group.value) => {
            group.value = next;
          },
          references: { groups: [], levels: [], tags: [] },
        }),
    });
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    expect(getDictOptionsSpy).toHaveBeenCalledWith(
      DICT_TYPE.TERMINAL,
      'number',
    );
  });
});
