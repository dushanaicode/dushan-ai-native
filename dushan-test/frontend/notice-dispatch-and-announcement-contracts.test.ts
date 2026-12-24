import { createApp, h, nextTick } from 'vue';

import { useAccessStore, useUserStore } from '@vben/stores';

import { ElLoading, ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm, useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import {
  createNotice,
  pushNoticeToTargets,
  resolveSystemErrorMessage,
  SYSTEM_ERROR_CODES,
  updateNotice,
} from '#/api/system/notification/notice';
import {
  getNoticeLogDetail,
  getNoticeLogPage,
} from '#/api/system/notification/notice-log';
import { setupI18n } from '#/locales';
import { useFormSchema as useAnnouncementFormSchema } from '#/views/system/announcement/data';
import AnnouncementForm from '#/views/system/announcement/modules/form.vue';
import { useFormSchema as useNoticeFormSchema } from '#/views/system/notification/notice/data';
import NoticeForm from '#/views/system/notification/notice/modules/form.vue';
import PushTargetModal from '#/views/system/notification/notice/modules/push-target.vue';
import { useGridColumns as useNoticeLogGridColumns } from '#/views/system/notification/notice-log/data';
import NoticeLogDetailModal from '#/views/system/notification/notice-log/modules/detail.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import {
  globalShareState,
  useVbenModal,
} from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const httpMocks = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));

vi.mock('#/api/request', () => ({
  requestClient: {
    get: httpMocks.get,
    post: httpMocks.post,
    put: httpMocks.put,
  },
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    ensure: vi.fn(async () => {}),
    getDictData: (_type: string, value: unknown) => ({
      colorType: 'primary',
      label: String(value),
      value: String(value),
    }),
    getDictLabel: (_type: string, value: unknown) => String(value),
    getDictOptions: (type: string) => {
      if (type === 'system_notification_channel') {
        return [
          { label: '站内信', value: 'INTERNAL' },
          { label: '短信', value: 'SMS' },
          { label: '邮件', value: 'MAIL' },
          { label: '即时通讯', value: 'IM' },
          { label: '钉钉', value: 'DINGTALK' },
        ];
      }
      if (type === 'user_type') {
        return [
          { label: '会员', value: 1 },
          { label: '管理员', value: 2 },
        ];
      }
      if (type === 'system_announcement_status') {
        return [
          { label: '草稿', value: 0 },
          { label: '待发布', value: 1 },
          { label: '已发布', value: 2 },
          { label: '已过期', value: 3 },
        ];
      }
      return [{ label: '默认', value: 1 }];
    },
    status: 'ready',
    version: 1,
  }),
}));

