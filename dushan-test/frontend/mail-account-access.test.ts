import { createApp, h, nextTick } from 'vue';

import { useAccessStore, useUserStore } from '@vben/stores';

import { createPinia } from 'pinia';
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm, useVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import { useGridFormSchema as useMailLogGridFormSchema } from '#/views/system/mail/log/data';
import MailLogPage from '#/views/system/mail/log/index.vue';
import { useFormSchema as useNoticeFormSchema } from '#/views/system/notification/notice/data';

import { globalShareState } from '../../dushan-frontend/packages/effects/common-ui/src/index';

const getSimpleMailAccountListMock = vi.hoisted(() =>
  vi.fn(async () => [{ id: '101', mail: 'ops@example.com' }]),
);

vi.mock('#/api/request', async () => {
  const { RequestClient } = await import('@vben/request');
  const requestClient = new RequestClient({
    adapter: async (config) => ({
      config,
      data: { items: [], total: 0 },
      headers: {},
      status: 200,
      statusText: 'OK',
    }),
  });
  requestClient.addResponseInterceptor({
    fulfilled: (response) => response.data,
  });
  return { requestClient };
});
vi.mock('#/api/system/dept', () => ({
  getSimpleDeptList: vi.fn(async () => []),
}));
vi.mock('#/api/system/mail/account', () => ({
  getSimpleMailAccountList: getSimpleMailAccountListMock,
}));
vi.mock('#/api/system/sms/template', () => ({
  getSimpleSmsTemplateList: vi.fn(async () => []),
}));
vi.mock('#/services/user-select/ports', () => ({
  createMemberSelectPorts: () => ({}),
  createUserSelectPorts: () => ({}),
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string) => {
      if (type === 'system_notification_channel') {
        return [
          { label: '站内信', value: 'INTERNAL' },
          { label: '短信', value: 'SMS' },
          { label: '邮件', value: 'MAIL' },
        ];
      }
      return [{ label: '默认', value: 1 }];
    },
  }),
}));

const cleanups: Array<() => void> = [];

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
  getSimpleMailAccountListMock.mockClear();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

function createAuthPinia(roles: string[], codes: string[]) {
  const pinia = createPinia();
  const userStore = useUserStore(pinia);
  const accessStore = useAccessStore(pinia);
  userStore.setUserRoles(roles);
  accessStore.setAccessCodes(codes);
  return pinia;
}

function collectSchemas(
  roles: string[],
  codes: string[],
  factory: () => ReturnType<typeof useNoticeFormSchema>,
) {
  let schemas: ReturnType<typeof useNoticeFormSchema> = [];
  const app = createApp({
    setup() {
      schemas = factory();
      return () => h('div');
    },
  });
  app.use(createAuthPinia(roles, codes));
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return schemas;
}

async function mountMailLogPage(roles: string[], codes: string[]) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const app = createApp(MailLogPage);
  app.use(createAuthPinia(roles, codes));
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();
  await vi.waitFor(() => {
    expect(host.querySelector('input[placeholder="请输入模板编码"]')).toBeTruthy();
  });
  return host;
}

async function mountNoticeForm(roles: string[], codes: string[]) {
  await initComponentAdapter();
  globalShareState.setComponents({
    ...globalShareState.getComponents(),
    RichTextarea: {
      props: ['modelValue'],
      render(this: { modelValue?: string }) {
        return h('textarea', { value: this.modelValue ?? '' });
      },
    },
  });
  await initSetupVbenForm();
  let api!: ReturnType<typeof useVbenForm>[1];
  const app = createApp({
    setup() {
      const [Form, formApi] = useVbenForm({
        schema: useNoticeFormSchema(),
        showDefaultActions: false,
      });
      api = formApi;
      return () => h(Form);
    },
  });
  app.use(createAuthPinia(roles, codes));
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();
  await vi.waitFor(() => {
    expect(host.querySelector('input[placeholder="请输入发布人"]')).toBeTruthy();
  });
  return { api, host };
}

function getFormLabels(host: HTMLElement) {
  return [...host.querySelectorAll('label')]
    .map((el) => el.textContent?.trim())
    .filter(Boolean);
}

