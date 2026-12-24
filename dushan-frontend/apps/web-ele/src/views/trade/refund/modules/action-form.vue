<script lang="ts" setup>
import type { RefundAction, useTradeDetail } from '../../operation';

import type { PayRefundApi } from '#/api/pay/refund';
import type { RefundDetail } from '#/api/trade';

import { onMounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { updateRefund } from '#/api/trade';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps, money } from '../../../pay/order/fields';
import { tradeLabel } from '../../data';
import { useFormSchema } from '../data';

interface Values {
  reason: PayRefundApi.Reason;
  reviewNote: string;
  evidence: string;
}
const props = defineProps<{
  item: RefundAction;
  row: RefundDetail;
  trade: ReturnType<typeof useTradeDetail<RefundDetail, RefundAction>>;
}>();
const selected = props.item;
const [Descriptions] = useDescription({
  componentProps: { ...descriptionProps(), column: 1 },
  schema: [
    { field: 'orderNo', label: $t('trade.orderNo') },
    {
      field: 'bizRefundNo',
      label: $t('pay.bizRefundNo'),
      hidden: selected !== 'resume',
    },
  ],
});
const { action, busy, submit } = props.trade;
const delivered = ['COMPLETED', 'SHIPPED'].includes(props.row.orderState);
const schema = useFormSchema(selected, delivered, props.row.fulfillmentType);

const required = schema.filter((field) => field.rules === 'required');
const valid = ref(required.length === 0);
const [Form, form] = useVbenForm({
  schema,
  showDefaultActions: false,
  handleValuesChange(values) {
    valid.value = required.every(
      (field) => values[field.fieldName].trim() !== '',
    );
  },
});
const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  onBeforeClose: () => !busy.value,
  onOpenChange(open) {
    if (!open) action.value = undefined;
  },
  async onConfirm() {
    if (!valid.value || busy.value) return;
    modal.lock();
    try {
      const values = await form.getValues<Values>();
      if (action.value !== selected || props.trade.detail.value !== props.row)
        return;
      await submit(
        (
          { id, orderVersion, refundVersion, payVersion, payRefundVersion },
          _,
          options,
        ) => {
          const request = { id, orderVersion, refundVersion };

          switch (selected) {
            case 'approve': {
              const note = values.reviewNote.trim();
              return updateRefund(options, 'review', {
                ...request,
                decision: 'APPROVE',
                payVersion,
                reasonCode: values.reason,
                reviewNote: note === '' ? null : note,
                evidenceRef: delivered ? values.evidence.trim() : null,
              });
            }
            case 'reject': {
              return updateRefund(options, 'review', {
                ...request,
                decision: 'REJECT',
                reviewNote: values.reviewNote.trim(),
              });
            }
            case 'resume': {
              return updateRefund(options, 'resume', {
                ...request,
                payVersion,
              });
            }
            case 'retry': {
              if (payRefundVersion === null)
                throw new Error($t('trade.verify'));
              return updateRefund(options, 'retry', {
                ...request,
                payVersion,
                payRefundVersion,
              });
            }
          }
        },
      );
    } finally {
      modal.unlock();
    }
  },
});
onMounted(() => modal.open());
</script>
<template>
  <Modal
    class="w-[min(500px,calc(100vw-2rem))]"
    :title="tradeLabel(item)"
    :close-on-click-modal="false"
    :cancel-text="$t('trade.back')"
    :confirm-text="$t('trade.confirm')"
    :confirm-disabled="busy || !valid"
  >
    <div class="flex flex-col gap-4">
      <Descriptions :data="row" />
      <ElAlert
        :title="$t(`trade.help.${item}`, [money(row.amountFen)])"
        :type="item === 'reject' ? 'warning' : 'info'"
        :closable="false"
        show-icon
      />

      <Form :common-config="{ disabled: busy }" />
    </div>
  </Modal>
</template>
