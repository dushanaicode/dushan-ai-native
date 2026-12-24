<script lang="ts" setup>
import type { PayDemoOrderApi } from '#/api/pay/demo-order';
import type { PayOrderApi } from '#/api/pay/order';
import type { PayRefundApi } from '#/api/pay/refund';

import { nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton, ElInput, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { refundDemoOrder } from '#/api/pay/demo-order';
import { getOrder } from '#/api/pay/order';
import { createRefund } from '#/api/pay/refund';
import { newRequestKey } from '#/api/pay/types';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { canRefund } from '../../demo-order/data';
import {
  label,
  memberWithId,
  money,
  tradeAppId,
  validId,
} from '../../order/fields';
import {
  confirmed,
  isConflict,
  needsVerification,
  usePayAccess,
} from '../../order/operation';
import { refundable, useFormSchema } from '../data';

defineOptions({ name: 'PayRefundForm' });
const emit = defineEmits<{ refresh: [] }>();
const operation = useSessionOperation();
const problem = ref('');
const blocked = ref(false);
const can = usePayAccess('pay:refund:query');
const bizRefundNo = newRequestKey();
const source = ref<null | PayDemoOrderApi.RespVO>(null);
const orderId = ref('');
const order = ref<PayOrderApi.Detail>();

function permitted() {
  return can(
    'pay:refund:create',
    source.value === null ? 'pay:order:query' : 'pay:demo-order:query',
  );
}

async function checkOrder() {
  if (modal.store.state.submitting || !permitted() || !operation.isCurrent())
    return;
  const active = operation.bindTarget();
  modal.setState({ confirmDisabled: true });
  problem.value = '';
  order.value = undefined;
  if (!validId(orderId.value)) {
    problem.value = $t('pay.invalidId');
    return;
  }
  modal.lock();
  try {
    const record = await getOrder(orderId.value, operation.config);
    if (!active() || !permitted()) return;
    if (!refundable(record)) {
      problem.value =
        record.appId === tradeAppId
          ? $t('pay.tradeRefundHelp')
          : $t('pay.notRefundable');
      return;
    }
    order.value = record;
    modal.setState({ confirmDisabled: false });
  } finally {
    modal.unlock();
  }
}

const [Form, form] = useVbenForm({
  commonConfig: { labelWidth: 130, componentProps: { class: 'w-full' } },
  schema: useFormSchema(),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 gap-y-4',
});

const [Modal, modal] = useVbenModal({
  confirmDisabled: true,
  async onOpenChange(open) {
    operation.changeTarget();
    const active = operation.bindTarget();
    if (!open || !active()) return;
    modal.lock();
    try {
      await nextTick();
      if (!active()) return;
      source.value = modal.getData<{
        demo: null | PayDemoOrderApi.RespVO;
      }>().demo;
      if (!permitted() || source.value === null) return;
      if (!canRefund(source.value)) {
        problem.value = $t('pay.notRefundable');
        return;
      }
      if (active()) modal.setState({ confirmDisabled: false });
    } finally {
      modal.unlock();
    }
  },
  async onConfirm() {
    const active = operation.bindTarget();
    if (
      !active() ||
      modal.store.state.submitting ||
      modal.store.state.confirmDisabled
    )
      return;
    modal.lock();
    try {
      const { valid } = await form.validate();
      if (!valid || !active()) return;
      const { reasonCode } = await form.getValues<{
        reasonCode: PayRefundApi.Reason;
      }>();
      if (!active() || !permitted()) return;
      const demo = source.value;
      const record = order.value;
      let result: PayRefundApi.Summary;
      if (demo === null) {
        if (!record || record.id !== orderId.value || !refundable(record))
          return;
        if (
          !(await confirmed(
            $t('pay.refunding', [record.id, money(record.amountFen)]),
          ))
        )
          return;
        if (!active() || !permitted()) return;
        const { id, version, amountFen } = record;
        result = await createRefund(
          { orderId: id, amountFen, version, reasonCode, bizRefundNo },
          operation.config,
        );
      } else {
        if (!canRefund(demo)) return;
        if (
          !(await confirmed(
            $t('pay.refunding', [demo.payOrderId, money(demo.amountFen)]),
          ))
        )
          return;
        if (!active() || !permitted()) return;
        const { id, version, orderVersion } = demo;
        result = await refundDemoOrder(
          { id, version, orderVersion, reasonCode, bizRefundNo },
          operation.config,
        );
      }
      if (active())
        ElMessage.info($t('pay.refundResult', [label(result.state)]));
      if (!active()) return;
      emit('refresh');
      await modal.close();
    } catch (error) {
      if (!active()) return;
      if (isConflict(error)) {
        problem.value = $t('pay.conflict');
      } else if (needsVerification(error)) {
        problem.value = `${$t('pay.unknownResult')} ${$t('pay.reference')} ${bizRefundNo}`;
      } else {
        throw error;
      }
      blocked.value = true;
      modal.setState({ confirmDisabled: true });
      emit('refresh');
    } finally {
      modal.unlock();
    }
  },
});
const modalBusy = modal.useStore((state) => state.submitting);
</script>

<template>
  <Modal :title="$t('pay.refundCreate')">
    <div class="mx-4 flex flex-col gap-4 pb-4">
      <template v-if="source === null">
        <div class="flex items-center gap-2">
          <ElInput
            v-model="orderId"
            :disabled="modalBusy || blocked"
            :placeholder="$t('pay.orderId')"
            inputmode="numeric"
            @input="
              order = undefined;
              modal.setState({ confirmDisabled: true });
            "
          />
          <ElButton :disabled="modalBusy || blocked" @click="checkOrder">
            {{ $t('pay.checkOrder') }}
          </ElButton>
        </div>
        <p v-if="order" class="break-words">
          {{ order.subject }} · {{ $t('pay.member') }}
          {{ memberWithId(order.memberNickname, order.memberId) }} · ¥{{
            money(order.amountFen)
          }}
        </p>
      </template>
      <p v-else class="break-words">
        {{ source.title }} · {{ $t('pay.orderId') }} {{ source.payOrderId }} ·
        ¥{{ money(source.amountFen) }}
      </p>
      <ElAlert
        v-if="problem"
        type="warning"
        :title="problem"
        :closable="false"
        show-icon
      />
      <div :inert="blocked"><Form /></div>
    </div>
  </Modal>
</template>
