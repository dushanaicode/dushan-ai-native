import type { SystemNoticeMessageApi } from '../../dushan-frontend/apps/web-ele/src/api/system/notification/notice-message';

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { createApp, h, nextTick } from 'vue';

import { loadLocaleMessages } from '@vben/locales';
import { useAccessStore, useUserStore } from '@vben/stores';

import { ElLoading, ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  expectTypeOf,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '../../dushan-frontend/apps/web-ele/src/adapter/component';
import { initSetupVbenForm } from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { getMyNoticeMessagePage } from '../../dushan-frontend/apps/web-ele/src/api/system/notification/notice-message';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/data';
import NoticePage from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/index.vue';
import PushTargetModal from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/modules/push-target.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post, routerPush } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  routerPush: vi.fn(),
}));

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: routerPush }),
}));
vi.mock('#/api/request', () => ({ requestClient: { get, post } }));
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
      if (type === 'user_type') {
        return [
          { label: '会员', value: 1 },
          { label: '管理员', value: 2 },
          { label: '客户端', value: 3 },
        ];
      }
      if (type === 'system_notification_channel') {
        return [{ label: '站内信', value: 'INTERNAL' }];
      }
      return [{ label: '默认', value: 1 }];
    },
    status: 'ready',
    version: 1,
  }),
}));
vi.mock('#/adapter/vxe-table', () => ({
  ACTION_ICON: { ADD: 'add', DELETE: 'delete', EDIT: 'edit' },
  TableAction: {
    name: 'TableActionStub',
    props: ['actions', 'dropDownActions'],
    setup(props: {
      dropDownActions?: Array<{ ifShow?: boolean; label?: string }>;
    }) {
      return () =>
        h(
          'div',
          { class: 'table-action-stub' },
          (props.dropDownActions ?? [])
            .filter((item) => item.ifShow !== false)
            .map((item) => h('span', { class: 'dropdown-item-label' }, item.label)),
        );
    },
  },
  useVbenVxeGrid: () => {
    const rows = [
      {
        builtin: 0,
        channels: ['INTERNAL'],
        content: '<p>a</p>',
        createTime: '2026-12-11T10:00:00',
        id: '101',
        publisher: '运营',
        status: 1,
        title: '会员通知',
        type: 1,
        userType: 1,
      },
      {
        builtin: 0,
        channels: ['INTERNAL'],
        content: '<p>b</p>',
        createTime: '2026-12-11T10:00:00',
        id: '102',
        publisher: '运营',
        status: 1,
        title: '管理员通知',
        type: 1,
        userType: 2,
      },
      {
        builtin: 0,
        channels: ['INTERNAL'],
        content: '<p>c</p>',
        createTime: '2026-12-11T10:00:00',
        id: '103',
        publisher: '运营',
        status: 1,
        title: '历史客户端通知',
        type: 1,
        userType: 3,
      },
    ];
    const Grid = {
      name: 'VxeGridStub',
      setup(_props: unknown, { slots }: { slots: Record<string, any> }) {
        return () =>
          h(
            'div',
            { class: 'vxe-grid-stub' },
            rows.map((row) =>
              h(
                'div',
                { 'data-notice-id': row.id, 'data-user-type': String(row.userType) },
                slots.actions ? slots.actions({ row }) : [],
              ),
            ),
          );
      },
    };
    return [Grid, { query: vi.fn() }];
  },
}));

beforeEach(() => {
  // mockReset 同时清掉上一条用例未消费的一次性返回值，每条用例从干净的桩开始
  get.mockReset();
  post.mockReset();
  get.mockResolvedValue([]);
});

afterAll(() => vi.dynamicImportSettled());

