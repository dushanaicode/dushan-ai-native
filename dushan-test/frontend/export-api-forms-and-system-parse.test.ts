import { createApp, h, nextTick } from 'vue';

import { ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import { afterAll, beforeAll, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { getExportDataSourceConfigFields } from '#/api/infra/data-source-config';
import { getExportJobFields } from '#/api/infra/job';
import { getExportMqFields, getRegisteredConsumers } from '#/api/infra/mq';
import { getAnnouncementPage } from '#/api/system/announcement';
import { getAreaTree } from '#/api/system/area';
import { getExportDictDataFields } from '#/api/system/dict/data';
import { getExportDictTypeFields } from '#/api/system/dict/type';
import { getLoginLogPage } from '#/api/system/logger/loginlog';
import { getOperateLogPage } from '#/api/system/logger/operatelog';
import {
  getMailAccountPage,
  getSimpleMailAccountList,
} from '#/api/system/mail/account';
import { getMailLogPage } from '#/api/system/mail/log';
import {
  getMailTemplatePage,
  getSimpleMailTemplateList,
} from '#/api/system/mail/template';
import { getMenuList, getMenuSimpleList } from '#/api/system/menu';
import { getOAuth2ClientPage } from '#/api/system/oauth2/client';
import { getAccessTokenPage } from '#/api/system/oauth2/token';
import { getExportPostFields } from '#/api/system/post';
import { getRolePage, getSimpleRoleList } from '#/api/system/role';
import {
  getSimpleSmsChannelList,
  getSmsChannelPage,
} from '#/api/system/sms/channel';
import { getSmsLogPage } from '#/api/system/sms/log';
import {
  getSimpleSmsTemplateList,
  getSmsTemplatePage,
} from '#/api/system/sms/template';
import { getSocialClientPage } from '#/api/system/social/client';
import { getSocialUserPage } from '#/api/system/social/user';
import { getSimpleUserList, getUserPage } from '#/api/system/user';
import TableAction from '#/components/table-action/table-action.vue';
import { setupI18n } from '#/locales';
import { extractNotificationSummary } from '#/services/notifications/summary';
import { validateFormRules } from '#/views/infra/build/export';
import InfraConfigTypeForm from '#/views/infra/config/modules/type-form.vue';
import InfraDataSourceConfigForm from '#/views/infra/dataSourceConfig/modules/form.vue';
import { checkApiDocsAvailable } from '#/views/infra/docs/availability';
import { formatJobLogDuration } from '#/views/infra/job-log/data';
import InfraJobForm from '#/views/infra/job/modules/form.vue';
import InfraMqForm from '#/views/infra/mq/modules/form.vue';
import SystemAnnouncementForm from '#/views/system/announcement/modules/form.vue';
import SystemDeptForm from '#/views/system/dept/modules/form.vue';
import SystemDictDataForm from '#/views/system/dict/modules/data-form.vue';
import SystemDictTypeForm from '#/views/system/dict/modules/type-form.vue';
import SystemMailAccountForm from '#/views/system/mail/account/modules/form.vue';
import SystemMailTemplateForm from '#/views/system/mail/template/modules/form.vue';
import { menuKindLabel } from '#/views/system/menu/data';
import SystemOAuth2ClientForm from '#/views/system/oauth2/client/modules/form.vue';
import SystemPostForm from '#/views/system/post/modules/form.vue';
import SystemSmsChannelForm from '#/views/system/sms/channel/modules/form.vue';
import SystemSmsTemplateForm from '#/views/system/sms/template/modules/form.vue';
import SystemSmsTemplateSendForm from '#/views/system/sms/template/modules/send-form.vue';
import SystemSocialClientForm from '#/views/system/social/client/modules/form.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const httpMocks = vi.hoisted(() => ({
  del: vi.fn(),
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    delete: httpMocks.del,
    get: httpMocks.get,
    post: httpMocks.post,
    put: httpMocks.put,
  },
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictLabel: (_type: string, value: unknown) => String(value),
    getDictOptions: () => [
      { label: '系统', value: 'system' },
      { label: '开启', value: 1 },
      { label: '关闭', value: 0 },
    ],
  }),
}));