describe('邮件账号筛选与通知公告邮件渠道权限收口', () => {
  it.each([
    {
      codes: ['system:mail:log:query', 'system:notification:create'],
      label: '无超管角色且无邮件账号查询权限',
      roles: ['member'],
    },
    {
      codes: ['system:mail:account:query'],
      label: '仅有查询权限但无超管角色',
      roles: ['member'],
    },
    {
      codes: ['system:mail:log:query'],
      label: '仅有超管角色但缺少查询权限',
      roles: ['super_admin'],
    },
  ])(
    '非超管或缺少查询权限时（$label）邮件日志页不渲染账号筛选且不请求邮件账号列表',
    async ({ roles, codes }) => {
      const schemas = collectSchemas(roles, codes, useMailLogGridFormSchema);
      expect(schemas.some((item) => item.fieldName === 'accountId')).toBe(false);

      const host = await mountMailLogPage(roles, codes);
      expect(getFormLabels(host)).not.toContain('邮箱账号');
      expect(getSimpleMailAccountListMock).not.toHaveBeenCalled();
    },
  );

  it('超管且具备邮件账号查询权限时邮件日志页显示账号筛选并可加载邮件账号', async () => {
    const roles = ['super_admin'];
    const codes = ['system:mail:account:query', 'system:mail:log:query'];
    const schemas = collectSchemas(roles, codes, useMailLogGridFormSchema);
    expect(schemas.some((item) => item.fieldName === 'accountId')).toBe(true);

    const host = await mountMailLogPage(roles, codes);
    expect(getFormLabels(host)).toContain('邮箱账号');
    await vi.waitFor(() => {
      expect(getSimpleMailAccountListMock).toHaveBeenCalled();
    });
  });

  it.each([
    {
      codes: ['system:notification:create'],
      label: '普通角色只有创建公告权限',
      roles: ['member'],
    },
    {
      codes: ['system:mail:account:query'],
      label: '仅有查询权限无超管角色',
      roles: ['member'],
    },
    {
      codes: ['system:notification:create'],
      label: '仅有超管角色缺少邮件账号查询权限',
      roles: ['super_admin'],
    },
  ])(
    '非超管或缺少查询权限时（$label）通知公告表单不提供邮件渠道且不渲染邮箱账号下拉',
    async ({ roles, codes }) => {
      const schemas = collectSchemas(roles, codes, useNoticeFormSchema);
      const channelSchema = schemas.find(
        (item) => item.fieldName === 'channels',
      );
      expect(channelSchema).toBeTruthy();
      const propsFn = channelSchema!.componentProps as () => {
        options: Array<{ label: string; value: string }>;
      };
      const optionValues = propsFn().options.map((option) => option.value);
      expect(optionValues).toEqual(['INTERNAL', 'SMS']);
      expect(optionValues).not.toContain('MAIL');
      expect(schemas.some((item) => item.fieldName === 'mailAccountId')).toBe(
        false,
      );

      const { host } = await mountNoticeForm(roles, codes);
      expect(getFormLabels(host)).not.toContain('邮箱账号');
      expect(getSimpleMailAccountListMock).not.toHaveBeenCalled();
    },
  );

  it('超管且具备邮件账号查询权限时通知公告表单提供邮件渠道并渲染邮箱账号下拉', async () => {
    const roles = ['super_admin'];
    const codes = ['system:mail:account:query', 'system:notification:create'];
    const schemas = collectSchemas(roles, codes, useNoticeFormSchema);
    const channelSchema = schemas.find((item) => item.fieldName === 'channels');
    const propsFn = channelSchema!.componentProps as () => {
      options: Array<{ label: string; value: string }>;
    };
    expect(propsFn().options.map((option) => option.value)).toEqual([
      'INTERNAL',
      'SMS',
      'MAIL',
    ]);
    expect(schemas.some((item) => item.fieldName === 'mailAccountId')).toBe(
      true,
    );

    const { api, host } = await mountNoticeForm(roles, codes);
    expect(getFormLabels(host)).toContain('邮箱账号');
    await api.setValues({
      channels: ['MAIL'],
      content: '<p>正文</p>',
      mailAccountId: '',
      publisher: '超管',
      status: 1,
      title: '测试邮件通知',
      type: 1,
      userType: 1,
    });
    await nextTick();
    await vi.waitFor(async () => {
      const invalidResult = await api.validate();
      expect(invalidResult.valid).toBe(false);
      expect(invalidResult.errors?.mailAccountId).toBe('请选择邮箱账号');
    });
    await vi.waitFor(() => {
      expect(getSimpleMailAccountListMock).toHaveBeenCalled();
    });
  });
});
