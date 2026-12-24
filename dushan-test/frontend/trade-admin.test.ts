import type { OrderDetail, RefundDetail } from '#/api/trade';

import { createApp, nextTick } from 'vue';

import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import { describe, expect, it, onTestFinished, vi } from 'vitest';

import { BusinessError } from '#/api/business-error';
import { getOrderPage, getRefundPage } from '#/api/trade';
import { actorName, orderColumns, refundColumns } from '#/views/trade/data';
import {
  orderActions,
  refundActions,
  useTradeDetail,
} from '#/views/trade/operation';

import en from '../../dushan-frontend/apps/web-ele/src/locales/langs/en-US/trade.json';
import zh from '../../dushan-frontend/apps/web-ele/src/locales/langs/zh-CN/trade.json';
import admin from '../module_trade/contracts/admin.json';
import edges from '../module_trade/contracts/edges.json';

const requestClient = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient }));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
const translate = vi.hoisted(() => vi.fn((key: string) => key));
vi.mock('#/locales', () => ({ $t: translate }));

function sample(path: string) {
  const item = admin.find((x) => x.path === '/admin-api/trade/' + path);
  if (!item) throw new Error(path);
  return item;
}
const claimed = sample('order/claim').response.data as OrderDetail;
const own = { ...claimed, claimedBy: '1', canRelease: true };
const request = sample('refund/get').response.data as RefundDetail;
const allow = () => true;
function except(missing: string) {
  return (...codes: string[]) => !codes.includes(missing);
}

describe('商城管理端', () => {
  it.each([zh, en])(
    '取消订单时昵称与系统同名仍可区分操作人（$JOB）',
    (lang) => {
      const labels: Record<string, string> = {
        'trade.JOB': lang.JOB,
        'trade.MEMBER': lang.MEMBER,
        'trade.ADMIN': lang.ADMIN,
      };
      translate.withImplementation(
        (key) => labels[key],
        () => {
          const event = {
            ...claimed.timeline[0]!,
            action: 'CANCEL' as const,
            actorName: lang.JOB,
          };
          const job = actorName({
            ...event,
            actorType: 'JOB',
            actorName: null,
            actorId: null,
          });
          expect(job).toBe(lang.JOB);
          expect(actorName(event)).not.toBe(job);
          expect(actorName(event)).toBe(`${lang.MEMBER} · ${lang.JOB}`);
          expect(actorName({ ...event, actorType: 'ADMIN' })).toBe(
            `${lang.ADMIN} · ${lang.JOB}`,
          );
        },
      );
    },
  );
  it('订单和退款列显示昵称，日志分开显示会员、员工与系统操作', () => {
    const fields = orderColumns()!.map((column) => column.field);
    expect(fields).toEqual(
      expect.arrayContaining(['memberNickname', 'claimedByName']),
    );
    expect(refundColumns()!.map((column) => column.field)).toContain(
      'memberNickname',
    );
    const [created, paid, claim] = claimed.timeline;
    expect(actorName(created!)).toBe('trade.MEMBER · 渡山');
    expect(actorName(claim!)).toBe('trade.ADMIN · 渡山助理');
    for (const name of [null, '']) {
      expect(actorName({ ...created!, actorName: name })).toBe('trade.MEMBER');
      expect(actorName({ ...claim!, actorName: name })).toBe('trade.ADMIN');
    }
    expect(actorName(paid!)).toBe('trade.PAY_NOTICE');
    expect(actorName({ ...paid!, actorType: 'JOB' })).toBe('trade.JOB');
  });
  it('长编号、时间范围和分页按合同传递', async () => {
    for (const [name, get] of [
      ['order', getOrderPage],
      ['refund', getRefundPage],
    ] as const) {
      const item = sample(name + '/page');
      requestClient.get.mockResolvedValueOnce(item.response.data);
      expect(await get(item.request as Parameters<typeof get>[0], {})).toEqual(
        item.response.data,
      );
      expect(requestClient.get).toHaveBeenLastCalledWith(
        '/trade/' + name + '/page',
        {
          params: item.request,
          paramsSerializer: 'repeat',
        },
      );
    }
  });
  it('领取、解除、接手、发货和开通按当前办理人及权限交集显示', () => {
    expect(orderActions(own, '1', allow)).toEqual(['ship', 'release']);
    expect(orderActions({ ...own, canShip: false }, '1', allow)).toEqual([
      'release',
    ]);
    expect(
      orderActions(
        { ...own, fulfillmentType: 'MANUAL', canComplete: true },
        '1',
        allow,
      ),
    ).toEqual(['complete', 'release']);
    expect(orderActions(own, '2', allow)).toEqual(['handover']);
    for (const code of ['query', 'claim', 'release', 'handover', 'ship'])
      expect(orderActions(own, '2', except('trade:order:' + code))).toEqual([]);
    const waiting = {
      ...own,
      state: 'TO_FULFILL' as const,
      canClaim: true,
      claimedBy: null,
    };
    expect(orderActions(waiting, '1', except('trade:order:ship'))).toEqual([]);
    expect(orderActions(waiting, '1', allow)).toEqual(['claim']);
    expect(
      orderActions({ ...own, refundState: 'REQUESTED' }, '1', allow),
    ).toEqual([]);
    const unpaid = {
      ...own,
      state: 'WAIT_PAY' as const,
      payState: 'OPEN' as const,
      canCancel: true,
    };
    expect(orderActions(unpaid, '1', allow)).toEqual(['cancel']);
    for (const code of sample('order/cancel').permissions)
      expect(orderActions(unpaid, '1', except(code))).toEqual([]);
  });
  it('审批需要交易和资金权限，驳回不动用资金', () => {
    expect(refundActions(request, allow)).toEqual(['approve', 'reject']);
    for (const code of sample('refund/resume').permissions)
      expect(refundActions(request, except(code))).toEqual(
        code.startsWith('pay:') ? ['reject'] : [],
      );
  });
  it('支付侧查无原号才能确认继续退款，已有记录且结果未知时只核对', () => {
    const rows = edges.valid
      .filter((x) => x.path === '/admin-api/trade/refund/get')
      .map((x) => x.response.data as RefundDetail);
    const pending = rows.find((x) => x.canResume)!;
    expect(refundActions(pending, allow)).toEqual(['resume']);
    for (const code of sample('refund/resume').permissions)
      expect(refundActions(pending, except(code))).toEqual([]);
    const unknown = rows.find((x) => x.payRefundState === 'UNKNOWN')!;
    expect(
      refundActions({ ...unknown, payState: 'PAID', canResume: true }, allow),
    ).toEqual([]);
    expect(refundActions({ ...pending, canResume: false }, allow)).toEqual([]);
  });
  it('只有明确失败、实收有效、无需复核才允许原号重试', () => {
    const rows = edges.valid
      .filter((x) => x.path === '/admin-api/trade/refund/get')
      .map((x) => x.response.data as RefundDetail);
    const failed = rows.find((x) => x.payRefundState === 'FAILED')!;
    expect(refundActions(failed, allow)).toEqual(['retry']);
    for (const code of sample('refund/retry').permissions)
      expect(refundActions(failed, except(code))).toEqual([]);
    for (const row of rows) {
      if (row.payRefundState === 'FAILED') continue;
      expect(refundActions({ ...row, canRetry: true }, allow)).toEqual(
        row.canResume ? ['resume'] : [],
      );
    }
    for (const change of [
      { reviewRequired: true },
      { payState: 'REFUNDING' as const },
      { payRefundVersion: null },
    ])
      expect(refundActions({ ...failed, ...change }, allow)).toEqual([]);
  });
  it('双语操作与时间线键一致', () => {
    expect(Object.keys(zh)).toEqual(Object.keys(en));
    expect(Object.keys(zh.log)).toEqual(Object.keys(en.log));
    expect(Object.keys(zh.help)).toEqual(Object.keys(en.help));
    expect(zh.help.handover).toBe('请先与原办理人确认没有寄出，避免重复发货');
  });
});