beforeAll(() => setupI18n(createApp(() => null)));

beforeEach(() => {
  httpMocks.get.mockReset();
  httpMocks.post.mockReset();
  httpMocks.put.mockReset();
  httpMocks.del.mockReset();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

describe('系统分页/列表 API 严格入口解码', () => {
  it('全部系统分页接口在响应缺少 items 或 total 时拒绝而不是返回空页', async () => {
    const pageCalls: Array<() => Promise<unknown>> = [
      () => getAnnouncementPage({ page: 1, pageSize: 10 }),
      () => getLoginLogPage({ page: 1, pageSize: 10 }),
      () => getOperateLogPage({ page: 1, pageSize: 10 }),
      () => getMailAccountPage({ page: 1, pageSize: 10 }),
      () => getMailLogPage({ page: 1, pageSize: 10 }),
      () => getMailTemplatePage({ page: 1, pageSize: 10 }),
      () => getOAuth2ClientPage({ page: 1, pageSize: 10 }),
      () => getAccessTokenPage({ page: 1, pageSize: 10 }),
      () => getRolePage({ page: 1, pageSize: 10 }),
      () => getSmsChannelPage({ page: 1, pageSize: 10 }),
      () => getSmsLogPage({ page: 1, pageSize: 10 }),
      () => getSmsTemplatePage({ page: 1, pageSize: 10 }),
      () => getSocialClientPage({ page: 1, pageSize: 10 }),
      () => getSocialUserPage({ page: 1, pageSize: 10 }),
      () => getUserPage({ page: 1, pageSize: 10 }),
    ];

    for (const call of pageCalls) {
      httpMocks.get.mockResolvedValueOnce({ list: [], total: 0 });
      await expect(call()).rejects.toThrow();

      httpMocks.get.mockResolvedValueOnce({ items: [], total: 0 });
      await expect(call()).resolves.toEqual({ items: [], total: 0 });
    }
  });

  it('全部系统列表接口在响应不是数组时直接报错', async () => {
    const listCalls: Array<() => Promise<unknown>> = [
      () => getAreaTree(),
      () => getExportDataSourceConfigFields(),
      () => getExportDictDataFields(),
      () => getExportDictTypeFields(),
      () => getExportJobFields(),
      () => getExportMqFields(),
      () => getExportPostFields(),
      () => getRegisteredConsumers(),
      () => getSimpleMailAccountList(),
      () => getSimpleMailTemplateList(),
      () => getMenuList(),
      () => getMenuSimpleList(),
      () => getSimpleRoleList(),
      () => getSimpleSmsChannelList(),
      () => getSimpleSmsTemplateList(),
      () => getSimpleUserList(),
    ];

    for (const call of listCalls) {
      httpMocks.get.mockResolvedValueOnce({ items: [] });
      await expect(call()).rejects.toThrow();

      httpMocks.get.mockResolvedValueOnce([]);
      await expect(call()).resolves.toEqual([]);
    }
  });
});

describe('编辑详情不完整或加载失败时锁死提交', () => {
  async function mountFormModal(component: any) {
    await initComponentAdapter();
    await initSetupVbenForm();
    const [Modal, modal] = useVbenModal({ connectedComponent: component });
    const app = createApp({ render: () => h(Modal) });
    app.use(createPinia());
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

  it('配置类型编辑缺少所属模块时拒绝就绪且零写操作', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    httpMocks.get.mockResolvedValueOnce({
      code: 'demo.cfg',
      id: '301',
      module: '',
      name: '示例配置',
      status: 1,
    });

    const { modal } = await mountFormModal(InfraConfigTypeForm);
    modal.setData({ id: '301' }).open();

    await vi.waitFor(() => expect(httpMocks.get).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(true), {
      timeout: 5000,
    });

    await modal.onConfirm();
    expect(httpMocks.post).not.toHaveBeenCalled();
    expect(httpMocks.put).not.toHaveBeenCalled();
  });

  it('OAuth2 客户端编辑详情缺少 scopes 数组时禁写且不覆盖为空集合', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    httpMocks.get.mockResolvedValueOnce({
      accessTokenValiditySeconds: 1800,
      authorizedGrantTypes: ['authorization_code'],
      clientId: 'client-1',
      id: '401',
      logo: 'https://example.com/logo.png',
      name: 'Client 1',
      redirectUris: ['https://example.com/cb'],
      refreshTokenValiditySeconds: 3600,
      status: 1,
    });

    const { modal } = await mountFormModal(SystemOAuth2ClientForm);
    modal.setData({ id: '401' }).open();

    await vi.waitFor(() => expect(httpMocks.get).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(true), {
      timeout: 5000,
    });

    await modal.onConfirm();
    expect(httpMocks.post).not.toHaveBeenCalled();
    expect(httpMocks.put).not.toHaveBeenCalled();
  });

  it.each([
    { component: SystemMailAccountForm, label: '邮箱账号', payload: null },
    { component: SystemSmsChannelForm, label: '短信渠道', payload: null },
    { component: SystemMailAccountForm, label: '邮箱账号空对象', payload: {} },
    { component: SystemSmsChannelForm, label: '短信渠道空对象', payload: {} },
    { component: InfraDataSourceConfigForm, label: '数据源空对象', payload: {} },
    { component: InfraJobForm, label: '定时任务空对象', payload: {} },
    { component: SystemAnnouncementForm, label: '公告空对象', payload: {} },
    { component: SystemDeptForm, label: '部门空对象', payload: {} },
    { component: SystemDictDataForm, label: '字典数据空对象', payload: {} },
    { component: SystemDictTypeForm, label: '字典类型空对象', payload: {} },
    { component: SystemMailTemplateForm, label: '邮件模板空对象', payload: {} },
    { component: SystemPostForm, label: '岗位空对象', payload: {} },
    { component: SystemSmsTemplateForm, label: '短信模板空对象', payload: {} },
    { component: SystemSocialClientForm, label: '社交客户端空对象', payload: {} },
  ])(
    '$label 编辑接口返回 null 或缺键空对象时保持禁提交且零写操作',
    async ({ component, payload }) => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as never);
      onTestFinished(() => errorSpy.mockRestore());

      httpMocks.get.mockImplementation(async (url: string) =>
        url.includes('/get?') ? payload : [],
      );

      const { modal } = await mountFormModal(component);
      modal.setData({ id: '501' }).open();

      await vi.waitFor(
        () =>
          expect(
            httpMocks.get.mock.calls.some(([url]) =>
              String(url).includes('/get?'),
            ),
          ).toBe(true),
        { timeout: 5000 },
      );
      await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled(), {
        timeout: 5000,
      });
      expect(modal.state.confirmDisabled).toBe(true);

      await modal.onConfirm();
      expect(httpMocks.post).not.toHaveBeenCalled();
      expect(httpMocks.put).not.toHaveBeenCalled();
    },
  );

  it('MQ 编辑接口返回缺键空对象时保持禁提交且零写操作', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    httpMocks.get.mockImplementation(async (url: string) =>
      url.startsWith('/infra/mq/consumers') ? [] : {},
    );

    const { modal } = await mountFormModal(InfraMqForm);
    modal.setData({ id: '502' }).open();

    await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled(), {
      timeout: 5000,
    });
    expect(modal.state.confirmDisabled).toBe(true);

    await modal.onConfirm();
    expect(httpMocks.post).not.toHaveBeenCalled();
    expect(httpMocks.put).not.toHaveBeenCalled();
  });

  it('表单确认期间 getValues 抛出异常时弹窗仍会正常解锁', async () => {
    const validateSpy = vi
      .spyOn(FormApi.prototype, 'validate')
      .mockResolvedValue({ errors: {}, valid: true });
    const getValuesSpy = vi
      .spyOn(FormApi.prototype, 'getValues')
      .mockRejectedValueOnce(new Error('读取表单值异常'))
      .mockRejectedValueOnce(new Error('读取短信试发表单值异常'));
    onTestFinished(() => {
      validateSpy.mockRestore();
      getValuesSpy.mockRestore();
    });

    const { modal: mailModal } = await mountFormModal(SystemMailAccountForm);
    mailModal.setData(null).open();
    await nextTick();
    await expect(
      (
        mailModal as unknown as { api: { onConfirm: () => Promise<void> } }
      ).api.onConfirm(),
    ).rejects.toThrow('读取表单值异常');
    expect(mailModal.state.submitting).toBe(false);

    httpMocks.get.mockResolvedValueOnce({
      apiTemplateId: 'tpl_1',
      channelId: '10',
      code: 'sms_code_1',
      content: '验证码 {code}',
      id: '601',
      name: '验证码',
      params: [],
      status: 1,
      type: 1,
    });
    const { modal: smsSendModal } = await mountFormModal(
      SystemSmsTemplateSendForm,
    );
    smsSendModal.setData({ id: '601' }).open();
    await vi.waitFor(
      () => expect(smsSendModal.state.confirmDisabled).toBe(false),
      { timeout: 5000 },
    );
    await expect(
      (
        smsSendModal as unknown as { api: { onConfirm: () => Promise<void> } }
      ).api.onConfirm(),
    ).rejects.toThrow('读取短信试发表单值异常');
    expect(smsSendModal.state.submitting).toBe(false);
  });
});

