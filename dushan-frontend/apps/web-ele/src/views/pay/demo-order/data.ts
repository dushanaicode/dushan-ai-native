import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayDemoOrderApi } from '#/api/pay/demo-order';

import { z } from '#/adapter/form';
import { parseFen } from '#/api/crm/receivable';
import { $t } from '#/locales';

import {
  actions,
  describe,
  idFilter,
  idRule,
  memberColumn,
  memberDetail,
  money,
  selectFilter,
  textRule,
  time,
  timeFilter,
  translated,
} from '../order/fields';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    idFilter('memberId'),
    idFilter('payOrderId'),
    selectFilter('paid', [true, false]),
    selectFilter('refunded', [true, false]),
    timeFilter(),
  ];
}

export function useGridColumns(): VxeTableGridOptions<PayDemoOrderApi.RespVO>['columns'] {
  return [
    { field: 'title', title: $t('pay.title'), minWidth: 178 },
    memberColumn(),
    {
      field: 'amountFen',
      title: $t('pay.amountFen'),
      minWidth: 148,
      formatter: ({ cellValue }) => money(cellValue),
    },
    {
      field: 'orderState',
      title: $t('pay.orderState'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'paid',
      title: $t('pay.paid'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'refunded',
      title: $t('pay.refunded'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'payOrderId', title: $t('pay.payOrderId'), minWidth: 192 },
    {
      field: 'product',
      title: $t('pay.product'),
      minWidth: 178,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'reviewRequired',
      title: $t('pay.reviewRequired'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'attemptId', title: $t('pay.attemptId'), minWidth: 192 },
    { field: 'refundId', title: $t('pay.refundId'), minWidth: 192 },
    {
      field: 'createTime',
      title: $t('pay.createTime'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'id', title: $t('pay.id'), minWidth: 192 },
    { field: 'orderVersion', title: $t('pay.orderVersion'), minWidth: 148 },
    { field: 'version', title: $t('pay.version'), minWidth: 105 },
    actions(400),
  ];
}

export function useDetailSchema() {
  return [
    describe('title'),
    describe('amountFen', money),
    describe('orderState', translated),
    describe('paid', translated),
    describe('refunded', translated),
    memberDetail(),
    describe('payOrderId'),
    describe('product', translated),
    describe('reviewRequired', translated),
    describe('attemptId'),
    describe('refundId'),
    describe('createTime', time),
    describe('id'),
    describe('orderVersion'),
    describe('version'),
  ];
}

export function canMark(row: PayDemoOrderApi.RespVO) {
  return (
    row.canMockPay &&
    row.product === 'MOCK' &&
    row.attemptId !== null &&
    row.orderState === 'OPEN' &&
    !row.paid &&
    !row.refunded &&
    !row.reviewRequired
  );
}

export function canRefund(row: PayDemoOrderApi.RespVO) {
  return (
    row.canRefund &&
    row.orderState === 'PAID' &&
    row.paid &&
    !row.refunded &&
    row.refundId === null &&
    !row.reviewRequired
  );
}

export function useFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      fieldName: 'memberId',
      label: $t('pay.memberId'),
      componentProps: { inputmode: 'numeric' },
      rules: idRule(),
    },
    {
      component: 'Input',
      fieldName: 'title',
      label: $t('pay.title'),
      rules: textRule(127),
    },
    {
      component: 'Input',
      fieldName: 'amount',
      label: $t('pay.amountFen'),
      componentProps: {
        inputmode: 'decimal',
        placeholder: '0.01 – 99999999.99',
      },
      rules: z
        .string({ required_error: $t('pay.invalidAmount') })
        .refine((value) => parseFen(value) !== null, $t('pay.invalidAmount')),
    },
  ];
}
