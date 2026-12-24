import { createApp, h, nextTick } from 'vue';

import { ElLoading, ElMessage } from 'element-plus';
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
import * as memberUserApi from '../../dushan-frontend/apps/web-ele/src/api/member/user';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';
import * as userSelectPorts from '../../dushan-frontend/apps/web-ele/src/services/user-select/ports';
import { usePushTargetFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/data';
import PushTargetModal from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice/modules/push-target.vue';
import NoticeLogDetailModal from '../../dushan-frontend/apps/web-ele/src/views/system/notification/notice-log/modules/detail.vue';
import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
}));

const dictMap: Record<string, Array<{ label: string; value: boolean | number | string }>> =
  {
    infra_boolean_string: [
      { label: '是', value: true },
      { label: '否', value: false },
    ],
    system_notice_push_status: [{ label: '成功', value: 1 }],
    system_notice_type: [{ label: '系统通知', value: 1 }],
    system_notification_channel: [{ label: '站内信', value: 'INTERNAL' }],
    system_push_target_type: [{ label: '指定用户', value: 2 }],
    user_type: [
      { label: '会员', value: 1 },
      { label: '管理员', value: 2 },
    ],
  };

vi.mock('#/api/request', () => ({ requestClient: { get, post } }));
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
    getDictOptions: (type: string) => dictMap[type] ?? [],
    status: 'ready',
    version: 1,
  }),
}));

function createPushSuccessResponse(noticeLogId = '9001', totalCount = 1) {
  return {
    channelResults: [
      {
        channelCode: 'INTERNAL',
        failCount: 0,
        failureReasons: [],
        finalDeliveredCount: totalCount,
        retryUserIds: [],
        skipReasons: [],
        skippedCount: 0,
        successCount: totalCount,
        unknownCount: 0,
      },
    ],
    failCount: 0,
    finalDeliveredCount: totalCount,
    noticeLogId,
    partialFailCount: 0,
    partialSkippedCount: 0,
    skippedCount: 0,
    successCount: totalCount,
    totalCount,
    unknownCount: 0,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue(createPushSuccessResponse());
});

afterAll(() => vi.dynamicImportSettled());

