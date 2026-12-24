import type { VNode } from 'vue';

import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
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
import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import MemberGroupForm from '../../dushan-frontend/apps/web-ele/src/views/member/group/modules/form.vue';
import MemberLevelForm from '../../dushan-frontend/apps/web-ele/src/views/member/level/modules/form.vue';
import MemberSignInConfigForm from '../../dushan-frontend/apps/web-ele/src/views/member/sign-in-config/modules/form.vue';
import MemberTagForm from '../../dushan-frontend/apps/web-ele/src/views/member/tag/modules/form.vue';
import MemberUserForm from '../../dushan-frontend/apps/web-ele/src/views/member/user/modules/form.vue';
import { IP_RESOURCE_NOT_INITIALIZED_CODE } from '../../dushan-frontend/apps/web-ele/src/views/system/area/data';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
const renderers = vi.hoisted(
  () =>
    new Map<
      string,
      { renderTableDefault: (options: any, params: any) => VNode }
    >(),
);

vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
vi.mock('@vben/plugins/vxe-table', () => ({
  setupVbenVxeTable: ({ configVxeTable }: any) =>
    configVxeTable({
      renderer: {
        add: (name: string, renderer: any) => renderers.set(name, renderer),
      },
      setConfig: () => {},
    }),
  useVbenVxeGrid: vi.fn(),
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string) =>
      type === 'system_user_sex'
        ? [
            { label: '男', value: 1 },
            { label: '女', value: 2 },
          ]
        : [
            { label: '启用', value: 1 },
            { label: '禁用', value: 0 },
          ],
  }),
}));

await import('../../dushan-frontend/apps/web-ele/src/adapter/vxe-table');

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('10001');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

async function mountModal(component: any) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({ render: () => h(Modal) });
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  return { modal };
}

