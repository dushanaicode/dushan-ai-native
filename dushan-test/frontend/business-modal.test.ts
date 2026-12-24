import type { NativeRequestConfig } from '#/api/response';
import type { OrderDetail, RefundDetail } from '#/api/trade';

import { createApp, h, nextTick, onMounted, ref, type Component } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { beforeAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import Approval from '#/views/bpm/modules/approval-detail.vue';
import Service from '#/views/im/service/index.vue';
import Experience from '#/views/member/experience-record/modules/detail.vue';
import Level from '#/views/member/level-record/modules/detail.vue';
import Profile from '#/views/member/profile-index/modules/detail.vue';
import Member from '#/views/member/user/modules/detail.vue';
import {
  orderActions,
  refundActions,
  useTradeDetail,
} from '#/views/trade/operation';
import Order from '#/views/trade/order/modules/detail.vue';
import Refund from '#/views/trade/refund/modules/detail.vue';

import admin from '../module_trade/contracts/admin.json';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const requestClient = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient }));
vi.mock('#/locales', () => ({ $t: (key: string) => key, $te: () => false }));
vi.mock('#/components', async () => ({
  ...(await import('#/components/description/use-description')),
  DictTag: () => null,
}));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('vue-router', async (original) => ({
  ...(await original<typeof import('vue-router')>()),
  RouterLink: 'a',
}));
vi.mock('element-plus/es/components/input/style/css', () => ({}));
vi.mock('element-plus/es/components/radio-group/style/css', () => ({}));
vi.mock('element-plus/es/components/radio/style/css', () => ({}));
const service = vi.hoisted(() => ({}));
vi.mock('#/views/im/service/use-service', () => ({
  useService: () => service,
}));

beforeAll(async () => {
  const pinia = createPinia();
  setActivePinia(pinia);
  useAccessStore(pinia).setAccessCodes([
    'trade:order:query',
    'trade:order:release',
    'trade:order:ship',
    'trade:refund:query',
    'trade:refund:review',
    'pay:order:query',
    'pay:refund:query',
    'pay:refund:create',
  ]);
  await initComponentAdapter();
  await initSetupVbenForm();
});

function mount(view: Component) {
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(view);
  app.directive('loading', () => {});
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
}

function button(label: string) {
  return [...document.querySelectorAll('button')].find(
    (b) => b.textContent.trim() === label,
  )!;
}

function wait(check: () => void) {
  return vi.waitFor(check, { timeout: 3000 });
}

function sample(path: string) {
  return admin.find((item) => item.path === '/admin-api/trade/' + path)!
    .response.data;
}

async function openTrade(refund: boolean) {
  const row = refund
    ? {
        ...(sample('refund/get') as RefundDetail),
        orderState: 'TO_FULFILL' as const,
        trackingNo: null,
        completedAt: null,
      }
    : {
        ...(sample('order/claim') as OrderDetail),
        canRelease: true,
        claimedBy: '1',
      };
  const trade = useTradeDetailInApp(refund, async () => row);
  await trade.show(row.id);
  const first = refund ? 'trade.approve' : 'trade.ship';
  await wait(() => expect(button(first)).toBeDefined());
  button(first).focus();
  button(first).click();
  await wait(() => {
    expect(button('trade.confirm')).toBeDefined();
    expect(
      document.querySelectorAll(refund ? 'textarea' : 'input'),
    ).toHaveLength(refund ? 1 : 2);
  });
  return { trade, row };
}

function useTradeDetailInApp(
  refund: boolean,
  get: (
    id: string,
    config: NativeRequestConfig,
  ) => Promise<OrderDetail | RefundDetail>,
) {
  let trade!: ReturnType<
    typeof useTradeDetail<OrderDetail | RefundDetail, string>
  >;
  mount({
    setup() {
      trade = useTradeDetail(
        [],
        get,
        (row, user, can) =>
          refund
            ? refundActions(row as RefundDetail, can)
            : orderActions(row as OrderDetail, user, can),
        vi.fn(),
      );
      const [Modal, modal] = useVbenModal({
        connectedComponent: refund ? Refund : Order,
        destroyOnClose: true,
      });
      onMounted(() => modal.open());
      return () => h(Modal, { trade });
    },
  });
  return trade;
}

it.each([false, true])(
  '子窗打开时详情动作与刷新均禁用，切换后重建必填字段，退款 %s',
  async (refund) => {
    const { trade } = await openTrade(refund);
    const second = refund ? 'reject' : 'release';
    expect(button('trade.' + second).disabled).toBe(true);
    expect(button('trade.refresh').disabled).toBe(true);
    button('trade.' + second).click();
    expect(trade.action.value).toBe(refund ? 'approve' : 'ship');
    await wait(() =>
      expect(
        button('trade.confirm')
          .closest('[role=dialog]')!
          .contains(document.activeElement),
      ).toBe(true),
    );
    trade.action.value = second;
    await wait(() => {
      expect(document.querySelector('textarea')?.value).toBe('');
      expect(document.querySelectorAll('input')).toHaveLength(0);
      expect(button('trade.confirm').disabled).toBe(true);
      if (refund)
        expect(document.body.textContent).toContain('trade.rejectReason');
    });
  },
);

