import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage } from 'element-plus';
import { createPinia, setActivePinia } from 'pinia';
import {
  afterAll,
  beforeAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { parseSourceConfigText } from '../../dushan-frontend/apps/web-ele/src/views/member/profile-index/data';
import MemberProfileIndexDetail from '../../dushan-frontend/apps/web-ele/src/views/member/profile-index/modules/detail.vue';
import MemberProfileIndexForm from '../../dushan-frontend/apps/web-ele/src/views/member/profile-index/modules/form.vue';
import { useGridColumns as useSegmentGridColumns } from '../../dushan-frontend/apps/web-ele/src/views/member/segment/data';
import MemberSegmentForm from '../../dushan-frontend/apps/web-ele/src/views/member/segment/modules/form.vue';
import MemberSegmentMembersModal from '../../dushan-frontend/apps/web-ele/src/views/member/segment/modules/members-modal.vue';
import {
  createDefaultCondition,
  createEmptyRuleGroup,
  getSegmentFieldMeta,
  MAX_RULE_DEPTH,
  parseRuleExpressionToDraft,
  SEGMENT_FIELDS,
  validateAndBuildRuleExpression,
} from '../../dushan-frontend/apps/web-ele/src/views/member/segment/rule-schema';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';
import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, put } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));

vi.mock('#/api/request', () => ({ requestClient: { get, post, put } }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string) => {
      if (type === 'member_profile_index_category') {
        return [{ label: '基础属性', value: 'basic' }];
      }
      if (type === 'member_profile_index_data_type') {
        return [{ label: '数值', value: 'number' }];
      }
      return [
        { label: '启用', value: 1 },
        { label: '禁用', value: 0 },
      ];
    },
  }),
}));

beforeAll(() => setupI18n(createApp({})));

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue('9001');
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