describe('会员核心表单弹窗交互', () => {
  it('编辑会员清空可选字段时显式提交 null，并正确转换 areaId 为整数', async () => {
    const detail = {
      areaId: 110_100,
      areaName: '北京 北京市',
      avatar: null,
      birthday: null,
      createTime: '2026-12-01T00:00:00',
      email: 'member@example.com',
      experience: 100,
      groupId: '2001',
      groupName: 'VIP',
      id: '1001',
      levelId: null,
      levelName: null,
      loginDate: null,
      loginIp: null,
      mark: '老备注',
      mobile: '13800138000',
      name: '渡山',
      nickname: '渡山',
      point: 50,
      registerIp: null,
      registerTerminal: 20,
      sex: 1,
      status: 1,
      tagIds: ['3001'],
      tagNames: ['活跃'],
      username: 'dushan',
    };
    get.mockImplementation(async (url: string) => {
      if (url === '/member/user/get') return detail;
      if (url === '/system/area/tree') {
        return [{ children: [{ id: '110100', name: '北京市' }], id: '110000', name: '北京' }];
      }
      if (url === '/member/group/simple-list') {
        return [{ id: '2001', name: 'VIP' }];
      }
      if (url === '/member/tag/simple-list') {
        return [{ createTime: '2026-12-01T00:00:00', id: '3001', name: '活跃' }];
      }
      return [];
    });

    const capturedForms: FormApi[] = [];
    const origSetValues = FormApi.prototype.setValues;
    const spy = vi
      .spyOn(FormApi.prototype, 'setValues')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origSetValues.apply(this, args);
      });
    onTestFinished(() => spy.mockRestore());

    const { modal } = await mountModal(MemberUserForm);
    modal.setData({ id: detail.id }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await capturedForms[0]!.setFieldValue('areaId', '110000');
    await capturedForms[0]!.setFieldValue('mobile', '');
    await capturedForms[0]!.setFieldValue('email', '');
    await capturedForms[0]!.setFieldValue('mark', '');
    await capturedForms[0]!.setFieldValue('sex', undefined);
    await capturedForms[0]!.setFieldValue('groupId', undefined);
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update',
        {
          areaId: 110_000,
          email: null,
          groupId: null,
          id: '1001',
          mark: null,
          mobile: null,
          sex: null,
        },
        { __session: signedInSession },
      ),
    );
  });

  it('会员分组新建不传 id，编辑清空备注时显式提交 null', async () => {
    const capturedForms: FormApi[] = [];
    const origSetValues = FormApi.prototype.setValues;
    const origValidate = FormApi.prototype.validate;
    const setSpy = vi
      .spyOn(FormApi.prototype, 'setValues')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origSetValues.apply(this, args);
      });
    const valSpy = vi
      .spyOn(FormApi.prototype, 'validate')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origValidate.apply(this, args);
      });
    onTestFinished(() => {
      setSpy.mockRestore();
      valSpy.mockRestore();
    });

    get.mockResolvedValue({
      createTime: '2026-12-01T00:00:00',
      id: '2001',
      name: '核心分组',
      remark: '旧备注',
      status: 1,
    });

    const { modal } = await mountModal(MemberGroupForm);
    modal.setData({ id: '2001' }).open();
    await vi.dynamicImportSettled();

    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await capturedForms[0]!.setFieldValue('remark', '');
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/group/update',
        { id: '2001', name: '核心分组', remark: null, status: 1 },
        { __session: signedInSession },
      ),
    );
  });

  it('签到规则奖励积分与经验同时为 0 时阻止提交', async () => {
    const capturedForms: FormApi[] = [];
    const origValidate = FormApi.prototype.validate;
    const valSpy = vi
      .spyOn(FormApi.prototype, 'validate')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origValidate.apply(this, args);
      });
    const warningSpy = vi.spyOn(ElMessage, 'warning').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.warning>;
    });
    onTestFinished(() => {
      valSpy.mockRestore();
      warningSpy.mockRestore();
    });

    const { modal } = await mountModal(MemberSignInConfigForm);
    modal.setData(null).open();
    await vi.dynamicImportSettled();

    // 首次触发校验以捕获表单实例（此时必填字段 day 为空，不会提交）。
    modal.onConfirm();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await vi.waitFor(() => expect(valSpy).toHaveBeenCalledTimes(1));

    await capturedForms[0]!.setValues({
      day: 1,
      experience: 0,
      point: 0,
      status: 1,
    });
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() =>
      expect(warningSpy).toHaveBeenCalledWith('签到奖励积分和经验不能同时为 0'),
    );
    expect(post).not.toHaveBeenCalled();

    await capturedForms[0]!.setValues({
      day: 1,
      experience: 10,
      point: 0,
      status: 1,
    });
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(post).toHaveBeenCalledExactlyOnceWith(
        '/member/sign-in/config/create',
        { day: 1, experience: 10, point: 0, status: 1 },
        { __session: signedInSession },
      ),
    );
  });

  it('仅修改会员昵称时不回放未改动标签与状态，显式清空标签才提交空数组，无改动不提交', async () => {
    const detail = {
      areaId: 110_100,
      areaName: '北京 北京市',
      avatar: null,
      birthday: null,
      createTime: '2026-12-01T00:00:00',
      email: 'member@example.com',
      experience: 100,
      groupId: '2001',
      groupName: 'VIP',
      id: '1001',
      levelId: null,
      levelName: null,
      loginDate: null,
      loginIp: null,
      mark: '老备注',
      mobile: '13800138000',
      name: '渡山',
      nickname: '渡山',
      point: 50,
      registerIp: null,
      registerTerminal: 20,
      sex: 1,
      status: 1,
      tagIds: ['3001'],
      tagNames: ['活跃'],
      username: 'dushan',
    };
    get.mockImplementation(async (url: string) => {
      if (url === '/member/user/get') return detail;
      if (url === '/system/area/tree') {
        return [
          {
            children: [{ id: '110100', name: '北京市' }],
            id: '110000',
            name: '北京',
          },
        ];
      }
      if (url === '/member/group/simple-list') {
        return [{ id: '2001', name: 'VIP' }];
      }
      if (url === '/member/tag/simple-list') {
        return [
          { createTime: '2026-12-01T00:00:00', id: '3001', name: '活跃' },
        ];
      }
      return [];
    });

    const capturedForms: FormApi[] = [];
    const origSetValues = FormApi.prototype.setValues;
    const setSpy = vi
      .spyOn(FormApi.prototype, 'setValues')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origSetValues.apply(this, args);
      });
    const infoSpy = vi.spyOn(ElMessage, 'info').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.info>;
    });
    onTestFinished(() => {
      setSpy.mockRestore();
      infoSpy.mockRestore();
    });

    // 1. 未修改任何字段确认不发 PUT
    const first = await mountModal(MemberUserForm);
    first.modal.setData({ id: detail.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await nextTick();
    first.modal.onConfirm();
    await vi.waitFor(() =>
      expect(infoSpy).toHaveBeenCalledWith('未修改任何内容'),
    );
    expect(put).not.toHaveBeenCalled();

    // 2. 仅改昵称：仅提交 id 与 nickname，不回放 tagIds / status / areaId 等未改动字段
    capturedForms.length = 0;
    const second = await mountModal(MemberUserForm);
    second.modal.setData({ id: detail.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await capturedForms[0]!.setFieldValue('nickname', '新昵称');
    await nextTick();
    second.modal.onConfirm();
    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update',
        { id: '1001', nickname: '新昵称' },
        { __session: signedInSession },
      ),
    );

    // 3. 显式清空标签才提交 tagIds: []
    put.mockClear();
    capturedForms.length = 0;
    const third = await mountModal(MemberUserForm);
    third.modal.setData({ id: detail.id }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await capturedForms[0]!.setFieldValue('tagIds', []);
    await nextTick();
    third.modal.onConfirm();
    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update',
        { id: '1001', tagIds: [] },
        { __session: signedInSession },
      ),
    );
  });

  it('会员表单标签未就绪或非数组时直接报错阻断，不兜底提交空数组', async () => {
    const detail = {
      areaId: null,
      areaName: null,
      avatar: null,
      birthday: null,
      createTime: '2026-12-01T00:00:00',
      email: null,
      experience: 0,
      groupId: null,
      groupName: null,
      id: '1001',
      levelId: null,
      levelName: null,
      loginDate: null,
      loginIp: null,
      mark: null,
      mobile: '13800138000',
      name: null,
      nickname: '渡山',
      point: 0,
      registerIp: null,
      registerTerminal: 20,
      sex: 1,
      status: 1,
      tagIds: ['3001'],
      tagNames: ['活跃'],
      username: 'dushan',
    };
    get.mockImplementation(async (url: string) => {
      if (url === '/member/user/get') return detail;
      return [];
    });

    const capturedForms: FormApi[] = [];
    const origSetValues = FormApi.prototype.setValues;
    const setSpy = vi
      .spyOn(FormApi.prototype, 'setValues')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origSetValues.apply(this, args);
      });
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => {
      setSpy.mockRestore();
      errorSpy.mockRestore();
    });

    const { modal } = await mountModal(MemberUserForm);
    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));

    await capturedForms[0]!.setFieldValue('tagIds', undefined);
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('标签')),
    );
    expect(put).not.toHaveBeenCalled();
  });

  it('会员表单缺少目标编号或详情加载失败时禁用确认并阻断提交', async () => {
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    const missing = await mountModal(MemberUserForm);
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
    const failed = await mountModal(MemberUserForm);
    failed.modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
    await nextTick();
    expect(failed.modal.state.confirmDisabled).toBe(true);
    await failed.modal.onConfirm();
    expect(put).not.toHaveBeenCalled();
  });

  it('地区服务未初始化时提示所在地不可用且编辑其他字段不清空原地区', async () => {
    const detail = {
      areaId: 110_100,
      areaName: '北京 北京市',
      avatar: null,
      birthday: null,
      createTime: '2026-12-01T00:00:00',
      email: null,
      experience: 0,
      groupId: null,
      groupName: null,
      id: '1001',
      levelId: null,
      levelName: null,
      loginDate: null,
      loginIp: null,
      mark: null,
      mobile: '13800138000',
      name: null,
      nickname: '渡山',
      point: 0,
      registerIp: null,
      registerTerminal: 20,
      sex: 1,
      status: 1,
      tagIds: ['3001'],
      tagNames: ['活跃'],
      username: 'dushan',
    };
    get.mockImplementation(async (url: string) => {
      if (url === '/member/user/get') return detail;
      if (url === '/system/area/tree') {
        throw new BusinessError(
          {
            code: IP_RESOURCE_NOT_INITIALIZED_CODE,
            data: null,
            error: null,
            message: '地区与 IP 查询未启用',
          },
          {},
        );
      }
      return [];
    });

    const capturedForms: FormApi[] = [];
    const origSetValues = FormApi.prototype.setValues;
    const setSpy = vi
      .spyOn(FormApi.prototype, 'setValues')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!capturedForms.includes(this)) capturedForms.push(this);
        return origSetValues.apply(this, args);
      });
    onTestFinished(() => setSpy.mockRestore());

    const { modal } = await mountModal(MemberUserForm);
    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('地区数据暂不可用'),
    );
    expect(document.body.textContent).toContain('北京 北京市');

    await capturedForms[0]!.setFieldValue('nickname', '保留地区改昵称');
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/user/update',
        { id: '1001', nickname: '保留地区改昵称' },
        { __session: signedInSession },
      ),
    );
  });

  it('分组、等级、签到规则与标签弹窗在编辑加载失败或缺失编号时保持修改态并禁止回落新增', async () => {
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    const modalCases = [
      ['MemberGroupForm', MemberGroupForm],
      ['MemberLevelForm', MemberLevelForm],
      ['MemberSignInConfigForm', MemberSignInConfigForm],
      ['MemberTagForm', MemberTagForm],
    ] as const;

    for (const [, Component] of modalCases) {
      get.mockReset();
      post.mockClear();
      put.mockClear();
      errorSpy.mockClear();
      get.mockRejectedValue(new Error('detail load failed'));

      const failed = await mountModal(Component);
      failed.modal.setData({ id: '9001' }).open();
      await vi.dynamicImportSettled();
      await vi.waitFor(() => expect(get).toHaveBeenCalled());
      await nextTick();

      expect(failed.modal.state.confirmDisabled).toBe(true);
      expect(document.body.textContent).toContain('修改');
      await failed.modal.onConfirm();
      expect(post).not.toHaveBeenCalled();
      expect(put).not.toHaveBeenCalled();

      get.mockReset();
      post.mockClear();
      put.mockClear();
      errorSpy.mockClear();

      const missingId = await mountModal(Component);
      missingId.modal.setData({}).open();
      await vi.dynamicImportSettled();
      await nextTick();

      expect(missingId.modal.state.confirmDisabled).toBe(true);
      expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('缺少'));
      expect(get).not.toHaveBeenCalled();
      await missingId.modal.onConfirm();
      expect(post).not.toHaveBeenCalled();
      expect(put).not.toHaveBeenCalled();
    }
  });
});