beforeEach(() => {
  httpMocks.get.mockReset();
  httpMocks.post.mockReset();
  httpMocks.put.mockReset();
  httpMocks.get.mockResolvedValue([]);
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function setupFormComponents() {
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

async function mountModal(component: any, onSuccess?: () => void) {
  await setupFormComponents();
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  const app = createApp({
    render: () => h(Modal, onSuccess ? { onSuccess } : undefined),
  });
  const pinia = createPinia();
  useUserStore(pinia).setUserRoles(['super_admin']);
  useAccessStore(pinia).setAccessCodes(['system:mail:account:query']);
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
  return { host, modal };
}

describe('通知渠道约束、推送回执分离与日志计数契约', () => {
  it('createNotice 与 updateNotice 仅允许 INTERNAL/SMS/MAIL 无重复非空子集并强制依赖字段', async () => {
    httpMocks.post.mockResolvedValue('1001');
    httpMocks.put.mockResolvedValue(true);

    const base = {
      channels: ['INTERNAL'],
      content: '<p>正文</p>',
      publisher: '管理员',
      status: 1,
      title: '测试通知',
      type: 1,
      userType: 2,
    };

    await expect(createNotice({ ...base, channels: [] })).rejects.toThrow(
      /渠道/,
    );
    await expect(
      createNotice({ ...base, channels: ['INTERNAL', 'INTERNAL'] }),
    ).rejects.toThrow(/重复/);
    await expect(
      createNotice({ ...base, channels: ['INTERNAL', 'IM'] }),
    ).rejects.toThrow(/不支持|仅支持/);
    await expect(
      createNotice({ ...base, channels: ['SMS'], smsTemplateCode: '   ' }),
    ).rejects.toThrow(/短信模板/);
    await expect(
      updateNotice({
        ...base,
        channels: ['MAIL'],
        id: '1001',
        mailAccountId: '',
      }),
    ).rejects.toThrow(/邮箱账号/);

    expect(httpMocks.post).not.toHaveBeenCalled();
    expect(httpMocks.put).not.toHaveBeenCalled();

    await createNotice({
      ...base,
      channels: ['INTERNAL', 'SMS', 'MAIL'],
      mailAccountId: '3001',
      smsTemplateCode: 'verify_code',
    });
    expect(httpMocks.post).toHaveBeenCalledOnce();
  });

  it('通知表单渠道选项仅开放 INTERNAL/SMS/MAIL 并校验去重与空白依赖', async () => {
    await setupFormComponents();
    const pinia = createPinia();
    useUserStore(pinia).setUserRoles(['super_admin']);
    useAccessStore(pinia).setAccessCodes(['system:mail:account:query']);
    let api!: ReturnType<typeof useVbenForm>[1];
    let schema: ReturnType<typeof useNoticeFormSchema> = [];
    const app = createApp({
      setup() {
        schema = useNoticeFormSchema();
        const [Form, formApi] = useVbenForm({
          schema,
          showDefaultActions: false,
        });
        api = formApi;
        return () => h(Form);
      },
    });
    app.use(pinia);
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    await nextTick();

    const channelField = schema.find((item) => item.fieldName === 'channels')!;
    const channelProps = (
      channelField.componentProps as () => {
        options: Array<{ value: string }>;
      }
    )();
    expect(channelProps.options.map((o) => o.value)).toEqual([
      'INTERNAL',
      'SMS',
      'MAIL',
    ]);

    await api.setValues({
      channels: ['INTERNAL', 'IM'],
      content: '<p>正文</p>',
      publisher: '管理员',
      status: 1,
      title: '测试',
      type: 1,
      userType: 2,
    });
    await nextTick();
    expect((await api.validate()).valid).toBe(false);

    await api.setValues({ channels: ['INTERNAL', 'INTERNAL'] });
    await nextTick();
    expect((await api.validate()).valid).toBe(false);

    await api.setValues({ channels: ['SMS'], smsTemplateCode: '   ' });
    await vi.waitFor(
      async () => {
        expect((await api.validate()).valid).toBe(false);
      },
      { timeout: 5000 },
    );
  });

  it('推送目标响应严格校验新字段，界面分开展示失败与跳过计数及分渠道原因，并处理已知业务错误码', async () => {
    httpMocks.post.mockResolvedValueOnce({
      failCount: 0,
      noticeLogId: '8001',
      skippedCount: 0,
      successCount: 1,
      totalCount: 1,
    });
    await expect(
      pushNoticeToTargets({ id: '7001', userIds: ['1001'] }),
    ).rejects.toThrow();

    const warningSpy = vi
      .spyOn(ElMessage, 'warning')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => {
      warningSpy.mockRestore();
      errorSpy.mockRestore();
    });

    const forms = captureMountedForms();
    const { modal } = await mountModal(PushTargetModal);
    modal
      .setData({
        channels: ['INTERNAL', 'MAIL'],
        content: '<p>内容</p>',
        createTime: '2026-12-13T10:00:00',
        id: '7001',
        publisher: '管理员',
        status: 1,
        title: '双渠道推送',
        type: 1,
        userType: 1,
      })
      .open();

    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0), {
      timeout: 5000,
    });
    const formApi = forms.at(-1)!;
    await formApi.setValues({ userIds: ['1001', '1002', '1003'] });
    await nextTick();

    // 后端返回显式用户不存在业务码 1002028002
    httpMocks.post.mockRejectedValueOnce(
      new BusinessError(
        {
          code: 1_002_028_002,
          data: null,
          error: null,
          message: '',
        },
        {} as never,
      ),
    );
    await modal.onConfirm();
    await vi.waitFor(
      () => {
        const alertText =
          document.querySelector('[role="dialog"] .el-alert--error')
            ?.textContent ?? '';
        expect(alertText).toMatch(/不存在的用户/);
        expect(errorSpy).toHaveBeenCalledWith(
          '推送目标中包含不存在的用户，请核对后重试',
        );
      },
      { timeout: 5000 },
    );

    // 后端返回包含失败与跳过的完整推送摘要
    httpMocks.post.mockResolvedValueOnce({
      channelResults: [
        {
          channelCode: 'MAIL',
          failCount: 1,
          failureReasons: ['邮件 MQ 投递失败'],
          finalDeliveredCount: 0,
          retryUserIds: ['1002'],
          skipReasons: ['用户邮箱为空'],
          skippedCount: 1,
          successCount: 1,
          unknownCount: 0,
        },
      ],
      failCount: 1,
      finalDeliveredCount: 1,
      noticeLogId: '888',
      partialFailCount: 1,
      partialSkippedCount: 1,
      skippedCount: 1,
      successCount: 2,
      totalCount: 4,
      unknownCount: 1,
    });
    await modal.onConfirm();

    await vi.waitFor(
      () => {
        const dialogText =
          document.querySelector('[role="dialog"]')?.textContent ?? '';
        expect(dialogText).toContain('最终送达');
        expect(dialogText).toContain('失败/未知');
        expect(dialogText).not.toContain('全部失败');
        expect(dialogText).toContain('部分失败');
        expect(dialogText).toContain('全部跳过');
        expect(dialogText).toContain('部分跳过');
        expect(dialogText).toContain('跳过原因');
        expect(dialogText).toContain('用户邮箱为空');
        expect(dialogText).toContain('失败原因');
        expect(dialogText).toContain('邮件 MQ 投递失败');
      },
      { timeout: 5000 },
    );
    expect(warningSpy).toHaveBeenCalled();
  });

  it('推送日志分页与详情强制要求 5 个新增整型统计键并在列和详情页展示', async () => {
    httpMocks.get.mockResolvedValueOnce({
      items: [
        {
          createTime: '2026-12-13T10:00:00',
          failCount: 0,
          id: '6001',
          noticeId: '7001',
          noticeTitle: '缺少统计键',
          noticeType: 1,
          pushChannels: ['INTERNAL'],
          pushStatus: 1,
          pushTargetType: 2,
          successCount: 1,
          totalCount: 1,
        },
      ],
      total: 1,
    });
    await expect(getNoticeLogPage({ page: 1, pageSize: 10 })).rejects.toThrow();

    httpMocks.get.mockResolvedValueOnce({
      createTime: '2026-12-13T10:00:00',
      failCount: 0,
      id: '6001',
      noticeId: '7001',
      noticeTitle: '缺少统计键',
      noticeType: 1,
      pushChannels: ['INTERNAL'],
      pushStatus: 1,
      pushTargetType: 2,
      successCount: 1,
      totalCount: 1,
    });
    await expect(getNoticeLogDetail('6001')).rejects.toThrow();

    const columnFields = (useNoticeLogGridColumns() ?? []).map((c) => c.field);
    expect(columnFields).toContain('finalDeliveredCount');
    expect(columnFields).toContain('partialFailCount');
    expect(columnFields).toContain('skippedCount');
    expect(columnFields).toContain('partialSkippedCount');
    expect(columnFields).toContain('unknownCount');

    httpMocks.get.mockResolvedValueOnce({
      createTime: '2026-12-13T10:00:00',
      failCount: 1,
      finalDeliveredCount: 5,
      id: '6002',
      messages: [],
      noticeId: '7001',
      noticeTitle: '完整统计通知',
      noticeType: 1,
      partialFailCount: 2,
      partialSkippedCount: 3,
      pushChannels: ['INTERNAL', 'MAIL'],
      pushStatus: 2,
      pushTargetType: 2,
      skippedCount: 4,
      successCount: 7,
      targetDeptNames: [],
      targetUserIds: [],
      totalCount: 12,
      unknownCount: 1,
    });
    const { modal } = await mountModal(NoticeLogDetailModal);
    modal.setData({ id: '6002' }).open();

    await vi.waitFor(
      () => {
        const text =
          document.querySelector('[role="dialog"]')?.textContent ?? '';
        expect(text).toContain('最终送达');
        expect(text).toContain('部分失败');
        expect(text).toContain('跳过数');
        expect(text).toContain('部分跳过');
        expect(text).toContain('未知数');
      },
      { timeout: 5000 },
    );
  });
});

