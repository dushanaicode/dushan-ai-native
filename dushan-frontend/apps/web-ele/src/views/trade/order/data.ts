import type { Ref } from 'vue';

import type { OrderAction } from '../operation';

import type { VbenFormSchema } from '#/adapter/form';
import type { Order } from '#/api/trade';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { ElTag } from 'element-plus';

import { $t } from '#/locales';

import {
  label,
  memberDetail,
  money,
  nameWithId,
  time,
} from '../../pay/order/fields';
import { orderStatus, staffName, tradeLabel } from '../data';

export function useFormSchema(action: OrderAction): VbenFormSchema[] {
  const input = (fieldName: string): VbenFormSchema => ({
    fieldName,
    label: tradeLabel(fieldName),
    component: 'Input',
    defaultValue: '',
    componentProps: { maxlength: 64 },
    rules: 'required',
  });
  const note = (fieldName: string): VbenFormSchema => ({
    ...input(fieldName),
    component: 'Textarea',
    componentProps: { maxlength: 256, showWordLimit: true },
  });
  switch (action) {
    case 'cancel':
    case 'claim': {
      return [];
    }
    case 'complete': {
      return [input('deliveryRef'), note('deliveryNote')];
    }
    case 'handover':
    case 'release': {
      return [note('reason')];
    }
    case 'ship': {
      return [input('carrier'), input('trackingNo')];
    }
  }
}

export function useDetailSchema(
  userId: null | string,
  can: (code: string) => boolean,
  warning: Ref<string>,
): DescriptionItemSchema[] {
  return [
    {
      label: $t('trade.product'),
      content: (row) =>
        row.specText ? `${row.productName} · ${row.specText}` : row.productName,
    },
    {
      label: $t('trade.state'),
      content: (row) => h(ElTag, {}, () => orderStatus(row as Order)),
    },
    {
      label: $t('pay.amountFen'),
      content: (row) =>
        `¥${money(row.unitPriceFen)} × ${row.quantity} · ¥${money(row.amountFen)}`,
      span: 2,
    },
    { field: 'orderNo', label: $t('trade.orderNo'), span: 2 },
    memberDetail(),
    { label: $t('trade.payment'), content: (row) => label(row.payState) },
    { field: 'payOrderId', label: $t('trade.payOrderId') },
    {
      label: $t('pay.paidAt'),
      hidden: (row) => !row.paidAt,
      content: (row) => time(row.paidAt),
    },
    {
      label: $t('pay.expiresAt'),
      hidden: (row) => row.state !== 'WAIT_PAY',
      content: (row) => time(row.expiresAt),
    },
    {
      label: $t('trade.refundState'),
      hidden: (row) => !row.refundState,
      content: (row) => tradeLabel(row.refundState),
    },
    {
      label: $t('trade.fulfillmentType'),
      content: (row) => tradeLabel(row.fulfillmentType),
    },
    {
      label: $t('trade.claimedBy'),
      hidden: (row) => row.claimedBy === null,
      content: (row) =>
        `${nameWithId(staffName(row.claimedByName), row.claimedBy)} · ${time(row.claimedAt)}`,
      span: 2,
    },
    {
      label: $t('page.member.user.recipient'),
      span: 2,
      hidden: (row) =>
        !(
          row.claimedBy === userId &&
          row.state === 'FULFILLING' &&
          !warning.value &&
          row.fulfillmentType === 'EXPRESS' &&
          can('trade:order:ship') &&
          row.receiver
        ),
      content: ({ receiver }) =>
        `${receiver.name} · ${receiver.mobile} · ${receiver.fullAddress}`,
    },
    {
      field: 'deliveryTarget',
      label: $t('trade.deliveryTarget'),
      span: 2,
      hidden: (row) =>
        !(
          row.claimedBy === userId &&
          row.state === 'FULFILLING' &&
          !warning.value &&
          row.fulfillmentType === 'MANUAL' &&
          can('trade:order:complete') &&
          row.deliveryTarget
        ),
    },
    {
      label: $t('trade.trackingNo'),
      hidden: (row) => !row.trackingNo,
      content: (row) =>
        `${row.carrier} · ${row.trackingNo} · ${time(row.shippedAt)}`,
      span: 2,
    },
    {
      label: $t('trade.autoReceiveAt'),
      hidden: (row) => row.state !== 'SHIPPED',
      content: (row) => time(row.autoReceiveAt),
    },
    {
      label: $t('trade.deliveryRef'),
      hidden: (row) => !row.deliveryRef,
      content: (row) => `${row.deliveryRef} · ${row.deliveryNote}`,
      span: 2,
    },
  ];
}