async function mountPushTargetModal(
  onSuccess?: () => void,
  locale: 'en-US' | 'zh-CN' = 'zh-CN',
) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({ connectedComponent: PushTargetModal });
  const app = createApp({
    render: () => h(Modal, onSuccess ? { onSuccess } : undefined),
  });
  app.use(ElLoading);
  await setupI18n(app, { defaultLocale: locale });
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(async () => {
    app.unmount();
    host.remove();
    if (locale !== 'zh-CN') {
      await loadLocaleMessages('zh-CN');
    }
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

describe('通知推送弹窗根据推送摘要关闭并区分提示', () => {
  it.each([
    {
      expectedClosed: false,
      expectedText: '部分未送达，请查看推送日志',
      expectedType: 'warning',
      label: '存在跳过人数',
      summary: {
        channelResults: [
          {
            channelCode: 'MAIL',
            failCount: 0,
            failureReasons: [],
            finalDeliveredCount: 1,
            retryUserIds: [],
            skipReasons: ['用户邮箱为空'],
            skippedCount: 1,
            successCount: 1,
            unknownCount: 0,
          },
        ],
        failCount: 0,
        finalDeliveredCount: 1,
        noticeLogId: '6001',
        partialFailCount: 0,
        partialSkippedCount: 0,
        skippedCount: 1,
        successCount: 1,
        totalCount: 2,
        unknownCount: 0,
      },
    },
    {
      expectedClosed: false,
      expectedText: '部分未送达，请查看推送日志',
      expectedType: 'warning',
      label: '存在失败人数',
      summary: {
        channelResults: [
          {
            channelCode: 'MAIL',
            failCount: 1,
            failureReasons: ['邮件 MQ 投递失败'],
            finalDeliveredCount: 1,
            retryUserIds: ['1001'],
            skipReasons: [],
            skippedCount: 0,
            successCount: 1,
            unknownCount: 0,
          },
        ],
        failCount: 1,
        finalDeliveredCount: 1,
        noticeLogId: '6002',
        partialFailCount: 0,
        partialSkippedCount: 0,
        skippedCount: 0,
        successCount: 1,
        totalCount: 2,
        unknownCount: 0,
      },
    },
    {
      expectedClosed: true,
      expectedText: '推送成功',
      expectedType: 'success',
      label: '全部送达无跳过无失败',
      summary: {
        channelResults: [
          {
            channelCode: 'INTERNAL',
            failCount: 0,
            failureReasons: [],
            finalDeliveredCount: 2,
            retryUserIds: [],
            skipReasons: [],
            skippedCount: 0,
            successCount: 2,
            unknownCount: 0,
          },
        ],
        failCount: 0,
        finalDeliveredCount: 2,
        noticeLogId: '6003',
        partialFailCount: 0,
        partialSkippedCount: 0,
        skippedCount: 0,
        successCount: 2,
        totalCount: 2,
        unknownCount: 0,
      },
    },
  ])(
    '收到推送摘要（$label）后按结果关闭或展示明细并提示“$expectedText”',
    async ({ expectedClosed, expectedText, expectedType, summary }) => {
      const warningSpy = vi
        .spyOn(ElMessage, 'warning')
        .mockImplementation(() => ({ close: vi.fn() }));
      const successSpy = vi
        .spyOn(ElMessage, 'success')
        .mockImplementation(() => ({ close: vi.fn() }));
      onTestFinished(() => {
        warningSpy.mockRestore();
        successSpy.mockRestore();
      });

      post.mockResolvedValueOnce(summary);
      get.mockResolvedValueOnce([
        { id: '1001', mobile: '138****8001', nickname: '渡山', status: 1 },
      ]);

      const forms = captureMountedForms();
      const onSuccess = vi.fn();
      const { modal } = await mountPushTargetModal(onSuccess);

      modal
        .setData({
          channels: ['INTERNAL', 'MAIL'],
          content: '<p>会员通知</p>',
          createTime: '2026-12-11T10:00:00',
          id: '7001',
          publisher: '运营',
          status: 1,
          title: '会员混合推送',
          type: 1,
          userType: 1,
        })
        .open();

      await vi.waitFor(
        () => {
          expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
            '目标会员',
          );
        },
        { timeout: 5000 },
      );

      const formApi = forms.at(-1)!;
      await formApi.setValues({ userIds: ['1001'] });
      await nextTick();
      await modal.onConfirm();

      await vi.waitFor(
        () => {
          expect(onSuccess).toHaveBeenCalledOnce();
          expect(modal.state.isOpen).toBe(!expectedClosed);
        },
        { timeout: 5000 },
      );
      if (expectedType === 'warning') {
        expect(warningSpy).toHaveBeenCalledWith(expectedText);
        expect(successSpy).not.toHaveBeenCalled();
        const dialogText =
          document.querySelector('[role="dialog"]')?.textContent ?? '';
        expect(dialogText).toContain('失败/未知');
        expect(dialogText).not.toContain('全部失败');
        expect(dialogText).toContain('部分失败');
        expect(dialogText).toContain('全部跳过');
        await modal.close();
      } else {
        expect(successSpy).toHaveBeenCalledWith(expectedText);
        expect(warningSpy).not.toHaveBeenCalled();
      }
    },
  );

  it.each([
    {
      expectedClosed: false,
      expectedKey: 'pushPartialDelivery' as const,
      expectedType: 'warning' as const,
      label: '部分未送达',
      summary: {
        channelResults: [
          {
            channelCode: 'MAIL',
            failCount: 0,
            failureReasons: [],
            finalDeliveredCount: 1,
            retryUserIds: [],
            skipReasons: ['用户邮箱为空'],
            skippedCount: 1,
            successCount: 1,
            unknownCount: 0,
          },
        ],
        failCount: 0,
        finalDeliveredCount: 1,
        noticeLogId: '6011',
        partialFailCount: 0,
        partialSkippedCount: 0,
        skippedCount: 1,
        successCount: 1,
        totalCount: 2,
        unknownCount: 0,
      },
    },
    {
      expectedClosed: true,
      expectedKey: 'pushSuccess' as const,
      expectedType: 'success' as const,
      label: '全部送达',
      summary: {
        channelResults: [
          {
            channelCode: 'INTERNAL',
            failCount: 0,
            failureReasons: [],
            finalDeliveredCount: 2,
            retryUserIds: [],
            skipReasons: [],
            skippedCount: 0,
            successCount: 2,
            unknownCount: 0,
          },
        ],
        failCount: 0,
        finalDeliveredCount: 2,
        noticeLogId: '6012',
        partialFailCount: 0,
        partialSkippedCount: 0,
        skippedCount: 0,
        successCount: 2,
        totalCount: 2,
        unknownCount: 0,
      },
    },
  ])(
    '英文语言环境下推送结果提示（$label）走 en-US 语言包而非写死中文',
    async ({ expectedClosed, expectedKey, expectedType, summary }) => {
      const zhUtils = JSON.parse(
        readFileSync(
          resolve(
            import.meta.dirname,
            '../../dushan-frontend/apps/web-ele/src/locales/langs/zh-CN/utils.json',
          ),
          'utf8',
        ),
      );
      const enUtils = JSON.parse(
        readFileSync(
          resolve(
            import.meta.dirname,
            '../../dushan-frontend/apps/web-ele/src/locales/langs/en-US/utils.json',
          ),
          'utf8',
        ),
      );
      expect(zhUtils.notification.pushPartialDelivery).toBe(
        '部分未送达，请查看推送日志',
      );
      expect(zhUtils.notification.pushSuccess).toBe('推送成功');
      expect(enUtils.notification[expectedKey]).toBeTruthy();

      const warningSpy = vi
        .spyOn(ElMessage, 'warning')
        .mockImplementation(() => ({ close: vi.fn() }));
      const successSpy = vi
        .spyOn(ElMessage, 'success')
        .mockImplementation(() => ({ close: vi.fn() }));
      onTestFinished(() => {
        warningSpy.mockRestore();
        successSpy.mockRestore();
      });

      post.mockResolvedValueOnce(summary);
      get.mockResolvedValueOnce([
        { id: '1001', mobile: '138****8001', nickname: '渡山', status: 1 },
      ]);

      const forms = captureMountedForms();
      const onSuccess = vi.fn();
      const { modal } = await mountPushTargetModal(onSuccess, 'en-US');

      modal
        .setData({
          channels: ['INTERNAL', 'MAIL'],
          content: '<p>会员通知</p>',
          createTime: '2026-12-11T10:00:00',
          id: '7011',
          publisher: '运营',
          status: 1,
          title: '英文提示验证',
          type: 1,
          userType: 1,
        })
        .open();

      await vi.waitFor(
        () => {
          const dialogText = document.querySelector('[role="dialog"]')?.textContent;
          expect(dialogText).toContain('Members');
          expect(dialogText).not.toContain('目标会员');
        },
        { timeout: 5000 },
      );

      const formApi = forms.at(-1)!;
      await formApi.setValues({ userIds: ['1001'] });
      await nextTick();
      await modal.onConfirm();

      await vi.waitFor(
        () => {
          expect(onSuccess).toHaveBeenCalledOnce();
          expect(modal.state.isOpen).toBe(!expectedClosed);
        },
        { timeout: 5000 },
      );
      if (expectedType === 'warning') {
        expect(warningSpy).toHaveBeenCalledWith(
          enUtils.notification[expectedKey],
        );
        expect(successSpy).not.toHaveBeenCalled();
        const dialogText =
          document.querySelector('[role="dialog"]')?.textContent ?? '';
        expect(dialogText).toContain(enUtils.notification.pushSummary.failCount);
        expect(dialogText).toContain(
          enUtils.notification.pushSummary.partialFailCount,
        );
        expect(dialogText).toContain(
          enUtils.notification.pushSummary.skippedCount,
        );
        expect(dialogText).not.toContain('全部失败');
        expect(dialogText).not.toContain('失败/未知');
        await modal.close();
      } else {
        expect(successSpy).toHaveBeenCalledWith(
          enUtils.notification[expectedKey],
        );
        expect(warningSpy).not.toHaveBeenCalled();
      }
    },
  );
});

describe('通知表单与列表仅向会员和管理员开放推送', () => {
  it('通知表单的用户类型选项仅保留会员和管理员，排除客户端类型', () => {
    let schemas: ReturnType<typeof useFormSchema> = [];
    const pinia = createPinia();
    const userStore = useUserStore(pinia);
    const accessStore = useAccessStore(pinia);
    userStore.setUserRoles(['super_admin']);
    accessStore.setAccessCodes(['system:mail:account:query']);

    const app = createApp({
      setup() {
        schemas = useFormSchema();
        return () => h('div');
      },
    });
    app.use(pinia);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    const userTypeField = schemas.find((item) => item.fieldName === 'userType');
    expect(userTypeField).toBeTruthy();
    const propsFn = userTypeField!.componentProps as () => {
      options: Array<{ label: string; value: number }>;
    };
    const values = propsFn().options.map((option) => option.value);
    expect(values).toEqual([1, 2]);
  });

  it('通知列表仅对会员和管理员展示推送入口，其他用户类型不出现推送按钮', async () => {
    const pinia = createPinia();
    const userStore = useUserStore(pinia);
    const accessStore = useAccessStore(pinia);
    userStore.setUserRoles(['super_admin']);
    accessStore.setAccessCodes([
      'system:notification:create',
      'system:notification:update',
      'system:notification:delete',
      'system:notification:send',
      'system:notification:log:query',
    ]);

    const app = createApp(NoticePage);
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

    const labelsFor = (noticeId: string) =>
      [
        ...host.querySelectorAll(
          `[data-notice-id="${noticeId}"] .dropdown-item-label`,
        ),
      ].map((node) => node.textContent?.trim());

    expect(labelsFor('101')).toEqual(['推送', '推送日志']);
    expect(labelsFor('102')).toEqual(['推送', '推送日志']);
    expect(labelsFor('103')).toEqual(['推送日志']);
  });
});

describe('我的站内信分页查询参数类型契约', () => {
  it('NoticeMessageMyPageReqVO.noticeType 类型为 number 并支持以整数查询', async () => {
    expectTypeOf<
      SystemNoticeMessageApi.NoticeMessageMyPageReqVO['noticeType']
    >().toEqualTypeOf<number | undefined>();

    const apiFile = resolve(
      import.meta.dirname,
      '../../dushan-frontend/apps/web-ele/src/api/system/notification/notice-message/index.ts',
    );
    const sourceText = readFileSync(apiFile, 'utf8');
    const interfaceBlock = sourceText.match(
      /export interface NoticeMessageMyPageReqVO[\s\S]*?\n  \}/,
    )?.[0];
    expect(interfaceBlock).toBeTruthy();
    expect(interfaceBlock).toMatch(/\bnoticeType\?:\s*number;/);

    const params: SystemNoticeMessageApi.NoticeMessageMyPageReqVO = {
      noticeType: 1,
      page: 1,
      pageSize: 10,
    };
    get.mockResolvedValueOnce({ items: [], total: 0 });
    await getMyNoticeMessagePage(params);
    expect(get).toHaveBeenLastCalledWith('/system/notification/message/my-page', {
      params,
      paramsSerializer: 'repeat',
    });
  });
});