async function open() {
  setActivePinia(createPinia());
  const store = useAccessStore();
  store.setAccessCodes(sample('order/ship').permissions);
  const refresh = vi.fn();
  const setup = () =>
    useTradeDetail(
      ['trade:order:query'],
      async () => own,
      orderActions,
      refresh,
    );
  let editor!: ReturnType<typeof setup>;
  const app = createApp({
    setup() {
      editor = setup();
      return () => null;
    },
  });
  app.mount(document.createElement('div'));
  onTestFinished(() => app.unmount());
  await editor.show(own.id);
  editor.action.value = 'ship';
  return { editor, refresh, store };
}

describe('提交与核实', () => {
  it('双击只提交一次，成功读取新快照', async () => {
    const { editor, refresh } = await open();
    const shipped = sample('order/ship').response.data as OrderDetail;
    const send = vi.fn(async () => shipped);
    await Promise.all([editor.submit(send), editor.submit(send)]);
    expect(send).toHaveBeenCalledOnce();
    expect(editor.detail.value).toBe(shipped);
    expect(editor.actions.value).toEqual([]);
    expect(refresh).toHaveBeenCalledOnce();
  });
  it.each([
    [1_008_001_001, 'pay.conflict'],
    [1_008_001_003, 'trade.verify'],
    [1_006_001_003, 'trade.verify'],
    [null, 'trade.verify'],
  ] as const)('冲突、未知及断线后禁止旧表单重发 %s', async (code, message) => {
    const { editor, refresh } = await open();
    const send = vi
      .fn()
      .mockRejectedValue(
        code === null
          ? new Error('offline')
          : new BusinessError({ data: null, error: null, code, message }, {}),
      );
    await editor.submit(send);
    editor.action.value = 'ship';
    await editor.submit(send);
    expect(send).toHaveBeenCalledOnce();
    expect(editor.warning.value).toBe(message);
    expect(editor.actions.value).toEqual([]);
    expect(refresh).toHaveBeenCalledOnce();
  });
  it('弹窗期间撤权不允许提交，失去查询权后清空详情', async () => {
    const { editor, store } = await open();
    store.setAccessCodes(['trade:order:query']);
    const send = vi.fn();
    await editor.submit(send);
    expect(send).not.toHaveBeenCalled();
    store.setAccessCodes([]);
    await nextTick();
    expect(editor.detail.value).toBeUndefined();
  });
});
