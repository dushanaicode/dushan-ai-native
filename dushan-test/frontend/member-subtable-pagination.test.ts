import { createApp, h, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { ElMessage } from 'element-plus';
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

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { setupI18n } from '#/locales';
import MemberSegmentMembersModal from '#/views/member/segment/modules/members-modal.vue';
import MemberUserDetail from '#/views/member/user/modules/detail.vue';

import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const WAIT_TIMEOUT = 3000;
const TEST_TIMEOUT = 15_000;

function withTimeout<T>(
  promise: Promise<T>,
  label: string,
  ms = WAIT_TIMEOUT,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  return Promise.race([
    promise,
    new Promise<never>((_resolve, reject) => {
      timer = setTimeout(() => {
        reject(new Error(`等待超时（${ms}ms）：${label}`));
      }, ms);
    }),
  ]).finally(() => {
    if (timer !== undefined) {
      clearTimeout(timer);
    }
  });
}

function createDeferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

const api = vi.hoisted(() => ({
  confirm: vi.fn(),
  forceLogoutMemberDevice: vi.fn(),
  getMemberOnlineDevices: vi.fn(),
  getMemberAddressList: vi.fn(),
  getMemberExperienceRecordPage: vi.fn(),
  getMemberLevelRecordPage: vi.fn(),
  getMemberPointRecordPage: vi.fn(),
  getMemberSegmentUserIds: vi.fn(),
  getMemberSegmentUserPage: vi.fn(),
  getMemberSignInRecordPage: vi.fn(),
  getMemberUser: vi.fn(),
  getMemberUserCredentials: vi.fn(),
}));

vi.mock(
  '../../dushan-frontend/packages/effects/common-ui/src/index',
  async (importOriginal) => ({
    ...(await importOriginal<object>()),
    confirm: api.confirm,
  }),
);
vi.mock('#/api/member/user', () => ({
  forceLogoutMemberDevice: api.forceLogoutMemberDevice,
  getMemberOnlineDevices: api.getMemberOnlineDevices,
  getMemberUser: api.getMemberUser,
  getMemberUserCredentials: api.getMemberUserCredentials,
}));
vi.mock('#/api/member/sign-in-record', () => ({
  getMemberSignInRecordPage: api.getMemberSignInRecordPage,
}));
vi.mock('#/api/member/address', () => ({
  getMemberAddressList: api.getMemberAddressList,
}));
vi.mock('#/api/member/point-record', () => ({
  getMemberPointRecordPage: api.getMemberPointRecordPage,
}));
vi.mock('#/api/member/level-record', () => ({
  getMemberLevelRecordPage: api.getMemberLevelRecordPage,
}));
vi.mock('#/api/member/experience-record', () => ({
  getMemberExperienceRecordPage: api.getMemberExperienceRecordPage,
}));
vi.mock('#/api/member/segment', () => ({
  getMemberSegmentUserIds: api.getMemberSegmentUserIds,
  getMemberSegmentUserPage: api.getMemberSegmentUserPage,
}));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictData: () => undefined,
    getDictLabel: (_type: string, value: unknown) => String(value),
    getDictOptions: () => [],
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.clearAllMocks();
});

async function mountMemberDetailModal() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const pinia = createPinia();
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes([
    'member:point-record:query',
    'member:level-record:query',
    'member:experience-record:query',
    'member:sign-in-record:query',
    'member:user:query',
  ]);
  const [Modal, modal] = useVbenModal({ connectedComponent: MemberUserDetail });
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
  return { host, modal };
}

async function mountSegmentMembersModal(codes: string[] = []) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const [Modal, modal] = useVbenModal({
    connectedComponent: MemberSegmentMembersModal,
  });
  const app = createApp({ render: () => h(Modal) });
  const pinia = createPinia();
  useAccessStore(pinia).setAccessCodes(codes);
  app.use(pinia);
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

function getActivePageNumber(root: ParentNode): string | undefined {
  return root
    .querySelector<HTMLElement>('.el-pager li.is-active')
    ?.textContent?.trim();
}

function clickPageNumber(root: ParentNode, pageText: string) {
  const item = [...root.querySelectorAll<HTMLElement>('.el-pager li')].find(
    (node) => node.textContent?.trim() === pageText,
  );
  if (!item) {
    throw new Error(`找不到页码按钮 ${pageText}`);
  }
  item.click();
}