describe('会员列表 CellSwitch 权限与状态回调接线', () => {
  const cases = [
    [
      'member/user',
      'member:user:update',
      () => import('../../dushan-frontend/apps/web-ele/src/views/member/user/data'),
    ],
    [
      'member/group',
      'member:group:update',
      () => import('../../dushan-frontend/apps/web-ele/src/views/member/group/data'),
    ],
    [
      'member/level',
      'member:level:update',
      () => import('../../dushan-frontend/apps/web-ele/src/views/member/level/data'),
    ],
    [
      'member/sign-in-config',
      'member:sign-in-config:update',
      () =>
        import(
          '../../dushan-frontend/apps/web-ele/src/views/member/sign-in-config/data'
        ),
    ],
    [
      'member/profile-index',
      'member:profile-index:update',
      () =>
        import(
          '../../dushan-frontend/apps/web-ele/src/views/member/profile-index/data'
        ),
    ],
    [
      'member/segment',
      'member:segment:update',
      () =>
        import('../../dushan-frontend/apps/web-ele/src/views/member/segment/data'),
    ],
  ] as const;

  for (const [name, authCode, loader] of cases) {
    it(`${name} 的状态开关声明真实修改权限并回传行数据`, async () => {
      const mod = await loader();
      const change = vi.fn(async () => true);
      const columns = mod.useGridColumns(change);
      const column = columns!.find((item) => item.field === 'status')!;
      const row = { id: '1001', status: 1 };
      const vnode = renderers
        .get('CellSwitch')!
        .renderTableDefault(column.cellRender, { column, row });
      expect(vnode.props!.auth).toEqual([authCode]);
      await expect(vnode.props!.change(0)).resolves.toBe(true);
      expect(change).toHaveBeenCalledExactlyOnceWith(0, row);
    });
  }
});
