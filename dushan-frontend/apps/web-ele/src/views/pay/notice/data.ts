import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';

import { PayNoticeApi } from '#/api/pay/notice';
import { $t } from '#/locales';

import {
  actions,
  describe,
  numberFilter,
  selectFilter,
  time,
  timeFilter,
  translated,
} from '../order/fields';

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    numberFilter('eventNo', /^[A-Z0-9]{1,32}$/),
    numberFilter('bizNo', /^[0-9A-F]{32}$/),
    selectFilter('eventType', ['PAID', 'REFUNDED']),
    selectFilter('state', PayNoticeApi.states),
    timeFilter(),
  ];
}

export function useGridColumns(): VxeTableGridOptions<PayNoticeApi.RespVO>['columns'] {
  return [
    { field: 'eventNo', title: $t('pay.eventNo'), minWidth: 148 },
    {
      field: 'eventType',
      title: $t('pay.eventType'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    {
      field: 'state',
      title: $t('pay.state'),
      minWidth: 148,
      formatter: ({ cellValue }) => translated(cellValue),
    },
    { field: 'attempts', title: $t('pay.attempts'), minWidth: 105 },
    {
      field: 'nextAt',
      title: $t('pay.nextAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'lastCode', title: $t('pay.lastCode'), minWidth: 178 },
    { field: 'orderId', title: $t('pay.orderId'), minWidth: 192 },
    { field: 'refundId', title: $t('pay.refundId'), minWidth: 192 },
    { field: 'bizNo', title: $t('pay.bizNo'), minWidth: 295 },
    {
      field: 'doneAt',
      title: $t('pay.doneAt'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    {
      field: 'createTime',
      title: $t('pay.createTime'),
      minWidth: 174,
      formatter: ({ cellValue }) => time(cellValue),
    },
    { field: 'id', title: $t('pay.id'), minWidth: 192 },
    { field: 'version', title: $t('pay.version'), minWidth: 105 },
    actions(210),
  ];
}

export function useDetailSchema() {
  return [
    describe('eventNo'),
    describe('eventType', translated),
    describe('state', translated),
    describe('attempts'),
    describe('nextAt', time),
    describe('lastCode'),
    describe('orderId'),
    describe('refundId'),
    describe('bizNo'),
    describe('doneAt', time),
    describe('createTime', time),
    describe('id'),
    describe('version'),
  ];
}

export function useLogSchema() {
  return [
    describe('attemptNo'),
    describe('outcome', translated),
    describe('startedAt', time),
    describe('finishedAt', time),
    describe('id'),
    describe('resultCode'),
  ];
}