describe('基础设施与组件边界快速失败', () => {
  it('文档探测拒绝旧版 swagger 字段并区分网络错误与显式未开放', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch');
    onTestFinished(() => fetchSpy.mockRestore());

    fetchSpy.mockResolvedValueOnce(
      new Response(JSON.stringify({ swagger: '2.0' }), {
        headers: { 'content-type': 'application/json' },
        status: 200,
      }),
    );
    await expect(checkApiDocsAvailable()).rejects.toThrow(/swagger/i);

    fetchSpy.mockRejectedValueOnce(new TypeError('network down'));
    await expect(checkApiDocsAvailable()).rejects.toThrow('network down');

    fetchSpy.mockResolvedValueOnce(new Response('Not Found', { status: 404 }));
    await expect(checkApiDocsAvailable()).resolves.toBe(false);
  });

  it('任务日志耗时区分未完成、真实 0 毫秒与已结束缺耗时错误', () => {
    expect(formatJobLogDuration({ duration: 0, endTime: '2026-12-13' })).toBe(
      '0 ms',
    );
    expect(formatJobLogDuration({ duration: null, endTime: undefined })).toBe(
      '未完成',
    );
    expect(() =>
      formatJobLogDuration({ duration: undefined, endTime: '2026-12-13' }),
    ).toThrow();
  });

  it('封闭菜单类型枚举遇到未知值直接抛错', async () => {
    await setupI18n(createApp(() => null));
    expect(menuKindLabel('page')).toBe('菜单');
    expect(() => menuKindLabel('unknown' as never)).toThrow();
  });

  it('表单构建器导出校验拦截缺失 API 路径与字典类型', () => {
    const errors = validateFormRules([
      { field: 'f1', props: {}, title: '接口下拉', type: 'NativeApiSelect' },
      { field: 'f2', props: {}, title: '字典下拉', type: 'NativeDictSelect' },
    ]);
    expect(errors).toHaveLength(2);
    expect(errors[0]).toContain('API 路径');
    expect(errors[1]).toContain('字典类型');
  });

  it('TableAction 非确认动作缺失 onClick 时触发错误而非静默无响应', async () => {
    const onError = vi.fn();
    const app = createApp({
      render: () =>
        h(TableAction, {
          actions: [{ label: '损坏动作' }],
          onError,
        }),
    });
    app.use(createPinia());
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    const button = host.querySelector<HTMLButtonElement>('button');
    expect(button).not.toBeNull();
    button!.click();
    await vi.waitFor(() => expect(onError).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
  });

  it('通知摘要提取正常输出正文并在 DOM 缺正文时报错', () => {
    expect(extractNotificationSummary('<p>第一段</p><p>第二段</p>')).toBe(
      '第一段 第二段',
    );

    const parseSpy = vi
      .spyOn(DOMParser.prototype, 'parseFromString')
      .mockReturnValueOnce({ body: null } as unknown as Document);
    onTestFinished(() => parseSpy.mockRestore());

    expect(() => extractNotificationSummary('<p>正文</p>')).toThrow(
      /缺少正文节点/,
    );
  });
});