async function mountModal(component: any, onSuccess?: () => void) {
  await initComponentAdapter();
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

describe('选会员接口与会员选择器端口', () => {
  it('getSimpleMemberUserPage 与 getSimpleMemberUserListByIds 路径、参数与信号正确', async () => {
    const controller = new AbortController();
    get.mockResolvedValueOnce({ items: [], total: 0 });
    await memberUserApi.getSimpleMemberUserPage(
      { keyword: '138', page: 1, pageSize: 10 },
      { signal: controller.signal },
    );
    expect(get).toHaveBeenLastCalledWith('/member/user/simple-page', {
      params: { keyword: '138', page: 1, pageSize: 10 },
      signal: controller.signal,
    });

    get.mockResolvedValueOnce([]);
    await memberUserApi.getSimpleMemberUserListByIds(['1001', '1002'], {
      signal: controller.signal,
    });
    expect(get).toHaveBeenLastCalledWith('/member/user/simple-list-by-ids', {
      params: { ids: ['1001', '1002'] },
      paramsSerializer: 'repeat',
      signal: controller.signal,
    });
  });

  it('createMemberSelectPorts 无部门、分页走 simple-page 且回显走 simple-list-by-ids', async () => {
    const ports = userSelectPorts.createMemberSelectPorts();
    const controller = new AbortController();

    expect(await ports.departments(controller.signal)).toEqual([]);
    expect(get).not.toHaveBeenCalled();

    get.mockResolvedValueOnce({
      items: [
        { id: '1001', mobile: '138****8001', nickname: '渡山', status: 1 },
        { id: '1002', mobile: '139****8002', nickname: null, status: 1 },
        { id: '1003', mobile: null, nickname: null, status: 1 },
      ],
      total: 3,
    });

    const pageResult = await ports.users(
      { deptId: '999', keyword: '  138  ', page: 2, pageSize: 20 },
      controller.signal,
    );
    expect(get).toHaveBeenLastCalledWith('/member/user/simple-page', {
      params: { keyword: '138', page: 2, pageSize: 20 },
      signal: controller.signal,
    });
    expect(pageResult).toEqual({
      items: [
        { description: '138****8001', id: '1001', label: '渡山' },
        { description: '139****8002', id: '1002', label: '139****8002' },
        { description: '', id: '1003', label: '1003' },
      ],
      total: 3,
    });

    get.mockResolvedValueOnce({ items: [], total: 0 });
    await ports.users(
      { keyword: '   ', page: 1, pageSize: 10 },
      controller.signal,
    );
    expect(get).toHaveBeenLastCalledWith('/member/user/simple-page', {
      params: { keyword: undefined, page: 1, pageSize: 10 },
      signal: controller.signal,
    });

    expect(await ports.selected([], controller.signal)).toEqual([]);

    get.mockResolvedValueOnce([
      { id: '1001', mobile: '138****8001', nickname: '渡山', status: 1 },
      { id: '1003', mobile: null, nickname: null, status: 1 },
    ]);
    const selected = await ports.selected(['1001', '1003'], controller.signal);
    expect(get).toHaveBeenLastCalledWith('/member/user/simple-list-by-ids', {
      params: { ids: ['1001', '1003'] },
      paramsSerializer: 'repeat',
      signal: controller.signal,
    });
    expect(selected).toEqual([
      { description: '138****8001', id: '1001', label: '渡山' },
      { description: '', id: '1003', label: '1003' },
    ]);
  });
});

describe('通知推送弹窗按 userType 切换会员与管理员模式', () => {
  it('usePushTargetFormSchema 按 userType 区分会员与管理员表单项', async () => {
    await setupI18n(createApp(() => null));
    const memberSchema = usePushTargetFormSchema(1);
    expect(memberSchema.map((item) => item.fieldName)).toEqual(['userIds']);
    expect(memberSchema[0]).toMatchObject({
      component: 'UserSelectFormField',
      componentProps: {
        multiple: true,
        placeholder: '请选择目标会员',
        showDeptFilter: false,
      },
      fieldName: 'userIds',
      label: '目标会员',
    });

    const adminSchema = usePushTargetFormSchema(2);
    expect(adminSchema.map((item) => item.fieldName)).toEqual([
      'deptIds',
      'userIds',
    ]);
    expect(adminSchema[0]).toMatchObject({
      fieldName: 'deptIds',
      label: '目标部门',
    });
    expect(adminSchema[1]).toMatchObject({
      componentProps: {
        multiple: true,
        placeholder: '请选择目标用户',
        showDeptFilter: true,
      },
      fieldName: 'userIds',
      label: '目标用户',
    });
  });

  it('会员模式隐藏目标部门、不查部门接口、空选拦截，提交时 deptIds 固定为 []', async () => {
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

    get.mockImplementation(async (url: string) => {
      if (url === '/member/user/simple-list-by-ids') {
        return [
          { id: '1001', mobile: '138****8001', nickname: '渡山', status: 1 },
        ];
      }
      if (url === '/member/user/simple-page') {
        return {
          items: [
            { id: '1001', mobile: '138****8001', nickname: '渡山', status: 1 },
          ],
          total: 1,
        };
      }
      return [];
    });

    const forms = captureMountedForms();
    const onSuccess = vi.fn();
    const { modal } = await mountModal(PushTargetModal, onSuccess);

    modal
      .setData({
        channels: ['INTERNAL'],
        content: '<p>会员通知</p>',
        createTime: '2026-12-10T10:00:00',
        id: '7001',
        publisher: '运营',
        status: 1,
        title: '会员专属提醒',
        type: 1,
        userType: 1,
      })
      .open();

    await vi.waitFor(() => {
      const dialog = document.querySelector('[role="dialog"]');
      expect(dialog?.textContent).toContain('目标会员');
      expect(dialog?.textContent).toContain('请选择目标会员');
      expect(dialog?.textContent).not.toContain('目标部门');
    });

    expect(
      get.mock.calls.some(([url]) => url === '/system/dept/simple-list'),
    ).toBe(false);

    modal.onConfirm();
    await vi.waitFor(() => {
      expect(warningSpy).toHaveBeenCalledWith('请选择目标会员');
    });
    expect(post).not.toHaveBeenCalled();

    const formApi = forms.at(-1)!;
    // 点击会员选择器打开弹窗，核对无部门筛选框并走 simple-page 搜索选人
    const trigger = document.querySelector<HTMLElement>(
      '[role="dialog"] [role="button"]',
    )!;
    trigger.click();
    await vi.waitFor(() => {
      expect(
        get.mock.calls.some(([url]) => url === '/member/user/simple-page'),
      ).toBe(true);
      expect(
        document.querySelector('.user-select-dialog .el-table__body')
          ?.textContent,
      ).toContain('渡山');
    });
    expect(
      document.querySelector('.user-select-dialog .flex.shrink-0 .el-select'),
    ).toBeNull();
    expect(
      get.mock.calls.some(([url]) => url === '/system/dept/simple-list'),
    ).toBe(false);

    document
      .querySelector<HTMLElement>(
        '.user-select-dialog .el-table__body tbody tr',
      )!
      .click();
    await nextTick();
    document
      .querySelector<HTMLButtonElement>(
        '.user-select-dialog .el-dialog__footer .el-button--primary',
      )!
      .click();
    await vi.waitFor(async () => {
      expect((await formApi.getValues()).userIds).toEqual(['1001']);
    });

    modal.onConfirm();
    await vi.waitFor(() => expect(post).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
    expect(post).toHaveBeenLastCalledWith(
      '/system/notification/push-targets',
      {
        deptIds: [],
        id: '7001',
        userIds: ['1001'],
      },
      { __session: signedInSession },
    );
    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledOnce(), {
      timeout: 5000,
    });
  });

  it('管理员模式保持目标部门与目标用户，可单独按部门提交，切回会员模式不残留 deptIds', async () => {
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

    get.mockImplementation(async (url: string) => {
      if (url === '/system/dept/simple-list') {
        return [{ id: '2001', name: '研发部', parentId: '0' }];
      }
      if (url === '/member/user/simple-list-by-ids') {
        return [
          { id: '1002', mobile: '139****8002', nickname: '渡山一号', status: 1 },
        ];
      }
      return [];
    });

    const forms = captureMountedForms();
    const { modal } = await mountModal(PushTargetModal);

    modal
      .setData({
        channels: ['INTERNAL'],
        content: '<p>内部通知</p>',
        createTime: '2026-12-10T10:00:00',
        id: '7002',
        publisher: '系统',
        status: 1,
        title: '后台升级提醒',
        type: 1,
        userType: 2,
      })
      .open();

    await vi.waitFor(() => {
      const dialog = document.querySelector('[role="dialog"]');
      expect(dialog?.textContent).toContain('目标部门');
      expect(dialog?.textContent).toContain('目标用户');
      expect(dialog?.textContent).toContain('请选择目标用户');
    });

    modal.onConfirm();
    await vi.waitFor(() => {
      expect(warningSpy).toHaveBeenCalledWith('请选择目标部门或目标用户');
    });
    expect(post).not.toHaveBeenCalled();

    const formApi = forms.at(-1)!;
    await formApi.setValues({ deptIds: ['2001'], userIds: [] });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(post).toHaveBeenCalledOnce());
    expect(post).toHaveBeenLastCalledWith(
      '/system/notification/push-targets',
      {
        deptIds: ['2001'],
        id: '7002',
        userIds: [],
      },
      { __session: signedInSession },
    );

    // 复用同一弹窗实例切换为会员通知，确认 deptIds 被清理且提交固定 []
    modal
      .setData({
        channels: ['INTERNAL'],
        content: '<p>会员通知</p>',
        createTime: '2026-12-10T10:00:00',
        id: '7003',
        publisher: '系统',
        status: 1,
        title: '会员关怀通知',
        type: 1,
        userType: 1,
      })
      .open();

    await vi.waitFor(() => {
      const dialog = document.querySelector('[role="dialog"]');
      expect(dialog?.textContent).toContain('目标会员');
      expect(dialog?.textContent).not.toContain('目标部门');
    });

    await formApi.setValues({ userIds: ['1002'] });
    await nextTick();
    await modal.onConfirm();

    await vi.waitFor(() => expect(post).toHaveBeenCalledTimes(2));
    expect(post).toHaveBeenLastCalledWith(
      '/system/notification/push-targets',
      {
        deptIds: [],
        id: '7003',
        userIds: ['1002'],
      },
      { __session: signedInSession },
    );
  });
});

