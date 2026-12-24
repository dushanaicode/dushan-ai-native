import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayOrderApi } from '#/api/pay/order';

import { PayRefundApi } from '#/api/pay/refund';
import { $t } from '#/locales';

import {
  actions,
  appColumn,
  appDetail,
  demoAppId,
  describe,
  idFilter,
  memberColumn,
  memberDetail,
  money,
  numberFilter,
  options,
  selectFilter,
  time,
  timeFilter,
  translated,
} from '../order/fields';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    idFilter('orderId'),
    numberFilter('bizRefundNo', /^[0-9A-F]{32}$/),
    numberFilter('outRefundNo', /^[A-Z0-9]{1,32}$/),
    selectFilter('state', PayRefundApi.states),
    timeFilter(),
  ];
}

export function useGridColumns(): VxeTableGridOptions<PayRefundApi.RespVO>['columns'] {
  return [
    appColumn(),
    memberColumn(),
    { field: 'orderId', title: $t('pay.orderId'), minWidth: 192 },
    {
      field: 'amountFen',
      title: $t('pay.amountFen'),
      minWidth: 148,
      formatter: ({ cellValue }) => money(cellValue),
    },
    {
      field: 'state',
      title: $t('pay.state'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'reasonCode',
      title: $t('pay.reasonCode'),
      minWidth: 178,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'outRefundNo', title: $t('pay.outRefundNo'), minWidth: 178 },
    { field: 'bizRefundNo', title: $t('pay.bizRefundNo'), minWidth: 295 },
    { field: 'id', title: $t('pay.id'), minWidth: 192 },
    {
      field: 'refundedAt',
      title: $t('pay.refundedAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    {
      field: 'nextCheckAt',
      title: $t('pay.nextCheckAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'lastCode', title: $t('pay.lastCode'), minWidth: 178 },
    {
      field: 'createTime',
      title: $t('pay.createTime'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'checkCount', title: $t('pay.checkCount'), minWidth: 105 },
    { field: 'receiptId', title: $t('pay.receiptId'), minWidth: 192 },
    {
      field: 'channelRefundNo',
      title: $t('pay.channelRefundNo'),
      minWidth: 178,
    },
    { field: 'version', title: $t('pay.version'), minWidth: 105 },
    actions(280),
  ];
}

export function useDetailSchema() {
  return [
    describe('orderId'),
    memberDetail(),
    describe('amountFen', money),
    describe('state', translated),
    describe('reasonCode', translated),
    describe('outRefundNo'),
    describe('bizRefundNo'),
    describe('id'),
    describe('refundedAt', time),
    describe('nextCheckAt', time),
    describe('lastCode'),
    describe('createTime', time),
    describe('checkCount'),
    describe('receiptId'),
    describe('channelRefundNo'),
    appDetail(),
    describe('version'),
  ];
}

export function refundable(order: PayOrderApi.Detail) {
  const [receipt] = order.receipts;
  return (
    order.appId === demoAppId &&
    order.state === 'PAID' &&
    !order.reviewRequired &&
    order.refund === null &&
    order.receipts.length === 1 &&
    receipt !== undefined &&
    receipt.disposition === 'APPLIED' &&
    receipt.amountFen === order.amountFen &&
    receipt.currency === order.currency
  );
}

export function useFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Select',
      fieldName: 'reasonCode',
      label: $t('pay.reasonCode'),
      componentProps: { options: options(['CUSTOMER_REQUEST', 'ORDER_ERROR']) },
      rules: 'selectRequired',
    },
  ];
}
