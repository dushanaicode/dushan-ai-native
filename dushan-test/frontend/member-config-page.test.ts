import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';
import { ElLoading } from 'element-plus';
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
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import {
  configRespToFormValues,
  formValuesToConfigSaveReq,
  MEMBER_POINT_EXPIRE_TYPE,
  requiresExpireValue,
  useFormSchema,
} from '../../dushan-frontend/apps/web-ele/src/views/member/config/data';
import MemberConfigPage from '../../dushan-frontend/apps/web-ele/src/views/member/config/index.vue';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
let activeCodes = ['member:config:save'];

vi.mock('#/api/request', () => ({ requestClient: { get, put } }));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '永不过期', value: 0 },
      { label: '固定天数', value: 1 },
      { label: '固定月数', value: 2 },
      { label: '年底清零', value: 3 },
    ],
  }),
}));

beforeEach(() => {
  vi.clearAllMocks();
  activeCodes = ['member:config:save'];
  put.mockResolvedValue(true);
});

afterAll(() => vi.dynamicImportSettled());

describe('会员积分配置单记录表单转换逻辑', () => {
  it('正确进行分与元互转并在永不过期/年底清零时归零过期数值', () => {
    const formValues = configRespToFormValues({
      id: '10400000020001',
      deletionRetentionDays: 180,
      pointExpireType: MEMBER_POINT_EXPIRE_TYPE.FIXED_DAYS,
      pointExpireValue: 90,
      pointTradeDeductEnable: true,
      pointTradeDeductMaxPrice: 1550,
      pointTradeDeductUnitPrice: 125,
      pointTradeGivePoint: 2,
    });
    expect(formValues).toEqual({
      deletionRetentionDays: 180,
      pointExpireType: 1,
      pointExpireValue: 90,
      pointTradeDeductEnable: true,
      pointTradeDeductMaxPriceYuan: 15.5,
      pointTradeDeductUnitPriceYuan: 1.25,
      pointTradeGivePoint: 2,
    });

    expect(formValuesToConfigSaveReq(formValues)).toEqual({
      deletionRetentionDays: 180,
      pointExpireType: 1,
      pointExpireValue: 90,
      pointTradeDeductEnable: true,
      pointTradeDeductMaxPrice: 1550,
      pointTradeDeductUnitPrice: 125,
      pointTradeGivePoint: 2,
    });

    expect(
      formValuesToConfigSaveReq({
        ...formValues,
        pointExpireType: MEMBER_POINT_EXPIRE_TYPE.END_OF_YEAR,
        pointExpireValue: 90,
      }),
    ).toMatchObject({
      pointExpireType: 3,
      pointExpireValue: 0,
    });
    expect(requiresExpireValue(MEMBER_POINT_EXPIRE_TYPE.NEVER)).toBe(false);
    expect(requiresExpireValue(MEMBER_POINT_EXPIRE_TYPE.FIXED_MONTHS)).toBe(
      true,
    );
  });
});

