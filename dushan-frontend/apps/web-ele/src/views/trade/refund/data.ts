import type { Ref } from 'vue';

import type { RefundAction } from '../operation';

import type { VbenFormSchema } from '#/adapter/form';
import type { RefundDetail } from '#/api/trade';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';
import { RouterLink } from 'vue-router';

import { ElTag } from 'element-plus';

import { $t } from '#/locales';

import { label, memberDetail, money, time } from '../../pay/order/fields';
import { payoutStatus, tradeLabel } from '../data';

export function useFormSchema(
  action: RefundAction,
  delivered: boolean,
  fulfillment: RefundDetail['fulfillmentType'],
): VbenFormSchema[] {
  const fields: VbenFormSchema[] = [];
  if (action === 'approve') {
    fields.push({
      fieldName: 'reason',
      label: $t('pay.reasonCode'),
      component: 'RadioGroup',
      defaultValue: 'CUSTOMER_REQUEST',
      rules: 'selectRequired',
      componentProps: {
        options: ['CUSTOMER_REQUEST', 'ORDER_ERROR'].map((value) => ({
          value,
          label: label(value),
        })),
      },
    });
    if (delivered)
      fields.push({
        fieldName: 'evidence',
        label:
          fulfillment === 'EXPRESS'
            ? $t('trade.returnRef')
            : $t('trade.revokeRef'),
        component: 'Input',
        componentProps: { maxlength: 64 },
        defaultValue: '',
        rules: 'required',
      });
  }
  if (action === 'approve' || action === 'reject')
    fields.push({
      fieldName: 'reviewNote',
      label: action === 'reject' ? $t('trade.rejectReason') : $t('trade.note'),
      component: 'Textarea',
      defaultValue: '',
      componentProps: { maxlength: 256, showWordLimit: true },
      rules: action === 'reject' ? 'required' : undefined,
    });
  return fields;
}

export function useDetailSchema(warning: Ref<string>): DescriptionItemSchema[] {
  return [
    { label: $t('trade.amount'), content: (row) => `¥${money(row.amountFen)}` },
    {
      label: $t('trade.state'),
      content: (row) => h(ElTag, {}, () => tradeLabel(row.state)),
    },
    { field: 'bizRefundNo', label: $t('pay.bizRefundNo'), span: 2 },
    { label: $t('trade.requestedAt'), content: (row) => time(row.createTime) },
    { field: 'reason', label: $t('trade.requestReason') },
    {
      label: $t('trade.original'),
      content: (row) => tradeLabel(row.orderState),
    },
    memberDetail(),
    {
      label: $t('trade.orderNo'),
      span: 2,
      content: (row) =>
        h(
          RouterLink,
          {
            class: 'text-primary underline',
            to: { path: '/trade/order', query: { orderNo: row.orderNo } },
          },
          () => row.orderNo,
        ),
    },
    {
      label: $t('trade.fulfillmentType'),
      content: (row) => tradeLabel(row.fulfillmentType),
    },
    {
      label: $t('trade.trackingNo'),
      hidden: (row) => !row.trackingNo,
      content: (row) => `${row.carrier} · ${row.trackingNo}`,
    },
    {
      field: 'deliveryRef',
      label: $t('trade.deliveryRef'),
      hidden: (row) => !row.deliveryRef,
    },
    {
      label: $t('trade.completedAt'),
      hidden: (row) => !row.completedAt,
      content: (row) => time(row.completedAt),
    },
    {
      label: $t('trade.payOrderId'),
      content: (row) => `${row.payOrderId} · ${label(row.payState)}`,
    },
    {
      label: $t('trade.received'),
      content: (row) => `¥${money(row.amountFen)} · ${time(row.paidAt)}`,
    },
    {
      label: $t('trade.reviewer'),
      hidden: (row) => !row.reviewedAt,
      content: (row) => `${row.reviewerId} · ${time(row.reviewedAt)}`,
    },
    {
      label: $t('pay.reasonCode'),
      hidden: (row) => !row.reviewedAt || !row.reasonCode,
      content: (row) => label(row.reasonCode),
    },
    {
      field: 'evidenceRef',
      label: $t('trade.evidence'),
      hidden: (row) => !row.reviewedAt || !row.evidenceRef,
    },
    {
      field: 'reviewNote',
      label: $t('trade.note'),
      hidden: (row) => !row.reviewedAt || !row.reviewNote,
    },
    {
      label: $t('trade.payout'),
      content: (row) =>
        warning.value ? $t('trade.unknown') : payoutStatus(row as RefundDetail),
    },
    {
      field: 'payRefundId',
      label: $t('pay.refundId'),
      hidden: (row) => !row.payRefundId,
    },
    {
      label: $t('pay.refundedAt'),
      hidden: (row) => !row.refundedAt,
      content: (row) => time(row.refundedAt),
    },
  ];
}
