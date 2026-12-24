import type { Component } from 'vue';

import type { PayDemoOrderApi } from '#/api/pay/demo-order';
import type { PayOrderApi } from '#/api/pay/order';

import { createApp, defineComponent, h, nextTick, shallowRef } from 'vue';

import { loadLocaleMessages } from '@vben/locales';
import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm, useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { parseFen } from '#/api/crm/receivable';
import { getAppPage } from '#/api/pay/app';
import { getChannelPage } from '#/api/pay/channel';
import { getDemoOrderPage } from '#/api/pay/demo-order';
import { getNoticePage } from '#/api/pay/notice';
import { getOrderPage } from '#/api/pay/order';
import { getRefundPage } from '#/api/pay/refund';
import { newRequestKey } from '#/api/pay/types';
import { $t, setupI18n } from '#/locales';
import AppPage from '#/views/pay/app/index.vue';
import AppForm from '#/views/pay/app/modules/form.vue';
import {
  useGridColumns as channelColumns,
  useGridFormSchema as channelFilters,
  useFormSchema as channelForm,
} from '#/views/pay/channel/data';
import ChannelPage from '#/views/pay/channel/index.vue';
import {
  canMark,
  canRefund,
  useGridColumns as demoColumns,
  useFormSchema as demoForm,
} from '#/views/pay/demo-order/data';
import Demo from '#/views/pay/demo-order/index.vue';
import DemoForm from '#/views/pay/demo-order/modules/form.vue';
import Notice from '#/views/pay/notice/index.vue';
import {
  useGridColumns as orderColumns,
  useGridFormSchema as orderFilters,
} from '#/views/pay/order/data';
import {
  appDetail,
  demoAppId,
  memberColumn,
  memberDetail,
  mockAttempt,
  money,
  time,
  tradeAppId,
  validId,
} from '#/views/pay/order/fields';
import Order from '#/views/pay/order/index.vue';
import * as operation from '#/views/pay/order/operation';
import {
  refundable,
  useGridColumns as refundColumns,
} from '#/views/pay/refund/data';
import Refund from '#/views/pay/refund/index.vue';
import RefundForm from '#/views/pay/refund/modules/form.vue';

import en from '../../dushan-frontend/apps/web-ele/src/locales/langs/en-US/pay.json';
import zh from '../../dushan-frontend/apps/web-ele/src/locales/langs/zh-CN/pay.json';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';
import admin from '../module_pay/contracts/admin.json';
import edges from '../module_pay/contracts/edges.json';
import states from '../module_pay/contracts/states.json';

const requestClient = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient }));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
const refresh = vi.fn();
const gridSetup = vi.fn();
const row = shallowRef<object>({});
vi.mock('#/adapter/vxe-table', async () => {
  const { default: TableAction } =
    await import('#/components/table-action/table-action.vue');
  return {
    ACTION_ICON: { ADD: '' },
    TableAction,
    useVbenVxeGrid: (options: unknown) => [
      defineComponent({
        setup(_props, { slots }) {
          gridSetup(options);
          return () =>
            h('div', [
              slots['toolbar-tools'] ? slots['toolbar-tools']() : null,
              slots.actions!({ row: row.value }),
            ]);
        },
      }),
      { query: refresh },
    ],
  };
});
function sample(path: string) {
  const record = admin.find((item) => item.path === '/admin-api/pay/' + path);
  if (!record) throw new Error(path);
  return record;
}
const waiting = sample('demo-order/get').response
  .data as PayDemoOrderApi.RespVO;
const paid = sample('demo-order/mock-pay').response
  .data as PayDemoOrderApi.RespVO;
// 支付合同以最大长整型演示 ID 编码，应用判断使用初始化数据中的真实种子 ID。
const detail = {
  ...sample('order/get').response.data,
  appId: demoAppId,
} as PayOrderApi.Detail;
const allCodes = [...new Set(admin.flatMap((t) => t.permissions))];
beforeEach(() => {
  vi.resetAllMocks();
  setActivePinia(createPinia());
});
async function mount(component: Component, permissions: string[]) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const pinia = createPinia();
  setActivePinia(pinia);
  const store = useAccessStore(pinia);
  store.setAccessCodes(permissions);
  const app = createApp(component);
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
  return { host, store };
}
async function openForm(component: Component, target: object) {
  const [Form, modal] = useVbenModal({
    connectedComponent: component,
    destroyOnClose: true,
  });
  await mount({ render: () => h(Form) }, allCodes);
  modal.setData(target).open();
  await vi.waitFor(
    () => expect(modal.store.state.confirmDisabled).toBe(false),
    { timeout: 5000 },
  );
  return modal;
}