it.each([false, true])('提交完成前禁用所有输入，退款 %s', async (refund) => {
  requestClient.post.mockClear();
  const { trade, row } = await openTrade(refund);
  const inputs = [
    ...document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(
      'textarea,input',
    ),
  ];
  for (const input of inputs) {
    input.value = ' sample ';
    input.dispatchEvent(new Event('input', { bubbles: true }));
  }
  await wait(() => expect(button('trade.confirm').disabled).toBe(false));
  const response = Promise.withResolvers<typeof row>();
  requestClient.post.mockReturnValueOnce(response.promise);
  button('trade.confirm').click();
  await wait(() => expect(requestClient.post).toHaveBeenCalledTimes(1));
  try {
    expect(trade.busy.value).toBe(true);
    expect(inputs.every((input) => input.disabled)).toBe(true);
    expect(requestClient.post.mock.calls[0][1]).toMatchObject(
      refund
        ? { decision: 'APPROVE', reviewNote: 'sample' }
        : { carrier: 'sample', trackingNo: 'sample' },
    );
  } finally {
    response.resolve(row);
    await nextTick();
  }
});

it.each([false, true])(
  '读取交易详情时 Esc 取消请求并忽略迟到结果，退款 %s',
  async (refund) => {
    const response = Promise.withResolvers<OrderDetail | RefundDetail>();
    const get = vi.fn(
      (_id: string, _config: NativeRequestConfig) => response.promise,
    );
    const trade = useTradeDetailInApp(refund, get);
    const loading = trade.show('1');
    await escapeDialog();
    expect(trade.busy.value).toBe(false);
    expect(get.mock.calls[0][1].signal!.aborted).toBe(true);
    response.resolve(
      sample(refund ? 'refund/get' : 'order/claim') as
        | OrderDetail
        | RefundDetail,
    );
    await loading;
    expect(trade.detail.value).toBeUndefined();
  },
);

async function escapeDialog() {
  await wait(() =>
    expect(document.querySelector('[role=dialog]')).toBeTruthy(),
  );
  document.dispatchEvent(
    new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
  );
  await nextTick();
  await nextTick();
}

it('审批详情读取期间 Esc 关闭并取消查询', async () => {
  requestClient.get.mockReturnValueOnce(new Promise(() => {}));
  const visible = ref(true);
  mount({
    render: () =>
      h(Approval, {
        instanceId: '1',
        visible: visible.value,
        'onUpdate:visible': (open: boolean) => {
          visible.value = open;
        },
      }),
  });
  await escapeDialog();
  await wait(() => expect(visible.value).toBe(false));
  expect(requestClient.get.mock.calls[0][1].signal.aborted).toBe(true);
});

it.each([
  ['user', Member],
  ['level', Level],
  ['experience', Experience],
  ['profile', Profile],
] as const)('会员 %s 详情可退出并中止查询', async (_, component) => {
  requestClient.get.mockClear().mockReturnValueOnce(new Promise(() => {}));
  const [Modal, modal] = useVbenModal({ connectedComponent: component });
  mount({ render: () => h(Modal) });
  modal.setData({ id: '1' }).open();
  await wait(() => expect(requestClient.get).toHaveBeenCalledTimes(1));
  await escapeDialog();
  await wait(() => expect(modal.state.isOpen).toBe(false));
  expect(requestClient.get.mock.calls[0][1].signal.aborted).toBe(true);
});

function mountService() {
  const row = { conversationId: '1', roundNo: 1, version: 1 };
  const agent = { agentId: '21', remaining: 1, name: 'Agent' };
  const current = ref<typeof row>(row);
  const choices = ref<(typeof agent)[]>();
  const act = vi.fn();
  Object.assign(service, {
    allowed: ref(true),
    act,
    board: ref({
      serving: { items: [row], total: 1 },
      accepting: true,
      leaseVersion: 1,
      waiting: { total: 0, items: [] },
    }),
    choices,
    current,
    draft: ref('ok'),
    items: ref([]),
    pending: ref(new Map()),
    blocked: ref(false),
    isPending: () => false,
    connected: ref(true),
    loading: ref(false),
    busy: ref(false),
    choosing: ref(false),
    first: ref(),
    notice: ref(''),
    page: ref(1),
  });
  mount(Service);
  return { agent, choices, current, act };
}

it.each(['候选失效', '切换会话'])('%s 后转接必须重新选人', async (reason) => {
  const { choices, agent, current } = mountService();
  const radio = () =>
    document.querySelector<HTMLInputElement>('input[type=radio]')!;
  const confirm = () => button('page.im.service.confirmTransfer');
  choices.value = [agent];
  await wait(() => expect(radio()).toBeTruthy());
  radio().click();
  await wait(() => expect(confirm().disabled).toBe(false));
  if (reason === '候选失效') choices.value = undefined;
  else current.value = { conversationId: '2', roundNo: 1, version: 1 };
  await nextTick();
  choices.value = [agent];
  await wait(() => expect(radio()).toBeTruthy());
  expect(radio().checked).toBe(false);
  expect(confirm().disabled).toBe(true);
});

it.each(['finish', 'offline', 'handoff'])(
  '客服 %s 弹窗接管焦点并禁止底层发送、转接',
  async (name) => {
    const { act, choices, agent } = mountService();
    const start = button('page.im.service.' + name);
    start.focus();
    if (name === 'handoff') choices.value = [agent];
    else start.click();
    await wait(() =>
      expect(document.querySelector('[role=dialog]')).toBeTruthy(),
    );
    const input = document.querySelector('textarea')!;
    input.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'Enter',
        ctrlKey: true,
        bubbles: true,
      }),
    );
    expect(act).not.toHaveBeenCalled();
    expect(input.disabled).toBe(true);
    expect(button('page.im.service.handoff').disabled).toBe(true);
    await wait(() =>
      expect(
        document
          .querySelector('[role=dialog]')!
          .contains(document.activeElement),
      ).toBe(true),
    );
  },
);