describe('通知日志详情：会员无账号时显示 -', () => {
  it('会员无账号显示 -，有账号的管理员与会员正常展示账号', async () => {
    get.mockResolvedValue({
      createTime: '2026-12-10T10:00:00',
      failCount: 0,
      finalDeliveredCount: 3,
      id: '6001',
      messages: [
        {
          createTime: '2026-12-10T10:00:01',
          id: '6101',
          nickname: '渡山',
          readStatus: false,
          userId: '1001',
          username: null,
          userType: 1,
        },
        {
          createTime: '2026-12-10T10:00:02',
          id: '6102',
          nickname: '渡山一号',
          readStatus: true,
          readTime: '2026-12-10T10:05:00',
          userId: '1002',
          username: 'member_li',
          userType: 1,
        },
        {
          createTime: '2026-12-10T10:00:03',
          id: '6103',
          nickname: '管理员',
          readStatus: true,
          readTime: '2026-12-10T10:06:00',
          userId: '2001',
          username: 'admin',
          userType: 2,
        },
      ],
      noticeId: '7001',
      noticeTitle: '测试通知',
      noticeType: 1,
      partialFailCount: 0,
      partialSkippedCount: 0,
      publisherInfo: {
        nickname: '运营',
        username: 'operator',
      },
      pushChannels: ['INTERNAL'],
      pushStatus: 1,
      pushTargetType: 2,
      skippedCount: 0,
      successCount: 3,
      targetDeptNames: [],
      targetUserIds: ['1001', '1002', '2001'],
      totalCount: 3,
      unknownCount: 0,
    });

    const { modal } = await mountModal(NoticeLogDetailModal);
    modal.setData({ id: '6001' }).open();

    await vi.waitFor(() => {
      const rows = document.querySelectorAll(
        '[role="dialog"] .el-table__body tbody tr',
      );
      expect(rows).toHaveLength(3);
    });

    const rows = [
      ...document.querySelectorAll('[role="dialog"] .el-table__body tbody tr'),
    ];
    const rowCells = rows.map((row) =>
      [...row.querySelectorAll('td')].map((cell) => cell.textContent?.trim()),
    );

    // 列顺序: 消息编号(0), 用户编号(1), 账号(2), 昵称(3), 用户类型(4)
    expect(rowCells[0]?.[2]).toBe('-');
    expect(rowCells[0]?.[3]).toBe('渡山');
    expect(rowCells[1]?.[2]).toBe('member_li');
    expect(rowCells[2]?.[2]).toBe('admin');
  });
});