describe('支付管理契约', () => {
  it('六个分页保留空列表、长编号、false 和 UTC 双参数', async () => {
    const queries = {
      app: getAppPage,
      channel: getChannelPage,
      order: getOrderPage,
      refund: getRefundPage,
      notice: getNoticePage,
      'demo-order': getDemoOrderPage,
    };
    for (const [page, query] of Object.entries(queries)) {
      const { request, response } = sample(page + '/page');
      requestClient.get.mockResolvedValueOnce(response.data);
      const args = request as { page: number; pageSize: number };
      await expect(query(args)).resolves.toEqual(response.data);
      expect(requestClient.get).toHaveBeenLastCalledWith(
        '/pay/' + page + '/page',
        {
          params: request,
          paramsSerializer: 'repeat',
        },
      );
      const empty =
        page === 'channel'
          ? { ...edges.emptyPage.data, availableProducts: [] }
          : edges.emptyPage.data;
      requestClient.get.mockResolvedValueOnce(empty);
      await expect(query(args)).resolves.toEqual(empty);
    }
  });

  it('双语词条覆盖所有页面状态、产品、原因及四种执行结果', () => {
    expect(Object.keys(zh).toSorted()).toEqual(Object.keys(en).toSorted());
    for (const group of [
      states.OrderState,
      states.AttemptState,
      states.RefundState,
      states.NoticeState,
      states.ReceiptDisposition,
      states.Product,
      states.Provider,
      states.RefundReason,
      states.TransactionOutcome,
      states.Status,
      states.EventType,
      [true, false],
    ]) {
      for (const key of group) {
        expect(zh).toHaveProperty(String(key));
        expect(en).toHaveProperty(String(key));
      }
    }
  });
  it('十进制金额精确往返，非法元输入与非整数分在入口失败', () => {
    for (const n of [...edges.validAmounts, 29, 12_345])
      expect(parseFen(money(n))).toBe(n);
    expect(money(1)).toBe('0.01');
    expect(money(9_999_999_999)).toBe('99999999.99');
    for (const amount of edges.invalidAmounts) {
      // JSON 解码后 1.0 与整数 1 等值，不能靠 JS 数值区分。
      if (amount !== 1) expect(() => money(amount as number)).toThrow();
    }
    const rules = demoForm().map(
      (f) => f.rules as { safeParse: (value: unknown) => { success: boolean } },
    );
    for (const value of ['0', '-1', '1.001', '1e2', '100000000', ''])
      expect(rules[2]!.safeParse(value).success).toBe(false);
    for (const id of edges.invalidIds)
      expect(rules[0]!.safeParse(id).success).toBe(false);
    for (const id of edges.validIds) expect(validId(id)).toBe(true);
    for (const text of ['  ', 'x'.repeat(128)])
      expect(rules[1]!.safeParse(text).success).toBe(false);
    expect(time(null)).toBe('—');
    for (const t of edges.validTimes)
      expect(time(t)).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);
  });
  it.each([
    ['支付订单', orderFilters],
    ['支付渠道', () => channelFilters(shallowRef([]))],
  ] as const)('%s 仅有应用查询权限时按应用名选择编号', async (_, filters) => {
    useAccessStore().setAccessCodes(
      allCodes.filter((c) => c !== 'pay:app:query'),
    );
    expect(filters().map((field) => field.fieldName)).not.toContain('appId');
    expect(requestClient.get).not.toHaveBeenCalled();

    const app = { id: '790864214566408192', name: '门店收款' };
    requestClient.get.mockResolvedValueOnce({ items: [app], total: 1 });
    let form!: ReturnType<typeof useVbenForm>[1];
    const { host } = await mount(
      {
        setup() {
          const schema = filters().filter(
            (field) => field.fieldName === 'appId',
          );
          const [Form, api] = useVbenForm({
            schema,
            showDefaultActions: false,
          });
          form = api;
          return () => h(Form);
        },
      },
      allCodes,
    );
    await vi.waitFor(
      () => expect(host.querySelector('.el-select__wrapper')).not.toBeNull(),
      { timeout: 5000 },
    );
    host.querySelector<HTMLElement>('.el-select__wrapper')!.click();
    const option = await vi.waitFor(() => {
      const item = document.querySelector<HTMLElement>(
        '.el-select-dropdown__item',
      );
      expect(item?.textContent).toContain(app.name);
      return item!;
    });
    option.click();
    await nextTick();
    expect(await form.getValues()).toEqual({ appId: app.id });
    expect(requestClient.get).toHaveBeenCalledExactlyOnceWith(
      '/pay/app/page',
      expect.objectContaining({ params: { page: 1, pageSize: 100 } }),
    );
  });

  it('表格与详情使用返回的应用名和会员昵称', async () => {
    row.value = waiting;
    await mount(Demo, allCodes);
    for (const columns of [orderColumns(), refundColumns(), channelColumns()]) {
      const fields = columns!.map((col) => col.field);
      expect(fields).toContain('appName');
      expect(fields).not.toContain('appId');
    }
    for (const columns of [orderColumns(), refundColumns(), demoColumns()]) {
      const fields = columns!.map((col) => col.field);
      expect(fields).toContain('memberNickname');
      expect(fields).not.toContain('memberId');
    }
    const app = appDetail().content;
    const member = memberDetail().content;
    if (typeof app !== 'function' || typeof member !== 'function')
      throw new TypeError('description');
    expect(app({ appId: '198', appName: '门店收款' })).toBe(
      $t('pay.nameWithId', ['门店收款', '198']),
    );
    expect(memberColumn().formatter({ cellValue: null })).toBe(
      $t('pay.noNickname'),
    );
    expect(memberColumn().formatter({ cellValue: '渡山' })).toBe('渡山');
    expect(member({ memberNickname: null, memberId: waiting.memberId })).toBe(
      $t('pay.nameWithId', [$t('pay.noNickname'), waiting.memberId]),
    );
  });

  it('渠道仅显示掩码，轮换仅录入部署别名', () => {
    const channel = sample('channel/get').response.data;
    expect(channel.merchantMask).toBe('M**K');
    expect(channel.gatewayAppMask).toBe('M**K');
    const fields = channelColumns()!.map((col) => col.field);
    expect(fields).toEqual(
      expect.arrayContaining(['merchantMask', 'gatewayAppMask']),
    );
    expect(fields).not.toContain('credentialRef');
    const form = channelForm([], [], true);
    expect(form.map((f) => f.fieldName)).toEqual(['credentialRef']);
    const alias = form[0]!.rules as {
      safeParse: (value: string) => { success: boolean };
    };
    expect(alias.safeParse('LOCAL_MOCK').success).toBe(true);
    for (const value of ['', '-abc', 'a b', 'a'.repeat(65)])
      expect(alias.safeParse(value).success).toBe(false);
  });
  it('仅在隔离模拟尝试可标记，通知完成且未退才允许退款', () => {
    expect(canMark(waiting)).toBe(true);
    for (const change of [
      { product: 'WX_NATIVE' as const },
      { product: 'ALI_PC' as const },
      { canMockPay: false },
      { attemptId: null },
      { reviewRequired: true },
      { orderState: 'CLOSING' as const },
    ])
      expect(canMark({ ...waiting, ...change })).toBe(false);
    expect(canRefund(paid)).toBe(true);
    for (const change of [
      { paid: false },
      { refunded: true },
      { canRefund: false },
      { reviewRequired: true },
      { refundId: '1' },
      { orderState: 'REFUNDING' as const },
    ])
      expect(canRefund({ ...paid, ...change })).toBe(false);
    expect(refundable(detail)).toBe(true);
    for (const change of [
      { receipts: [] },
      { amountFen: 1 },
      { receipts: [...detail.receipts, ...detail.receipts] },
      { reviewRequired: true },
      {
        refund: sample('demo-order/refund').response.data as NonNullable<
          PayOrderApi.Detail['refund']
        >,
      },
    ])
      expect(refundable({ ...detail, ...change })).toBe(false);
    const keys = [newRequestKey(), newRequestKey()];
    expect(keys[0]).not.toBe(keys[1]);
    expect(keys[0]).toMatch(/^[A-F0-9]{32}$/);
  });
  it('写入要求完整权限组合，任意缺一项时拒绝', () => {
    const store = useAccessStore();
    for (const { permissions } of admin.filter((x) => x.method !== 'GET')) {
      const [query, ...actions] = permissions;
      const can = operation.usePayAccess(query!);
      store.setAccessCodes(permissions);
      expect(can(...actions)).toBe(true);
      for (const missing of permissions) {
        store.setAccessCodes(permissions.filter((p) => p !== missing));
        expect(can(...actions)).toBe(false);
      }
    }
  });
  it('区分版本冲突、结果未知和明确拒绝', () => {
    for (const { name, response } of edges.errors) {
      const error = new BusinessError(response, {});
      expect(operation.isConflict(error)).toBe(name === 'VERSION_CONFLICT');
      expect(operation.needsVerification(error)).toBe(
        name === 'RESULT_UNKNOWN',
      );
    }
    expect(operation.needsVerification(new Error('offline'))).toBe(true);
  });
});

