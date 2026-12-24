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

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { UserTypeEnum } from '#/constants/enums';
import { setupI18n } from '#/locales';
import { NotificationRuntime } from '#/services/notifications/runtime';
import { SessionCoordinator } from '#/services/session/coordinator';
import { usePushTargetFormSchema } from '#/views/system/notification/notice/data';
import PushTargetModal from '#/views/system/notification/notice/modules/push-target.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { get, post } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
}));

vi.mock('#/api/request', () => ({ requestClient: { get, post } }));

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  get.mockResolvedValue([]);
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

function createRuntimeFixture(recentLimit = 10) {
  let snapshot = {
    generation: 'g1',
    userId: '1' as null | string,
    token: 'token-1' as null | string,
  };
  const session = new SessionCoordinator({
    expire: async () => {},
    lock: (run) => run(),
    read: () => snapshot,
    refresh: async () => ({ accessToken: 'token-1', userId: '1' }),
    subscribe: () => () => {},
    write: (next) => {
      snapshot = { ...next };
    },
  });
  let unreadCount = 1;
  let unreadList = [
    {
      content: '<p>内容</p>',
      createTime: '2026-12-13T10:00:00Z',
      id: '101',
      isRead: false,
      title: '系统通知',
    },
  ];
  const runtime = new NotificationRuntime({
    pollIntervalMs: 120_000,
    ports: {
      list: async () => ({ items: unreadList, total: unreadList.length }),
      notify: vi.fn(),
      onError: vi.fn(),
      read: async () => {},
      readAll: async () => {},
      unread: async () => unreadCount,
    },
    recentLimit,
    session,
    storage: sessionStorage,
    storageKey: `notice-reconcile-${Math.random()}`,
  });
  onTestFinished(() => {
    runtime.dispose();
    session.dispose();
  });
  return {
    runtime,
    setServerState(
      nextUnreadCount: number,
      nextUnreadList: typeof unreadList,
    ) {
      unreadCount = nextUnreadCount;
      unreadList = nextUnreadList;
    },
  };
}

