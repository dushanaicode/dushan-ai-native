import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Order, OrderDetail, Refund } from '#/api/trade';

import { fulfillmentTypes, orderStates, refundStates } from '#/api/trade';
import { $t } from '#/locales';

import {
  actions,
  idFilter,
  memberColumn,
  money,
  numberFilter,
  time,
  timeFilter,
} from '../pay/order/fields';

export function tradeLabel(value: string) {
  return $t(`trade.${value}`);
}

export function staffName(name: null | string) {
  return name === null ? $t('trade.staffUnavailable') : name;
}

export function actorName(event: OrderDetail['timeline'][number]) {
  const type = tradeLabel(event.actorType);
  if (event.actorType === 'JOB' || event.actorType === 'PAY_NOTICE')
    return type;
  return event.actorName === null || event.actorName === ''
    ? type
    : `${type} · ${event.actorName}`;
}

export function orderStatus(row: Order) {
  if (row.state === 'WAIT_PAY' && row.payState === 'PAID')
    return $t('trade.paidPending');
  if (row.state === 'WAIT_PAY' && row.payState === 'CLOSING')
    return $t('pay.CLOSING');
  return tradeLabel(row.state);
}
export function payoutStatus(row: Refund) {
  if (row.state === 'APPROVED') {
    if (row.payRefundState === null) return $t('trade.noRecord');
    if (row.payRefundState === 'UNKNOWN') return $t('trade.unknown');
    if (row.payRefundState === 'SUCCESS') return $t('trade.refundPending');
  }
  return row.payRefundState === null
    ? $t('trade.notSent')
    : $t(`pay.${row.payRefundState}`);
}

function select(fieldName: string, values: readonly string[]): VbenFormSchema {
  return {
    fieldName,
    label: tradeLabel(fieldName),
    component: 'Select',
    componentProps: {
      clearable: true,
      options: values.map((value) => ({ label: tradeLabel(value), value })),
    },
  };
}
export function filters(
  refunds: boolean,
  reference: unknown,
): VbenFormSchema[] {
  const orderNo = {
    ...numberFilter('bizNo', /^[A-F0-9]{32}$/),
    fieldName: 'orderNo',
    label: $t('trade.orderNo'),
  };
  const bizRefundNo = numberFilter('bizRefundNo', /^[A-F0-9]{32}$/);
  const primary: VbenFormSchema = refunds ? bizRefundNo : orderNo;
  if (typeof reference === 'string' && /^[A-F0-9]{32}$/.test(reference))
    primary.defaultValue = reference;
  const fields = refunds
    ? [bizRefundNo, orderNo, select('state', refundStates)]
    : [
        orderNo,
        idFilter('memberId'),
        { ...idFilter('payOrderId'), label: $t('trade.payOrderId') },
        select('state', orderStates),
        select('fulfillmentType', fulfillmentTypes),
      ];
  return [...fields, { ...timeFilter(), formItemClass: 'md:col-span-2' }];
}
export function orderColumns(): VxeTableGridOptions<Order>['columns'] {
  return [
    { field: 'orderNo', title: $t('trade.orderNo'), minWidth: 280 },
    memberColumn(),
    { field: 'productName', title: $t('trade.product'), minWidth: 138 },
    {
      field: 'amountFen',
      title: $t('pay.amountFen'),
      minWidth: 125,
      formatter: ({ row }) => money(row.amountFen),
    },
    {
      field: 'state',
      title: $t('trade.state'),
      minWidth: 146,
      formatter: ({ row }) => orderStatus(row),
    },
    {
      field: 'claimedByName',
      title: $t('trade.claimedBy'),
      minWidth: 125,
      formatter: ({ row }) =>
        row.claimedBy === null ? '—' : staffName(row.claimedByName),
    },
    {
      field: 'fulfillmentType',
      title: $t('trade.fulfillmentType'),
      minWidth: 108,
      formatter: ({ row }) => tradeLabel(row.fulfillmentType),
    },
    {
      field: 'refundState',
      title: $t('trade.refundState'),
      minWidth: 135,
      formatter: ({ row }) =>
        row.refundState === null ? '—' : tradeLabel(row.refundState),
    },
    {
      field: 'createTime',
      title: $t('pay.createTime'),
      minWidth: 170,
      formatter: ({ row }) => time(row.createTime),
    },
    actions(88),
  ];
}
export function refundColumns(): VxeTableGridOptions<Refund>['columns'] {
  return [
    { field: 'bizRefundNo', title: $t('pay.bizRefundNo'), minWidth: 280 },
    memberColumn(),
    {
      field: 'amountFen',
      title: $t('trade.amount'),
      minWidth: 124,
      formatter: ({ row }) => money(row.amountFen),
    },
    {
      field: 'state',
      title: $t('trade.state'),
      minWidth: 138,
      formatter: ({ row }) => tradeLabel(row.state),
    },
    {
      field: 'payRefundState',
      title: $t('trade.payout'),
      minWidth: 158,
      formatter: ({ row }) => payoutStatus(row),
    },
    { field: 'orderNo', title: $t('trade.orderNo'), minWidth: 280 },
    {
      field: 'createTime',
      title: $t('pay.createTime'),
      minWidth: 170,
      formatter: ({ row }) => time(row.createTime),
    },
    actions(88),
  ];
}