describe('会员详情子表与分群成员弹窗分页原子发布与防乱序', () => {
  it(
    '在线设备按会话展示，只读隐藏操作，确认后只踢选中会话并刷新',
    async () => {
      api.getMemberUser.mockResolvedValue({
        id: '1002',
        mobile: null,
        nickname: '会员乙',
        tagNames: [],
      });
      api.getMemberAddressList.mockResolvedValue([]);
      const device = {
        clientId: 'member',
        deviceName: 'Chrome',
        familyId: 'one',
        ipaddr: '127.0.0.1',
        loginTime: '2026-12-01T00:00:00Z',
      };
      api.getMemberOnlineDevices
        .mockResolvedValueOnce([device, { ...device, familyId: 'two' }])
        .mockResolvedValueOnce([device]);
      const confirmation = createDeferred<boolean>();
      api.confirm
        .mockReturnValueOnce(confirmation.promise)
        .mockResolvedValueOnce(true);
      api.forceLogoutMemberDevice.mockResolvedValue(true);

      const { modal } = await mountMemberDetailModal();
      modal.setData({ id: '1002' }).open();
      await vi.waitFor(() =>
        expect(document.querySelector('#tab-devices')).toBeTruthy(),
      );
      expect(api.getMemberOnlineDevices).not.toHaveBeenCalled();
      document.querySelector<HTMLElement>('#tab-devices')!.click();
      const rows = () => document.querySelectorAll('#pane-devices tbody tr');
      const buttons = () =>
        document.querySelectorAll<HTMLButtonElement>(
          '#pane-devices tbody button',
        );
      await vi.waitFor(() => expect(rows()).toHaveLength(2));
      expect(api.getMemberOnlineDevices).toHaveBeenCalledWith('1002', {
        signal: expect.any(AbortSignal),
      });
      expect(rows()[0]!.textContent).toContain(device.ipaddr);
      expect(buttons()).toHaveLength(0);
      useAccessStore().setAccessCodes([
        'member:user:query',
        'member:user:update',
      ]);
      await vi.waitFor(() => expect(buttons()).toHaveLength(2));
      buttons()[1]!.click();
      await nextTick();
      expect(api.confirm).toHaveBeenCalledOnce();
      expect(buttons()[1]!.disabled).toBe(true);
      confirmation.reject(new Error('cancel'));
      await vi.waitFor(() => expect(buttons()[1]!.disabled).toBe(false));
      expect(api.forceLogoutMemberDevice).not.toHaveBeenCalled();
      buttons()[1]!.click();
      await vi.waitFor(() => {
        expect(api.confirm).toHaveBeenCalledTimes(2);
        expect(api.forceLogoutMemberDevice).toHaveBeenCalledExactlyOnceWith(
          '1002',
          'two',
        );
        expect(rows()).toHaveLength(1);
      });
      expect(api.getMemberOnlineDevices).toHaveBeenCalledTimes(2);
    },
    TEST_TIMEOUT,
  );

  it(
    '按会员编号懒加载签到分页与凭证，展示零奖励、脱敏号和未设置状态',
    async () => {
      const mobile = ['138', '0000', '1234'].join('');
      api.getMemberUser.mockResolvedValue({
        id: '1002',
        mobile,
        nickname: '会员乙',
        tagNames: [],
      });
      api.getMemberAddressList.mockResolvedValue([]);
      api.getMemberSignInRecordPage.mockImplementation(async ({ page }) => ({
        items: [
          {
            createTime: '2026-12-01T00:00:00',
            day: page,
            experience: 0,
            point: 42,
          },
        ],
        total: 11,
      }));
      api.getMemberUserCredentials.mockResolvedValue({
        identities: [
          { identityType: 1, mobile: '138****1234', verified: true },
        ],
        passwordSet: false,
      });

      const { modal } = await mountMemberDetailModal();
      modal.setData({ id: '1002' }).open();
      await vi.waitFor(
        () => expect(document.querySelector('#tab-signIn')).toBeTruthy(),
        { timeout: WAIT_TIMEOUT },
      );
      expect(api.getMemberSignInRecordPage).not.toHaveBeenCalled();
      expect(api.getMemberUserCredentials).not.toHaveBeenCalled();
      document.querySelector<HTMLElement>('#tab-signIn')!.click();
      await vi.waitFor(() => expect(getActivePageNumber(document)).toBe('1'));
      const cells = document.querySelectorAll('#pane-signIn tbody td');
      expect(
        [...cells].slice(-3).map((cell) => cell.textContent?.trim()),
      ).toEqual(['1', '42', '0']);
      clickPageNumber(document, '2');
      await vi.waitFor(() =>
        expect(api.getMemberSignInRecordPage).toHaveBeenLastCalledWith(
          { page: 2, pageSize: 10, userId: '1002' },
          { signal: expect.any(AbortSignal) },
        ),
      );
      document.querySelector<HTMLElement>('#tab-credentials')!.click();
      await vi.waitFor(() =>
        expect(
          document.querySelector('#pane-credentials')?.textContent,
        ).toContain('未设置'),
      );
      expect(api.getMemberUserCredentials).toHaveBeenCalledWith('1002', {
        signal: expect.any(AbortSignal),
      });
      expect(
        document.querySelector('#pane-credentials')?.textContent,
      ).toContain('138****1234');
      expect(document.body.textContent).not.toContain(mobile);
    },
    TEST_TIMEOUT,
  );

  it(
    '有会员查询权限时直接显示分群分页返回的昵称和脱敏手机号',
    async () => {
      api.getMemberSegmentUserPage.mockResolvedValue({
        items: [
          { id: '1234', mobile: '138****1234', nickname: '会员丙', status: 1 },
        ],
        total: 1,
      });
      const { modal } = await mountSegmentMembersModal(['member:user:query']);
      modal
        .setData({ id: 'seg-c', lastCalculateTime: null, name: '分群C' })
        .open();
      await vi.waitFor(
        () => expect(document.body.textContent).toContain('会员丙'),
        { timeout: WAIT_TIMEOUT },
      );
      expect(document.body.textContent).toContain('138****1234');
      expect(api.getMemberSegmentUserPage).toHaveBeenCalledTimes(1);
      expect(api.getMemberSegmentUserIds).not.toHaveBeenCalled();
    },
    TEST_TIMEOUT,
  );

  it(
    '会员详情积分记录翻页失败保留原页码与数据、先发后到与末次失败不回写旧响应、真实越界自动拉回有效页',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      api.getMemberUser.mockResolvedValue({
        avatar: null,
        createTime: '2026-12-01T00:00:00',
        id: '1001',
        mobile: '13800138000',
        nickname: '会员甲',
        point: 100,
        registerTerminal: 20,
        status: 1,
        tagIds: [],
        tagNames: [],
        username: 'member_a',
      });
      api.getMemberAddressList.mockResolvedValue([]);

      const page2Slow = createDeferred<{ items: any[]; total: number }>();
      const page3Fast = createDeferred<{ items: any[]; total: number }>();
      const page2Second = createDeferred<{ items: any[]; total: number }>();
      const page1Fail = createDeferred<{ items: any[]; total: number }>();

      let pointCall = 0;
      api.getMemberPointRecordPage.mockImplementation(async ({ page }) => {
        pointCall += 1;
        if (pointCall === 1) {
          expect(page).toBe(1);
          return {
            items: [
              {
                action: 1,
                bizType: 1,
                createTime: '2026-12-01T00:00:00',
                id: 'pt-1',
                point: 10,
                title: '第一页积分记录',
                totalPoint: 10,
              },
            ],
            total: 30,
          };
        }
        if (pointCall === 2) {
          expect(page).toBe(2);
          throw new Error('page 2 failed');
        }
        if (pointCall === 3) {
          expect(page).toBe(2);
          return page2Slow.promise;
        }
        if (pointCall === 4) {
          expect(page).toBe(3);
          return page3Fast.promise;
        }
        if (pointCall === 5) {
          expect(page).toBe(2);
          return page2Second.promise;
        }
        if (pointCall === 6) {
          expect(page).toBe(1);
          return page1Fail.promise;
        }
        if (pointCall === 7) {
          // 真实越界：点第 2 页时总数已缩减为 5（每页 10 条仅 1 页）
          expect(page).toBe(2);
          return { items: [], total: 5 };
        }
        expect(page).toBe(1);
        return {
          items: [
            {
              action: 1,
              bizType: 1,
              createTime: '2026-12-04T00:00:00',
              id: 'pt-recovered-1',
              point: 5,
              title: '越界拉回后的第一页记录',
              totalPoint: 5,
            },
          ],
          total: 5,
        };
      });

      const { modal } = await mountMemberDetailModal();
      modal.setData({ id: '1001' }).open();
      await vi.dynamicImportSettled();

      await vi.waitFor(
        () => {
          expect(api.getMemberAddressList).toHaveBeenCalledWith(
            '1001',
            expect.objectContaining({ signal: expect.any(AbortSignal) }),
          );
          expect(document.body.textContent).toContain('会员甲');
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 切到积分记录页签
      const pointTab = [
        ...document.querySelectorAll<HTMLElement>('.el-tabs__item'),
      ].find((node) => node.textContent?.includes('积分记录'))!;
      pointTab.click();

      await vi.waitFor(
        () => {
          expect(document.body.textContent).toContain('第一页积分记录');
          expect(getActivePageNumber(document)).toBe('1');
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 1. 第 2 页失败：页码仍保持 1，仍显示第一页数据
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => expect(api.getMemberPointRecordPage).toHaveBeenCalledTimes(2),
        { timeout: WAIT_TIMEOUT },
      );
      await nextTick();
      expect(getActivePageNumber(document)).toBe('1');
      expect(document.body.textContent).toContain('第一页积分记录');

      // 2. 先发后到：先点第 2 页（慢），再点第 3 页（快）
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => expect(api.getMemberPointRecordPage).toHaveBeenCalledTimes(3),
        { timeout: WAIT_TIMEOUT },
      );
      clickPageNumber(document, '3');
      await vi.waitFor(
        () => expect(api.getMemberPointRecordPage).toHaveBeenCalledTimes(4),
        { timeout: WAIT_TIMEOUT },
      );

      page3Fast.resolve({
        items: [
          {
            action: 1,
            bizType: 1,
            createTime: '2026-12-03T00:00:00',
            id: 'pt-3',
            point: 30,
            title: '第三页积分记录',
            totalPoint: 30,
          },
        ],
        total: 30,
      });
      await vi.waitFor(
        () => {
          expect(document.body.textContent).toContain('第三页积分记录');
          expect(getActivePageNumber(document)).toBe('3');
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 第 2 页晚到不得覆盖第 3 页
      page2Slow.resolve({
        items: [
          {
            action: 1,
            bizType: 1,
            createTime: '2026-12-02T00:00:00',
            id: 'pt-2-stale',
            point: 20,
            title: '过期第二页记录',
            totalPoint: 20,
          },
        ],
        total: 30,
      });
      await nextTick();
      await nextTick();
      expect(getActivePageNumber(document)).toBe('3');
      expect(document.body.textContent).toContain('第三页积分记录');
      expect(document.body.textContent).not.toContain('过期第二页记录');

      // 3. 末次请求失败后，更早请求的晚到成功同样不得覆盖当前已提交页（第 3 页）
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => expect(api.getMemberPointRecordPage).toHaveBeenCalledTimes(5),
        { timeout: WAIT_TIMEOUT },
      );
      clickPageNumber(document, '1');
      await vi.waitFor(
        () => expect(api.getMemberPointRecordPage).toHaveBeenCalledTimes(6),
        { timeout: WAIT_TIMEOUT },
      );

      page1Fail.reject(new Error('page 1 failed'));
      await nextTick();
      page2Second.resolve({
        items: [
          {
            action: 1,
            bizType: 1,
            createTime: '2026-12-02T00:00:00',
            id: 'pt-2-late',
            point: 20,
            title: '早发晚到第二页',
            totalPoint: 20,
          },
        ],
        total: 30,
      });
      await nextTick();
      await nextTick();
      expect(getActivePageNumber(document)).toBe('3');
      expect(document.body.textContent).toContain('第三页积分记录');
      expect(document.body.textContent).not.toContain('早发晚到第二页');

      // 4. 真实越界空页（第 2 页返回 items=[], total=5）：自动回落到第 1 页并渲染第 1 页数据
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => {
          expect(api.getMemberPointRecordPage).toHaveBeenCalledTimes(8);
          expect(document.body.textContent).toContain('越界拉回后的第一页记录');
        },
        { timeout: WAIT_TIMEOUT },
      );
    },
    TEST_TIMEOUT,
  );

  it(
    '分群成员弹窗翻页失败保留原页码与数据、先发后到不污染、真实越界自动拉回第 1 页且重开隔离旧响应',
    async () => {
      const errorSpy = vi
        .spyOn(ElMessage, 'error')
        .mockImplementation(() => ({ close: vi.fn() }) as any);
      onTestFinished(() => errorSpy.mockRestore());

      const page2Slow = createDeferred<{ items: string[]; total: number }>();
      const page3Fast = createDeferred<{ items: string[]; total: number }>();
      const segASlow = createDeferred<{ items: string[]; total: number }>();

      let callCount = 0;
      api.getMemberSegmentUserIds.mockImplementation(async ({ id, page }) => {
        callCount += 1;
        if (id === 'seg-b') {
          return { items: ['member-b-1'], total: 1 };
        }
        if (callCount === 1) {
          return { items: ['member-101'], total: 60 };
        }
        if (callCount === 2) {
          throw new Error('page 2 failed');
        }
        if (callCount === 3) {
          return page2Slow.promise;
        }
        if (callCount === 4) {
          return page3Fast.promise;
        }
        if (callCount === 5) {
          // 真实越界空页：page=2、PAGE_SIZE=20 但总数已缩减为 5
          expect(page).toBe(2);
          return { items: [], total: 5 };
        }
        if (callCount === 6) {
          // 自动拉回第 1 页并恢复数据（total=60 以继续验证重开隔离）
          expect(page).toBe(1);
          return { items: ['member-recovered-1'], total: 60 };
        }
        return segASlow.promise;
      });

      const { modal } = await mountSegmentMembersModal();
      modal
        .setData({
          id: 'seg-a',
          lastCalculateTime: null,
          name: '高价值分群',
        })
        .open();
      await vi.dynamicImportSettled();

      await vi.waitFor(
        () => {
          expect(document.body.textContent).toContain('member-101');
          expect(getActivePageNumber(document)).toBe('1');
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 1. 第 2 页失败：页码保持 1，行保持 member-101
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => expect(api.getMemberSegmentUserIds).toHaveBeenCalledTimes(2),
        { timeout: WAIT_TIMEOUT },
      );
      await nextTick();
      expect(getActivePageNumber(document)).toBe('1');
      expect(document.body.textContent).toContain('member-101');

      // 2. 先发后到：先点 2（慢），再点 3（快）
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => expect(api.getMemberSegmentUserIds).toHaveBeenCalledTimes(3),
        { timeout: WAIT_TIMEOUT },
      );
      clickPageNumber(document, '3');
      await vi.waitFor(
        () => expect(api.getMemberSegmentUserIds).toHaveBeenCalledTimes(4),
        { timeout: WAIT_TIMEOUT },
      );

      page3Fast.resolve({ items: ['member-301'], total: 60 });
      await vi.waitFor(
        () => {
          expect(document.body.textContent).toContain('member-301');
          expect(getActivePageNumber(document)).toBe('3');
        },
        { timeout: WAIT_TIMEOUT },
      );

      page2Slow.resolve({ items: ['member-201-stale'], total: 60 });
      await nextTick();
      await nextTick();
      expect(getActivePageNumber(document)).toBe('3');
      expect(document.body.textContent).toContain('member-301');
      expect(document.body.textContent).not.toContain('member-201-stale');

      // 3. 真实越界空页（page=2、PAGE_SIZE=20、total=5）：自动回落第 1 页并加载有效行
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => {
          expect(api.getMemberSegmentUserIds).toHaveBeenCalledTimes(6);
          expect(document.body.textContent).toContain('member-recovered-1');
          expect(getActivePageNumber(document)).toBe('1');
        },
        { timeout: WAIT_TIMEOUT },
      );

      // 4. 关闭并重开另一个分群：旧分群在途响应晚到不得污染新分群
      clickPageNumber(document, '2');
      await vi.waitFor(
        () => expect(api.getMemberSegmentUserIds).toHaveBeenCalledTimes(7),
        { timeout: WAIT_TIMEOUT },
      );
      await withTimeout(modal.close(), 'close segment members modal');
      modal
        .setData({
          id: 'seg-b',
          lastCalculateTime: null,
          name: '新分群B',
        })
        .open();
      await vi.waitFor(
        () => expect(document.body.textContent).toContain('member-b-1'),
        { timeout: WAIT_TIMEOUT },
      );

      segASlow.resolve({ items: ['member-a-late'], total: 60 });
      await nextTick();
      await nextTick();
      expect(document.body.textContent).toContain('member-b-1');
      expect(document.body.textContent).not.toContain('member-a-late');
    },
    TEST_TIMEOUT,
  );
});