describe('会员积分配置页面交互与只读权限控制', () => {
  async function mountConfigPage(
    docSite = '',
    defaultLocale: 'en-US' | 'zh-CN' = 'zh-CN',
  ) {
    vi.stubEnv('VITE_DOC_ALERT_ENABLED', 'true');
    vi.stubEnv('VITE_DEEP_DIVE_SITE_URL', '');
    vi.stubEnv('VITE_DOC_SITE_URL', docSite);
    onTestFinished(() => vi.unstubAllEnvs());
    await initComponentAdapter();
    await initSetupVbenForm();
    const pinia = createPinia();
    setActivePinia(pinia);
    useAccessStore(pinia).setAccessCodes(activeCodes);
    const app = createApp({ render: () => h(MemberConfigPage) });
    app.use(pinia);
    app.use(ElLoading);
    await setupI18n(app, { defaultLocale });
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    return { host };
  }

  it.each([
    ['zh-CN', 'zh-hans', '查看保留期参考'],
    ['en-US', 'en', 'View retention guide'],
  ] as const)(
    '按 %s 显示保留期参考并保留文档站子路径',
    async (locale, path, label) => {
      get.mockResolvedValue({
        id: null,
        deletionRetentionDays: 180,
        pointExpireType: 0,
        pointExpireValue: 0,
        pointTradeDeductEnable: false,
        pointTradeDeductMaxPrice: 0,
        pointTradeDeductUnitPrice: 0,
        pointTradeGivePoint: 0,
      });
      const { host } = await mountConfigPage(
        'https://docs.example.org/base',
        locale,
      );
      await vi.dynamicImportSettled();
      const guide = host.querySelector<HTMLAnchorElement>('a');
      expect(guide?.textContent).toBe(label);
      expect(guide?.href).toContain(
        `https://docs.example.org/base/${path}/dushan-ai-native/guide/deployment/data-retention?utm_source=dushan-ai-native`,
      );
      expect(guide?.target).toBe('_blank');
      expect(guide?.rel).toBe('noopener noreferrer');
    },
  );

  it('更改保留天数只提交天数及其原值，低于 180 天时禁止保存', async () => {
    get.mockResolvedValue({
      id: '10400000020001',
      deletionRetentionDays: 180,
      pointExpireType: 0,
      pointExpireValue: 0,
      pointTradeDeductEnable: true,
      pointTradeDeductMaxPrice: 500,
      pointTradeDeductUnitPrice: 10,
      pointTradeGivePoint: 1,
    });

    const { host } = await mountConfigPage();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(get).toHaveBeenCalledWith(
        '/member/config/get',
        expect.objectContaining({ signal: expect.any(AbortSignal) }),
      ),
    );
    await nextTick();

    const saveBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('保存配置'),
    );
    expect(saveBtn).toBeTruthy();
    const days = host.querySelector<HTMLInputElement>(
      'input[placeholder="请输入保留天数"]',
    )!;
    const changeDays = async (value: string) => {
      days.value = value;
      days.dispatchEvent(new Event('input'));
      days.dispatchEvent(new Event('change'));
      await nextTick();
    };
    await changeDays('179');
    saveBtn!.click();
    await vi.waitFor(() =>
      expect(host.textContent).toContain('至少 180 天的整数'),
    );
    expect(put).not.toHaveBeenCalled();
    await changeDays('200');
    saveBtn!.click();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/config/save',
        {
          deletionRetentionDays: 200,
          original: { deletionRetentionDays: 180 },
        },
        { __session: signedInSession },
      ),
    );
  });

  it('无 member:config:save 权限时进入只读态并隐藏保存按钮', async () => {
    activeCodes = ['member:config:query'];
    get.mockResolvedValue({
      id: null,
      deletionRetentionDays: 180,
      pointExpireType: 0,
      pointExpireValue: 0,
      pointTradeDeductEnable: false,
      pointTradeDeductMaxPrice: 0,
      pointTradeDeductUnitPrice: 0,
      pointTradeGivePoint: 0,
    });

    const { host } = await mountConfigPage();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
    await nextTick();

    expect(host.textContent).toContain(
      '当前账号仅有查看权限，表单处于只读状态',
    );
    expect(host.textContent).toContain('保留期从注销完成时算起');
    expect(host.querySelector('a')).toBeNull();
    const saveBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('保存配置'),
    );
    expect(saveBtn).toBeUndefined();
  });

  it('表单标签宽度足以单行容纳“单积分抵扣金额（元）”标签', async () => {
    get.mockResolvedValue({
      id: '10400000020001',
      deletionRetentionDays: 180,
      pointExpireType: 0,
      pointExpireValue: 0,
      pointTradeDeductEnable: false,
      pointTradeDeductMaxPrice: 0,
      pointTradeDeductUnitPrice: 0,
      pointTradeGivePoint: 0,
    });

    const { host } = await mountConfigPage();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(get).toHaveBeenCalled());
    await nextTick();

    const unitPriceLabel = [...host.querySelectorAll('label')].find((el) =>
      el.textContent?.includes('单积分抵扣金额（元）'),
    );
    expect(unitPriceLabel).toBeTruthy();
    expect(
      Number.parseInt(unitPriceLabel!.style.width, 10),
    ).toBeGreaterThanOrEqual(185);
  });

  it('表单校验规则不注入默认值，防止未加载完成时构造完整覆盖载荷', () => {
    const schema = useFormSchema(false);
    for (const fieldName of [
      'pointTradeDeductEnable',
      'pointTradeDeductUnitPriceYuan',
      'pointTradeDeductMaxPriceYuan',
      'pointTradeGivePoint',
      'pointExpireType',
    ]) {
      const item = schema.find((entry) => entry.fieldName === fieldName);
      expect(item).toBeDefined();
      const parsed = (
        item!.rules as { safeParse: (v: unknown) => { success: boolean } }
      ).safeParse(undefined);
      expect(parsed.success).toBe(false);
    }
  });

  it('读取配置失败时禁用保存、显示重试入口且禁止提交覆盖，重试成功后恢复可保存', async () => {
    get
      .mockRejectedValueOnce(new Error('network error'))
      .mockResolvedValueOnce({
        id: '10400000020001',
        deletionRetentionDays: 180,
        pointExpireType: 1,
        pointExpireValue: 30,
        pointTradeDeductEnable: true,
        pointTradeDeductMaxPrice: 800,
        pointTradeDeductUnitPrice: 20,
        pointTradeGivePoint: 3,
      });

    const { host } = await mountConfigPage();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(host.textContent).toContain('读取会员积分配置失败'),
    );

    const saveBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('保存配置'),
    ) as HTMLButtonElement | undefined;
    expect(saveBtn).toBeTruthy();
    expect(saveBtn!.disabled).toBe(true);
    saveBtn!.click();
    await nextTick();
    expect(put).not.toHaveBeenCalled();

    const retryBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('重试'),
    ) as HTMLButtonElement | undefined;
    expect(retryBtn).toBeTruthy();
    retryBtn!.click();

    await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(saveBtn!.disabled).toBe(false));

    saveBtn!.click();
    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/config/save',
        {
          original: {},
        },
        { __session: signedInSession },
      ),
    );
  });

  it('服务端明确返回未配置（id 为 null）时展示初始化提示并允许保存初始化', async () => {
    get.mockResolvedValue({
      id: null,
      deletionRetentionDays: 180,
      pointExpireType: 0,
      pointExpireValue: 0,
      pointTradeDeductEnable: false,
      pointTradeDeductMaxPrice: 0,
      pointTradeDeductUnitPrice: 0,
      pointTradeGivePoint: 0,
    });

    const { host } = await mountConfigPage();
    await vi.dynamicImportSettled();
    await vi.waitFor(() =>
      expect(host.textContent).toContain('尚未初始化会员积分配置'),
    );

    const saveBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('保存配置'),
    ) as HTMLButtonElement | undefined;
    expect(saveBtn).toBeTruthy();
    expect(saveBtn!.disabled).toBe(false);
    saveBtn!.click();

    await vi.waitFor(() =>
      expect(put).toHaveBeenCalledExactlyOnceWith(
        '/member/config/save',
        {
          original: {},
        },
        { __session: signedInSession },
      ),
    );
  });

  it('已加载固定天数配置后在刷新与保存期间过期数值与其余控件同步禁用，恢复就绪后解除禁用', async () => {
    const fixedDaysConfig = {
      id: '10400000020001',
      deletionRetentionDays: 180,
      pointExpireType: MEMBER_POINT_EXPIRE_TYPE.FIXED_DAYS,
      pointExpireValue: 30,
      pointTradeDeductEnable: true,
      pointTradeDeductMaxPrice: 500,
      pointTradeDeductUnitPrice: 10,
      pointTradeGivePoint: 2,
    };

    let resolveRefresh!: (value: typeof fixedDaysConfig) => void;
    const refreshDeferred = new Promise<typeof fixedDaysConfig>((resolve) => {
      resolveRefresh = resolve;
    });

    let resolveSave!: (value: boolean) => void;
    const saveDeferred = new Promise<boolean>((resolve) => {
      resolveSave = resolve;
    });

    get
      .mockResolvedValueOnce(fixedDaysConfig)
      .mockReturnValueOnce(refreshDeferred)
      .mockResolvedValueOnce(fixedDaysConfig);
    put.mockReturnValueOnce(saveDeferred);

    const { host } = await mountConfigPage();
    await vi.dynamicImportSettled();

    const getInputs = () => ({
      expireInput: host.querySelector<HTMLInputElement>(
        'input[placeholder*="有效天数"]',
      ),
      giveInput: host.querySelector<HTMLInputElement>(
        'input[placeholder*="消费 1 元"]',
      ),
    });

    await vi.waitFor(() => {
      const { expireInput, giveInput } = getInputs();
      expect(giveInput).toBeTruthy();
      expect(expireInput).toBeTruthy();
      expect(giveInput!.disabled).toBe(false);
      expect(expireInput!.disabled).toBe(false);
    });

    const refreshBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('刷新'),
    ) as HTMLButtonElement | undefined;
    expect(refreshBtn).toBeTruthy();
    refreshBtn!.click();
    await nextTick();

    // 刷新挂起期间（loading），所有输入框包括过期数值均须禁用
    await vi.waitFor(() => {
      const { expireInput, giveInput } = getInputs();
      expect(giveInput!.disabled).toBe(true);
      expect(expireInput!.disabled).toBe(true);
    });

    resolveRefresh(fixedDaysConfig);
    await vi.waitFor(() => {
      const { expireInput, giveInput } = getInputs();
      expect(giveInput!.disabled).toBe(false);
      expect(expireInput!.disabled).toBe(false);
    });

    const saveBtn = [...host.querySelectorAll('button')].find((btn) =>
      btn.textContent?.includes('保存配置'),
    ) as HTMLButtonElement | undefined;
    expect(saveBtn).toBeTruthy();
    saveBtn!.click();

    await vi.waitFor(() => expect(put).toHaveBeenCalledTimes(1));
    await nextTick();

    // 保存挂起期间（saving），所有输入框包括过期数值均须禁用
    await vi.waitFor(() => {
      const { expireInput, giveInput } = getInputs();
      expect(giveInput!.disabled).toBe(true);
      expect(expireInput!.disabled).toBe(true);
    });

    resolveSave(true);
    await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(3));
    await vi.waitFor(() => {
      const { expireInput, giveInput } = getInputs();
      expect(giveInput!.disabled).toBe(false);
      expect(expireInput!.disabled).toBe(false);
    });
  });
});
