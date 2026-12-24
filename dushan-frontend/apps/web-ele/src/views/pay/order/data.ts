import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayOrderApi } from '#/api/pay/order';

import { orderStates } from '#/api/pay/types';
import { $t } from '#/locales';

import {
  actions,
  appColumn,
  appDetail,
  describe,
  memberColumn,
  memberDetail,
  money,
  numberFilter,
  selectFilter,
  time,
  timeFilter,
  translated,
  useAppFilter,
} from './fields';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    ...useAppFilter(),
    numberFilter('bizNo', /^[0-9A-F]{32}$/),
    numberFilter('outTradeNo', /^[A-Z0-9]{6,32}$/),
    selectFilter('state', orderStates),
    selectFilter('reviewRequired', [true, false]),
    timeFilter(),
  ];
}

export function useGridColumns(): VxeTableGridOptions<PayOrderApi.RespVO>['columns'] {
  return [
    appColumn(),
    memberColumn(),
    { field: 'subject', title: $t('pay.subject'), minWidth: 178 },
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
      field: 'reviewRequired',
      title: $t('pay.reviewRequired'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'id', title: $t('pay.id'), minWidth: 192 },
    { field: 'bizNo', title: $t('pay.bizNo'), minWidth: 295 },
    {
      field: 'expiresAt',
      title: $t('pay.expiresAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    {
      field: 'paidAt',
      title: $t('pay.paidAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'attemptCount', title: $t('pay.attemptCount'), minWidth: 105 },
    {
      field: 'closedAt',
      title: $t('pay.closedAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    {
      field: 'createTime',
      title: $t('pay.createTime'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'paidSeq', title: $t('pay.paidSeq'), minWidth: 105 },
    { field: 'version', title: $t('pay.version'), minWidth: 105 },
    actions(275),
  ];
}

export function useDetailSchema() {
  return [
    describe('subject'),
    describe('amountFen', money),
    describe('state', translated),
    describe('reviewRequired', translated),
    describe('id'),
    describe('bizNo'),
    memberDetail(),
    describe('expiresAt', time),
    describe('paidAt', time),
    describe('attemptCount'),
    describe('closedAt', time),
    describe('createTime', time),
    appDetail(),
    describe('paidSeq'),
    describe('version'),
    describe('reviewCode'),
  ];
}

export function useAttemptSchema() {
  return [
    describe('seqNo'),
    describe('state', translated),
    describe('product', translated),
    describe('outTradeNo'),
    describe('id'),
    describe('channelId'),
    describe('createTime', time),
    describe('expiresAt', time),
    describe('nextCheckAt', time),
    describe('checkCount'),
    describe('lastCode'),
    describe('version'),
  ];
}

export function useReceiptSchema() {
  return [
    describe('id'),
    describe('attemptId'),
    describe('provider', translated),
    describe('tradeNo'),
    describe('paidAt', time),
    describe('amountFen', money),
    describe('disposition', translated),
    { field: 'reasonCode', label: $t('pay.difference') },
  ];
}

export function useRefundSchema() {
  return [
    describe('id'),
    describe('bizRefundNo'),
    describe('state', translated),
    describe('amountFen', money),
    describe('refundedAt', time),
    describe('version'),
  ];
}