describe('公告表单过期时间边界与草稿状态约束', () => {
  it('公告表单严格要求 expireTime > publishTime，相等时拦截报错', async () => {
    await setupFormComponents();
    let api!: ReturnType<typeof useVbenForm>[1];
    const app = createApp({
      setup() {
        const [Form, formApi] = useVbenForm({
          schema: useAnnouncementFormSchema(),
          showDefaultActions: false,
        });
        api = formApi;
        return () => h(Form);
      },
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

    await api.setValues({
      category: 1,
      content: '<p>公告内容</p>',
      expireTime: '2026-12-20 10:00:00',
      isTop: false,
      publishTime: '2026-12-20 10:00:00',
      publisher: '管理员',
      sort: 0,
      status: 0,
      title: '维护公告',
      visibleScope: 2,
    });
    await nextTick();

    const equalResult = await api.validate();
    expect(equalResult.valid).toBe(false);
    expect(equalResult.errors?.expireTime).toContain('晚于');

    await api.setValues({ expireTime: '2026-12-20 10:00:01' });
    await nextTick();
    expect((await api.validate()).valid).toBe(true);
  });

  it('编辑待发布公告时提交载荷强制锁定 status=0（草稿），已发布/已过期公告禁止编辑', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    const successSpy = vi
      .spyOn(ElMessage, 'success')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => {
      errorSpy.mockRestore();
      successSpy.mockRestore();
    });

    httpMocks.put.mockResolvedValue(true);
    httpMocks.get.mockResolvedValueOnce({
      category: 1,
      content: '<p>待发布公告</p>',
      createTime: '2026-12-13T10:00:00',
      expireTime: '2026-12-25 10:00:00',
      id: '9001',
      isTop: false,
      publishTime: '2026-12-20 10:00:00',
      publisher: '管理员',
      sort: 0,
      status: 1,
      title: '待发布公告',
      visibleScope: 2,
    });

    const forms = captureMountedForms();
    const { modal } = await mountModal(AnnouncementForm);
    modal.setData({ id: '9001' }).open();

    await vi.waitFor(
      async () => {
        expect(forms.length).toBeGreaterThan(0);
        expect((await forms.at(-1)!.getValues()).title).toBe('待发布公告');
        expect(modal.state.confirmDisabled).toBe(false);
      },
      { timeout: 5000 },
    );
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() => expect(httpMocks.put).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
    expect(httpMocks.put).toHaveBeenCalledWith(
      '/system/announcement/update',
      expect.objectContaining({
        id: '9001',
        status: 0,
      }),
      { __session: signedInSession },
    );

    // 已发布公告（status=2）禁止编辑保存
    httpMocks.put.mockClear();
    httpMocks.get.mockResolvedValueOnce({
      category: 1,
      content: '<p>已发布公告</p>',
      createTime: '2026-12-13T10:00:00',
      id: '9002',
      isTop: false,
      publisher: '管理员',
      sort: 0,
      status: 2,
      title: '已发布公告',
      visibleScope: 2,
    });
    modal.setData({ id: '9002' }).open();
    await vi.waitFor(() => expect(errorSpy).toHaveBeenCalled(), {
      timeout: 5000,
    });
    expect(modal.state.confirmDisabled).toBe(true);
    modal.onConfirm();
    await nextTick();
    expect(httpMocks.put).not.toHaveBeenCalled();
  });

  it('系统通知、公告、邮件与短信业务错误码常量与后端定义精确一致', () => {
    expect(SYSTEM_ERROR_CODES).toEqual({
      ANNOUNCEMENT_NOT_FOUND: 1_002_008_010,
      ANNOUNCEMENT_PUBLISH_TIME_INVALID: 1_002_008_013,
      ANNOUNCEMENT_PUBLISH_TIME_REQUIRED: 1_002_008_012,
      ANNOUNCEMENT_STATUS_ERROR: 1_002_008_011,
      DEPT_NOT_FOUND: 1_002_004_002,
      MAIL_ACCOUNT_NOT_EXISTS: 1_002_023_000,
      MAIL_ACCOUNT_RELATE_TEMPLATE_EXISTS: 1_002_023_001,
      MAIL_TEMPLATE_CODE_EXISTS: 1_002_024_001,
      MAIL_TEMPLATE_DISABLED: 1_002_024_002,
      MAIL_TEMPLATE_NOT_EXISTS: 1_002_024_000,
      NOTICE_CAN_NOT_UPDATE_SYSTEM_TYPE: 1_002_008_003,
      NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY: 1_002_008_004,
      NOTICE_NOT_ENABLE: 1_002_008_002,
      NOTICE_NOT_FOUND: 1_002_008_001,
      NOTICE_SEND_TEMPLATE_DISABLED: 1_002_028_003,
      NOTICE_SEND_USER_NOT_EXISTS: 1_002_028_002,
      SECURITY_DENIED: 1_004_007,
      SMS_CHANNEL_DISABLE: 1_002_011_001,
      SMS_CHANNEL_NOT_EXISTS: 1_002_011_000,
      SMS_TEMPLATE_API_ERROR: 1_002_012_002,
      SMS_TEMPLATE_DISABLED: 1_002_012_008,
    });
    expect(
      resolveSystemErrorMessage(
        new BusinessError(
          {
            code: SYSTEM_ERROR_CODES.NOTICE_SEND_USER_NOT_EXISTS,
            data: null,
            error: null,
            message: '',
          },
          {} as never,
        ),
        'fallback',
      ),
    ).toContain('不存在的用户');
    expect(
      resolveSystemErrorMessage(
        new BusinessError(
          {
            code: SYSTEM_ERROR_CODES.ANNOUNCEMENT_PUBLISH_TIME_INVALID,
            data: null,
            error: null,
            message: '',
          },
          {} as never,
        ),
        'fallback',
      ),
    ).toContain('过期时间必须晚于发布时间');
  });

  it('后端返回空或空白 message 的 BusinessError 时弹出按错误码映射的默认提示而非静默或空白提示', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    // 1. 公告表单提交遇到空 message 的 BusinessError
    const forms = captureMountedForms();
    const { modal: announcementModal } = await mountModal(AnnouncementForm);
    announcementModal.setData(null).open();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0), {
      timeout: 5000,
    });
    const announcementFormApi = forms.at(-1)!;
    await announcementFormApi.setValues({
      category: 1,
      content: '<p>公告正文</p>',
      isTop: false,
      publisher: '管理员',
      sort: 0,
      status: 0,
      title: '空错误文案公告测试',
      visibleScope: 2,
    });
    await nextTick();
    httpMocks.post.mockRejectedValueOnce(
      new BusinessError(
        {
          code: SYSTEM_ERROR_CODES.ANNOUNCEMENT_STATUS_ERROR,
          data: null,
          error: null,
          message: '',
        },
        {} as never,
      ),
    );
    announcementModal.onConfirm();
    await vi.waitFor(
      () =>
        expect(errorSpy).toHaveBeenCalledWith('公告当前状态不允许执行此操作'),
      { timeout: 5000 },
    );
    await announcementModal.close();

    // 2. 通知表单提交遇到空白 message 的 BusinessError（不得弹出空白提示）与非空 message 的正常透传
    errorSpy.mockClear();
    const countBeforeNotice = forms.length;
    const { modal: noticeModal } = await mountModal(NoticeForm);
    noticeModal.setData(null).open();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(countBeforeNotice), {
      timeout: 5000,
    });
    const noticeFormApi = forms.at(-1)!;
    await noticeFormApi.setValues({
      channels: ['INTERNAL'],
      content: '<p>通知正文</p>',
      publisher: '管理员',
      status: 1,
      title: '空错误文案通知测试',
      type: 1,
      userType: 2,
    });
    await nextTick();

    httpMocks.post.mockRejectedValueOnce(
      new BusinessError(
        {
          code: SYSTEM_ERROR_CODES.NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY,
          data: null,
          error: null,
          message: '   ',
        },
        {} as never,
      ),
    );
    noticeModal.onConfirm();
    await vi.waitFor(
      () =>
        expect(errorSpy).toHaveBeenCalledWith('仅超级管理员可配置邮件推送渠道'),
      { timeout: 5000 },
    );
    expect(errorSpy).toHaveBeenCalledTimes(1);

    errorSpy.mockClear();
    httpMocks.post.mockRejectedValueOnce(
      new BusinessError(
        {
          code: SYSTEM_ERROR_CODES.NOTICE_CAN_NOT_UPDATE_SYSTEM_TYPE,
          data: null,
          error: null,
          message: '后端明确业务提示',
        },
        {} as never,
      ),
    );
    noticeModal.onConfirm();
    await vi.waitFor(
      () => expect(errorSpy).toHaveBeenCalledWith('后端明确业务提示'),
      { timeout: 5000 },
    );
    expect(errorSpy).toHaveBeenCalledTimes(1);
    await noticeModal.close();
  });
});