describe('会员画像指标 JSON 配置解析与表单提交', () => {
  it('校验 JSON 来源配置：空串省略，仅接受 JSON 对象', () => {
    expect(parseSourceConfigText('')).toEqual({ value: undefined });
    expect(parseSourceConfigText('   ')).toEqual({ value: undefined });
    expect(parseSourceConfigText('{"column":"point"}')).toEqual({
      value: { column: 'point' },
    });
    expect(parseSourceConfigText('[1,2]').error).toContain('JSON 对象');
    expect(parseSourceConfigText('{bad json').error).toContain('JSON 格式');
  });

  it('编辑画像指标清空来源配置时显式传 sourceConfig: null', async () => {
    await initComponentAdapter();
    await initSetupVbenForm();
    get.mockResolvedValue({
      category: 'basic',
      code: 'member_point',
      createTime: '2026-12-01T00:00:00',
      dataType: 'number',
      description: '积分指标',
      id: '8001',
      name: '当前积分',
      sourceConfig: { column: 'point' },
      sourceType: 'table',
      status: 1,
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

    const [Modal, modal] = useVbenModal({
      connectedComponent: MemberProfileIndexForm,
    });
    const app = createApp({ render: () => h(Modal) });
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    modal.setData({ id: '8001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(capturedForms.length).toBeGreaterThan(0));

    await capturedForms[0]!.setFieldValue('sourceConfigText', '');
    await capturedForms[0]!.setFieldValue('description', '');
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/profile-index/update',
        expect.objectContaining({
          code: 'member_point',
          description: null,
          id: '8001',
          sourceConfig: null,
        }),
        { __session: signedInSession },
      ),
    );
  });
});

describe('会员分群动态规则树编辑器校验与序列化', () => {
  it('覆盖全部 17 个后端白名单字段并支持嵌套组往返序列化', () => {
    expect(SEGMENT_FIELDS.map((item) => item.field)).toEqual([
      'point',
      'experience',
      'sex',
      'status',
      'register_terminal',
      'level_id',
      'group_id',
      'area_id',
      'nickname',
      'mobile',
      'email',
      'username',
      'name',
      'birthday',
      'login_date',
      'create_time',
      'tag_ids',
    ]);

    const source = {
      conditions: [
        { field: 'point', operator: 'gte', value: 100 },
        { field: 'birthday', operator: 'lte', value: '2000-05-05' },
        { field: 'level_id', operator: 'in', value: ['4001', '4002'] },
        { field: 'email', operator: 'is_not_null', value: null },
      ],
      groups: [
        {
          conditions: [
            { field: 'nickname', operator: 'contains', value: 'VIP' },
            { field: 'tag_ids', operator: 'contains', value: '3001' },
          ],
          groups: [],
          logicalOperator: 'or' as const,
        },
      ],
      logicalOperator: 'and' as const,
    };

    const draft = parseRuleExpressionToDraft(source);
    const built = validateAndBuildRuleExpression(draft);
    expect(built.error).toBeUndefined();
    expect(built.value).toEqual(source);
  });

  it('生日条件拒绝时刻和无效日期，登录和创建时间仍按时刻处理', () => {
    expect(getSegmentFieldMeta('login_date').kind).toBe('datetime');
    expect(getSegmentFieldMeta('create_time').kind).toBe('datetime');
    const draft = createEmptyRuleGroup('and');
    const birthday = createDefaultCondition('birthday');
    draft.conditions.push(birthday);
    for (const value of [
      '2000-05-05T00:00:00',
      '2000-05-04T16:00:00Z',
      '2001-02-29',
    ]) {
      birthday.value = value;
      expect(validateAndBuildRuleExpression(draft).error).toContain('出生日期');
      expect(() =>
        parseRuleExpressionToDraft({
          conditions: [{ field: 'birthday', operator: 'eq', value }],
          groups: [],
          logicalOperator: 'and',
        }),
      ).toThrow('出生日期');
    }
  });

  it('拦截非法操作符、空集合、非法数字编号与超过 10 层的嵌套规则', () => {
    const emptyIn = createEmptyRuleGroup('and');
    emptyIn.conditions.push({
      field: 'point',
      operator: 'in',
      uid: 'c1',
      value: [],
    });
    expect(validateAndBuildRuleExpression(emptyIn).error).toContain('至少填写');

    const badId = createEmptyRuleGroup('and');
    badId.conditions.push({
      field: 'level_id',
      operator: 'eq',
      uid: 'c2',
      value: 'abc',
    });
    expect(validateAndBuildRuleExpression(badId).error).toContain('数字编号');

    const emptyContains = createEmptyRuleGroup('and');
    emptyContains.conditions.push({
      field: 'nickname',
      operator: 'contains',
      uid: 'c3',
      value: '',
    });
    expect(validateAndBuildRuleExpression(emptyContains).error).toContain(
      '不能为空',
    );

    const root = createEmptyRuleGroup('and');
    let cursor = root;
    for (let depth = 0; depth <= MAX_RULE_DEPTH; depth += 1) {
      const child = createEmptyRuleGroup('and');
      cursor.groups.push(child);
      cursor = child;
    }
    expect(validateAndBuildRuleExpression(root).error).toContain(
      String(MAX_RULE_DEPTH),
    );
  });

  it('挂载分群表单弹窗加载详情并提交规则树更新', async () => {
    await initComponentAdapter();
    await initSetupVbenForm();
    get.mockImplementation(async (url: string) => {
      if (url === '/member/segment/get') {
        return {
          createTime: '2026-12-01T00:00:00',
          description: '高净值分群',
          id: '9001',
          lastCalculateTime: null,
          name: '高积分客户',
          ruleExpression: {
            conditions: [
              { field: 'point', operator: 'gte', value: 500 },
              { field: 'birthday', operator: 'eq', value: '2000-05-05' },
            ],
            groups: [],
            logicalOperator: 'and',
          },
          status: 1,
          userCount: 12,
        };
      }
      if (url === '/member/level/simple-list') {
        return [{ icon: null, id: '4001', name: '黄金' }];
      }
      if (url === '/member/group/simple-list') {
        return [{ id: '2001', name: 'VIP' }];
      }
      if (url === '/member/tag/simple-list') {
        return [{ createTime: '2026-12-01T00:00:00', id: '3001', name: '活跃' }];
      }
      return [];
    });

    const pinia = createPinia();
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes([
      'member:level:query',
      'member:group:query',
      'member:tag:query',
      'member:segment:update',
    ]);
    const [Modal, modal] = useVbenModal({
      connectedComponent: MemberSegmentForm,
    });
    const app = createApp({ render: () => h(Modal) });
    app.use(pinia);
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    modal.setData({ id: '9001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        '/member/segment/get',
        expect.objectContaining({
          params: { id: '9001' },
          signal: expect.any(AbortSignal),
        }),
      ),
    );
    await nextTick();

    const description =
      document.querySelector<HTMLTextAreaElement>('textarea')!;
    const birthday = document.querySelector<HTMLInputElement>(
      '.el-date-editor--date input',
    )!;
    expect(birthday.value).toBe('2000-05-05');
    birthday.value = '2000-05-06';
    birthday.dispatchEvent(new Event('input', { bubbles: true }));
    birthday.dispatchEvent(new Event('change', { bubbles: true }));
    await nextTick();
    expect(description.value).toBe('高净值分群');
    description.value = '';
    description.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/segment/update',
        expect.objectContaining({
          description: null,
          id: '9001',
          name: '高积分客户',
          ruleExpression: {
            conditions: [
              { field: 'point', operator: 'gte', value: 500 },
              { field: 'birthday', operator: 'eq', value: '2000-05-06' },
            ],
            groups: [],
            logicalOperator: 'and',
          },
          status: 1,
        }),
        { __session: signedInSession },
      ),
    );
  });

  it('默认新建条件为有效字段和合法操作符', () => {
    const cond = createDefaultCondition('tag_ids');
    expect(cond.field).toBe('tag_ids');
    expect(cond.operator).toBe('contains');
  });

  it('分群列表固定操作列宽度足以容纳 4 个操作入口', () => {
    const columns = useSegmentGridColumns(async () => true)!;
    const operationCol = columns.find((col) => col.field === 'operation')!;
    expect(operationCol.fixed).toBe('right');
    expect(operationCol.minWidth).toBeGreaterThanOrEqual(290);
  });

  it('反序列化分群规则时拒绝未知字段与非法逻辑运算符，并带出分组路径', () => {
    expect(() => getSegmentFieldMeta('unknown_field')).toThrow('unknown_field');

    expect(() =>
      parseRuleExpressionToDraft({
        conditions: [{ field: 'unknown_field', operator: 'eq', value: 1 }],
        groups: [],
        logicalOperator: 'and',
      }),
    ).toThrow('unknown_field');

    expect(() =>
      parseRuleExpressionToDraft({
        conditions: [],
        groups: [
          {
            conditions: [],
            groups: [],
            logicalOperator: 'xor' as unknown as 'and',
          },
        ],
        logicalOperator: 'and',
      }),
    ).toThrow(/子规则组\[1\].*xor/);
  });

  it('画像指标与分群表单编辑加载失败时保持修改态并阻断误新增', async () => {
    await initComponentAdapter();
    await initSetupVbenForm();
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    get.mockRejectedValue(new Error('load failed'));

    const [ProfileModal, profileModal] = useVbenModal({
      connectedComponent: MemberProfileIndexForm,
    });
    const profileApp = createApp({ render: () => h(ProfileModal) });
    await setupI18n(profileApp);
    const profileHost = document.createElement('div');
    document.body.append(profileHost);
    profileApp.mount(profileHost);
    onTestFinished(() => {
      profileApp.unmount();
      profileHost.remove();
    });

    profileModal.setData({ id: '8001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
    await nextTick();

    expect(profileModal.state.confirmDisabled).toBe(true);
    expect(document.body.textContent).toContain('修改');
    await profileModal.onConfirm();
    expect(post).not.toHaveBeenCalled();
    expect(put).not.toHaveBeenCalled();

    const pinia = createPinia();
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes(['member:segment:update']);
    const [SegmentModal, segmentModal] = useVbenModal({
      connectedComponent: MemberSegmentForm,
    });
    const segmentApp = createApp({ render: () => h(SegmentModal) });
    segmentApp.use(pinia);
    await setupI18n(segmentApp);
    const segmentHost = document.createElement('div');
    document.body.append(segmentHost);
    segmentApp.mount(segmentHost);
    onTestFinished(() => {
      segmentApp.unmount();
      segmentHost.remove();
    });

    get.mockClear();
    errorSpy.mockClear();
    segmentModal.setData({ id: '9001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        '/member/segment/get',
        expect.objectContaining({
          params: { id: '9001' },
          signal: expect.any(AbortSignal),
        }),
      ),
    );
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('加载会员分群详情失败'),
    );
    expect(document.body.textContent).toContain('修改');
    expect(segmentModal.state.confirmDisabled).toBe(true);
    expect(errorSpy).toHaveBeenCalledWith(
      expect.stringContaining('加载会员分群详情失败'),
    );
    segmentModal.onConfirm();
    await nextTick();
    expect(post).not.toHaveBeenCalled();
    expect(put).not.toHaveBeenCalled();
  });

  it('画像指标详情与分群成员预览弹窗缺失目标编号时明确报错且不发请求', async () => {
    await initComponentAdapter();
    const errorSpy = vi.spyOn(ElMessage, 'error').mockImplementation(() => {
      return { close: () => {} } as ReturnType<typeof ElMessage.error>;
    });
    onTestFinished(() => errorSpy.mockRestore());

    const [DetailModal, detailModal] = useVbenModal({
      connectedComponent: MemberProfileIndexDetail,
    });
    const detailApp = createApp({ render: () => h(DetailModal) });
    await setupI18n(detailApp);
    const detailHost = document.createElement('div');
    document.body.append(detailHost);
    detailApp.mount(detailHost);
    onTestFinished(() => {
      detailApp.unmount();
      detailHost.remove();
    });

    detailModal.setData({}).open();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('缺少'));
    expect(get).not.toHaveBeenCalled();

    errorSpy.mockClear();
    const [MembersModal, membersModal] = useVbenModal({
      connectedComponent: MemberSegmentMembersModal,
    });
    const membersApp = createApp({ render: () => h(MembersModal) });
    await setupI18n(membersApp);
    const membersHost = document.createElement('div');
    document.body.append(membersHost);
    membersApp.mount(membersHost);
    onTestFinished(() => {
      membersApp.unmount();
      membersHost.remove();
    });

    membersModal.setData({ id: '   ' }).open();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(errorSpy).toHaveBeenCalledWith(expect.stringContaining('缺少'));
    expect(get).not.toHaveBeenCalled();
  });
});
