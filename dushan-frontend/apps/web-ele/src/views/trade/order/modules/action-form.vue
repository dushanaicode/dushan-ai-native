<script lang="ts" setup>
import type { OrderAction, useTradeDetail } from '../../operation';

import type { OrderDetail } from '#/api/trade';

import { onMounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { updateOrder } from '#/api/trade';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps } from '../../../pay/order/fields';
import { tradeLabel } from '../../data';
import { useFormSchema } from '../data';

interface Values {
  reason: string;
  carrier: string;
  trackingNo: string;
  deliveryRef: string;
  deliveryNote: string;
}
const props = defineProps<{
  item: OrderAction;
  row: OrderDetail;
  trade: ReturnType<typeof useTradeDetail<OrderDetail, OrderAction>>;
}>();
const selected = props.item;
const [Descriptions] = useDescription({
  componentProps: { ...descriptionProps(), column: 1 },
  schema: [{ field: 'orderNo', label: $t('trade.orderNo') }],
});
const { action, busy, submit } = props.trade;
const schema = useFormSchema(selected);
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
      await submit(({ id, version, payVersion }, _, options) => {
        switch (selected) {
          case 'cancel': {
            return updateOrder(options, 'cancel', { id, version, payVersion });
          }
          case 'claim': {
            return updateOrder(options, 'claim', { id, version });
          }
          case 'complete': {
            return updateOrder(options, 'complete', {
              id,
              version,
              deliveryRef: values.deliveryRef.trim(),
              deliveryNote: values.deliveryNote.trim(),
            });
          }
          case 'handover':
          case 'release': {
            return updateOrder(options, 'release', {
              id,
              version,
              reason: values.reason.trim(),
            });
          }
          case 'ship': {
            return updateOrder(options, 'ship', {
              id,
              version,
              carrier: values.carrier.trim(),
              trackingNo: values.trackingNo.trim(),
            });
          }
        }
      });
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
        :title="$t(`trade.help.${item}`)"
        :type="item === 'handover' ? 'error' : 'warning'"
        :closable="false"
        show-icon
      />

      <Form :common-config="{ disabled: busy }" />
    </div>
  </Modal>
</template>