describe('站内信未读状态核对、最小权限选人与推送目标上限拦截', () => {
  it('刷新未读数为 0 或列表未截断时，核对并消除已读旧条目的未读标记且限制缓存窗口', async () => {
    const { runtime, setServerState } = createRuntimeFixture(3);

    await runtime.refresh();
    expect(runtime.unreadCount).toBe(1);
    expect(runtime.notifications.find((item) => item.id === '101')?.isRead).toBe(
      false,
    );

    // 模拟在站内信列表页完成单条已读后先同步再刷新
    runtime.syncRead(['101']);
    expect(runtime.unreadCount).toBe(0);
    expect(runtime.notifications.find((item) => item.id === '101')?.isRead).toBe(
      true,
    );

    // 模拟新来两条未读，服务端仅剩其中一条未读（列表未截断），刷新时缺席项自动置为已读
    setServerState(2, [
      {
        content: '<p>201</p>',
        createTime: '2026-12-13T10:01:00Z',
        id: '201',
        isRead: false,
        title: '通知201',
      },
      {
        content: '<p>202</p>',
        createTime: '2026-12-13T10:02:00Z',
        id: '202',
        isRead: false,
        title: '通知202',
      },
    ]);
    await runtime.refresh();
    expect(runtime.notifications.find((item) => item.id === '201')?.isRead).toBe(
      false,
    );

    setServerState(1, [
      {
        content: '<p>202</p>',
        createTime: '2026-12-13T10:02:00Z',
        id: '202',
        isRead: false,
        title: '通知202',
      },
    ]);
    await runtime.refresh();
    expect(runtime.notifications.find((item) => item.id === '201')?.isRead).toBe(
      true,
    );
    expect(runtime.notifications.find((item) => item.id === '202')?.isRead).toBe(
      false,
    );

    // 模拟其他标签全部已读后 refreshUnread 返回 0，本地所有旧未读标记均归零
    setServerState(0, []);
    await runtime.refreshUnread();
    expect(runtime.unreadCount).toBe(0);
    expect(runtime.notifications.every((item) => item.isRead)).toBe(true);
    expect(runtime.notifications.length).toBeLessThanOrEqual(3);
  });

  it('syncRead 收到重复消息编号时仅扣减一次未读数', async () => {
    const { runtime, setServerState } = createRuntimeFixture(5);
    setServerState(2, [
      {
        content: '<p>a</p>',
        createTime: '2026-12-13T10:00:00Z',
        id: '301',
        isRead: false,
        title: '消息A',
      },
      {
        content: '<p>b</p>',
        createTime: '2026-12-13T10:01:00Z',
        id: '302',
        isRead: false,
        title: '消息B',
      },
    ]);

    await runtime.refresh();
    expect(runtime.unreadCount).toBe(2);

    runtime.syncRead(['301', '301', '301']);
    expect(runtime.unreadCount).toBe(1);
    expect(runtime.notifications.find((item) => item.id === '301')?.isRead).toBe(
      true,
    );
    expect(runtime.notifications.find((item) => item.id === '302')?.isRead).toBe(
      false,
    );
  });

  it('员工通知推送选人走精简最小权限接口，且不支持的收件类型直接报错', async () => {
    expect(() => usePushTargetFormSchema(999)).toThrow();

    get.mockImplementation(async (url: string) => {
      if (url === '/system/user/simple-page') {
        return { items: [], total: 0 };
      }
      return [];
    });
    const schema = usePushTargetFormSchema(UserTypeEnum.ADMIN);
    const userField = schema.find((item) => item.fieldName === 'userIds');
    expect(userField).toBeDefined();
    const ports = (
      userField?.componentProps as {
        ports: {
          selected: (ids: string[], signal: AbortSignal) => Promise<unknown>;
          users: (
            query: {
              deptId?: string;
              keyword: string;
              page: number;
              pageSize: number;
            },
            signal: AbortSignal,
          ) => Promise<unknown>;
        };
      }
    ).ports;

    const controller = new AbortController();
    await ports.users(
      { deptId: undefined, keyword: '', page: 1, pageSize: 10 },
      controller.signal,
    );
    await ports.selected(['1'], controller.signal);

    const requestedUrls = get.mock.calls.map((call) => String(call[0]));
    expect(requestedUrls).toContain('/system/user/simple-page');
    expect(requestedUrls).toContain('/system/user/simple-list-by-ids');
    expect(requestedUrls).not.toContain('/system/user/page');
  });

  it('推送弹窗在目标用户超过 1000 或目标部门超过 100 时前端直接拦截且不拆分提交', async () => {
    const warningSpy = vi
      .spyOn(ElMessage, 'warning')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => warningSpy.mockRestore());

    const forms: FormApi[] = [];
    const origMount = FormApi.prototype.mount;
    const mountSpy = vi
      .spyOn(FormApi.prototype, 'mount')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!forms.includes(this)) forms.push(this);
        return origMount.apply(this, args);
      });
    onTestFinished(() => mountSpy.mockRestore());

    await initComponentAdapter();
    await initSetupVbenForm();
    const [Modal, modal] = useVbenModal({ connectedComponent: PushTargetModal });
    const app = createApp({ render: () => h(Modal) });
    app.use(ElLoading);
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });

    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    modal
      .setData({
        id: '7001',
        title: '批量推送上限校验',
        userType: UserTypeEnum.ADMIN,
      })
      .open();

    await vi.waitFor(
      () =>
        expect(forms.at(-1)?.getState().schema?.length).toBe(2),
      { timeout: 5000 },
    );
    const formApi = forms.at(-1)!;
    await nextTick();
    await nextTick();

    await formApi.setValues({
      deptIds: [],
      userIds: Array.from({ length: 1001 }, (_, i) => String(i + 1)),
    });
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(
      () =>
        expect(warningSpy).toHaveBeenCalledWith(expect.stringContaining('1000')),
      { timeout: 5000 },
    );
    expect(errorSpy).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();

    warningSpy.mockClear();
    await formApi.setValues({
      deptIds: Array.from({ length: 101 }, (_, i) => String(i + 1)),
      userIds: [],
    });
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(
      () =>
        expect(warningSpy).toHaveBeenCalledWith(expect.stringContaining('100')),
      { timeout: 5000 },
    );
    expect(errorSpy).not.toHaveBeenCalled();
    expect(post).not.toHaveBeenCalled();
  });
});