describe('支付管理交互', () => {
  it('支付应用详情弹窗显示中英文标题', async () => {
    row.value = sample('app/get').response.data;
    requestClient.get.mockResolvedValueOnce(row.value);
    const { host } = await mount(AppPage, allCodes);
    const button = [...host.querySelectorAll('button')].find((item) =>
      item.textContent.includes($t('pay.detail')),
    )!;
    button.click();
    const title = () =>
      document.querySelector('[role="dialog"] h2')?.textContent.trim();
    await vi.waitFor(() => expect(title()).toBe('支付应用详情'));
    onTestFinished(() => loadLocaleMessages('zh-CN'));
    await loadLocaleMessages('en-US');
    await vi.waitFor(() => expect(title()).toBe('Payment app details'));
  });

  it.each([
    ['app', AppPage],
    ['channel', ChannelPage],
    ['order', Order],
    ['refund', Refund],
    ['notice', Notice],
    ['demo-order', Demo],
  ] as const)(
    '%s 查询被拒时隐藏旧数据，网络失败允许重试',
    async (page, component) => {
      row.value = sample(page + '/get').response.data;
      const { host } = await mount(component, allCodes);
      const query =
        gridSetup.mock.calls[0][0].gridOptions.proxyConfig.ajax.query;
      const load = () => query({ page: { currentPage: 1, pageSize: 10 } }, {});
      const offline = new Error('offline');
      requestClient.get.mockRejectedValueOnce(offline);
      await expect(load()).rejects.toBe(offline);
      expect(host.textContent).toContain($t('pay.detail'));

      const denied = new BusinessError(
        { code: 1_004_007, data: null, error: null, message: '权限不足' },
        {},
      );
      requestClient.get.mockRejectedValueOnce(denied);
      await expect(load()).rejects.toBe(denied);
      await nextTick();
      expect(host.textContent).toContain($t('pay.denied'));
      expect(host.textContent).not.toContain($t('pay.detail'));
    },
  );

  it.each([
    ['app', AppPage, 'edit', {}],
    ['channel', ChannelPage, 'rotate', {}],
    ['order', Order, 'close', { state: 'OPEN', appId: demoAppId }],
    ['refund', Refund, 'retry', { state: 'FAILED', appId: demoAppId }],
    ['notice', Notice, 'retryNotice', { state: 'DEAD' }],
    ['demo-order', Demo, 'mock', {}],
  ] as const)(
    '%s 的写按钮按权限和状态显示，撤权后消失',
    async (page, component, action, overrides) => {
      row.value = { ...sample(page + '/get').response.data, ...overrides };
      const query = 'pay:' + page + ':query';
      const { host, store } = await mount(component, [query]);
      expect(host.textContent).toContain($t('pay.detail'));
      expect(host.textContent).not.toContain($t('pay.' + action));
      store.setAccessCodes(allCodes);
      await nextTick();
      expect(host.textContent).toContain($t('pay.' + action));
      if (page === 'channel') {
        store.setAccessCodes(allCodes.filter((c) => c !== 'pay:app:query'));
        await nextTick();
        expect(host.textContent).not.toContain($t('pay.rotate'));
        expect(host.textContent).not.toContain($t('pay.bind'));
        expect(host.textContent).toContain($t('pay.disable'));
      }
      if (page === 'demo-order') {
        row.value = paid;
        await nextTick();
        expect(host.textContent).not.toContain($t('pay.mock'));
        expect(host.textContent).toContain($t('pay.refundCreate'));
        store.setAccessCodes(allCodes.filter((c) => c !== 'pay:refund:query'));
        await nextTick();
        expect(host.textContent).not.toContain($t('pay.refundCreate'));
      }
      if (page === 'refund') {
        row.value = { ...row.value, state: 'UNKNOWN' };
        await nextTick();
        expect(host.textContent).not.toContain($t('pay.retry'));
        expect(host.textContent).toContain($t('pay.refundSync'));
      }
      store.setAccessCodes(allCodes.filter((c) => c !== query));
      await nextTick();
      expect(host.textContent).toContain($t('pay.denied'));
      expect(host.textContent).not.toContain($t('pay.detail'));
    },
  );
  it.each([
    ['order', Order, 'OPEN', 'close', 'tradeOrder'],
    ['refund', Refund, 'FAILED', 'retry', 'tradeRefund'],
  ] as const)(
    '商城 %s 不显示支付侧直接写入入口',
    async (page, component, state, action, guide) => {
      row.value = {
        ...sample(page + '/get').response.data,
        appId: tradeAppId,
        state,
      };
      const { host } = await mount(component, allCodes);
      expect(host.textContent).not.toContain($t('pay.' + action));
      expect(host.textContent).toContain($t('pay.' + guide));
      expect(refundable({ ...detail, appId: tradeAppId })).toBe(false);
      expect(refundable({ ...detail, appId: '123' })).toBe(false);
    },
  );
  it('模拟收款仅限商城最新有效的模拟尝试', () => {
    const expiresAt = '2099-01-01T00:00:00';
    const attempt = {
      ...detail.attempts[0]!,
      expiresAt,
      seqNo: 1,
      product: 'MOCK' as const,
      state: 'WAITING' as const,
    };
    const open = {
      ...detail,
      appId: tradeAppId,
      expiresAt,
      state: 'OPEN' as const,
      attempts: [attempt],
      attemptCount: 1,
    };
    expect(mockAttempt(open)).toEqual(attempt);
    for (const change of [
      { appId: demoAppId },
      { attemptCount: 2 },
      { reviewRequired: true },
      { expiresAt: '2001-01-01T00:00:00' },
      { attempts: [{ ...attempt, product: 'WX_NATIVE' as const }] },
    ]) {
      expect(mockAttempt({ ...open, ...change })).toBeUndefined();
    }
  });
  it('退款重试结果未明时只触发查询，不重发资金请求', async () => {
    row.value = {
      ...sample('refund/get').response.data,
      appId: demoAppId,
      state: 'FAILED',
    };
    const { host } = await mount(Refund, allCodes);
    const confirm = vi.spyOn(operation, 'confirmed').mockResolvedValue(true);
    onTestFinished(() => confirm.mockRestore());
    const unknown = edges.errors.find((x) => x.name === 'RESULT_UNKNOWN')!;
    requestClient.post.mockRejectedValueOnce(
      new BusinessError(unknown.response, {}),
    );
    const button = [...host.querySelectorAll('button')].find((x) =>
      x.textContent.includes($t('pay.retry')),
    )!;
    button.click();
    await vi.waitFor(() => expect(refresh).toHaveBeenCalledTimes(1), {
      timeout: 5000,
    });
    expect(requestClient.post).toHaveBeenCalledTimes(1);
    expect(requestClient.post.mock.calls[0]![0]).toBe('/pay/refund/retry');
  });
  it('确认模拟收款时提交原尝试和双版本，撤权则不写', async () => {
    row.value = waiting;
    const { host, store } = await mount(Demo, allCodes);
    const confirm = vi.spyOn(operation, 'confirmed').mockResolvedValue(true);
    onTestFinished(() => confirm.mockRestore());
    requestClient.post.mockResolvedValue(paid);
    const button = [...host.querySelectorAll('button')].find((x) =>
      x.textContent.includes($t('pay.mock')),
    )!;
    button.click();
    button.click();
    await vi.waitFor(
      () => expect(requestClient.post).toHaveBeenCalledTimes(1),
      { timeout: 5000 },
    );
    expect(requestClient.post.mock.calls[0]!.slice(0, 2)).toEqual([
      '/pay/demo-order/mock-pay',
      sample('demo-order/mock-pay').request,
    ]);
    expect(confirm.mock.calls[0]![0]).toContain(
      $t('pay.nameWithId', ['渡山', waiting.memberId]),
    );
    confirm.mockImplementationOnce(async () => {
      store.setAccessCodes(['pay:demo-order:query']);
      return true;
    });
    button.click();
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledTimes(2), {
      timeout: 5000,
    });
    await nextTick();
    expect(requestClient.post).toHaveBeenCalledTimes(1);
  });
  it('示例退款传双版本与原号，金额只能由服务端按实收反查', async () => {
    const modal = await openForm(RefundForm, { demo: paid });
    const confirm = vi.spyOn(operation, 'confirmed').mockResolvedValue(true);
    onTestFinished(() => confirm.mockRestore());
    const original = sample('demo-order/refund');
    requestClient.post.mockResolvedValueOnce(original.response.data);
    const select = await vi.waitFor(
      () => {
        const node = document.querySelector<HTMLElement>('.el-select__wrapper');
        expect(node).toBeTruthy();
        return node!;
      },
      { timeout: 5000 },
    );
    select.click();
    const option = await vi.waitFor(
      () => {
        const node = [
          ...document.querySelectorAll<HTMLElement>(
            '.el-select-dropdown__item',
          ),
        ].find((x) => x.textContent.includes($t('pay.CUSTOMER_REQUEST')));
        expect(node).toBeTruthy();
        return node!;
      },
      { timeout: 5000 },
    );
    option.click();
    await nextTick();
    modal.onConfirm();
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.post).toHaveBeenCalledTimes(1),
      { timeout: 5000 },
    );
    expect(requestClient.post.mock.calls[0]!.slice(0, 2)).toEqual([
      '/pay/demo-order/refund',
      {
        ...original.request,
        bizRefundNo: expect.stringMatching(/^[0-9A-F]{32}$/),
      },
    ]);
  });
  it('应用冲突后锁住旧版本，不再次覆盖', async () => {
    const record = sample('app/get').response.data;
    const modal = await openForm(AppForm, record);
    const conflict = edges.errors.find((x) => x.name === 'VERSION_CONFLICT')!;
    requestClient.put.mockRejectedValueOnce(
      new BusinessError(conflict.response, {}),
    );
    await vi.waitFor(
      () => expect(document.querySelector('input')!.value).toBe(record.name),
      {
        timeout: 5000,
      },
    );
    modal.onConfirm();
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(true),
      { timeout: 5000 },
    );
    expect(requestClient.put.mock.calls[0]![1]).toEqual({
      id: record.id,
      name: record.name,
      version: record.version,
    });
    modal.onConfirm();
    await nextTick();
    expect(requestClient.put).toHaveBeenCalledTimes(1);
  });
  it('建单双击只发一笔，结果未知时保留原号且禁止重发', async () => {
    const modal = await openForm(DemoForm, {});
    await vi.waitFor(
      () => expect(document.querySelectorAll('input')).toHaveLength(3),
      {
        timeout: 5000,
      },
    );
    const values = [waiting.memberId, waiting.title, '123.45'];
    for (const [i, input] of document.querySelectorAll('input').entries()) {
      input.value = values[i]!;
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
    await nextTick();
    const unknown = edges.errors.find((x) => x.name === 'RESULT_UNKNOWN')!;
    requestClient.post.mockRejectedValueOnce(
      new BusinessError(unknown.response, {}),
    );
    modal.onConfirm();
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.post).toHaveBeenCalledTimes(1),
      { timeout: 5000 },
    );
    const [path, body] = requestClient.post.mock.calls[0]!;
    expect(path).toBe('/pay/demo-order/create');
    expect(body).toEqual({
      ...sample('demo-order/create').request,
      requestKey: expect.stringMatching(/^[A-F0-9]{32}$/),
    });
    await vi.waitFor(
      () => expect(document.body.textContent).toContain(body.requestKey),
      {
        timeout: 5000,
      },
    );
    modal.onConfirm();
    await nextTick();
    expect(requestClient.post).toHaveBeenCalledTimes(1);
  });
});
