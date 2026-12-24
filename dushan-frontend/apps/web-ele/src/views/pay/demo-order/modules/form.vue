<script lang="ts" setup>
import { nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { parseFen } from '#/api/crm/receivable';
import { createDemoOrder } from '#/api/pay/demo-order';
import { newRequestKey } from '#/api/pay/types';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  isConflict,
  needsVerification,
  usePayAccess,
} from '../../order/operation';
import { useFormSchema } from '../data';

defineOptions({ name: 'PayDemoOrderForm' });
const emit = defineEmits<{ refresh: [] }>();
const operation = useSessionOperation();
const problem = ref('');
const blocked = ref(false);
const can = usePayAccess('pay:demo-order:query');
const requestKey = newRequestKey();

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
      if (active() && can('pay:demo-order:create'))
        modal.setState({ confirmDisabled: false });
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
      const { memberId, title, amount } = await form.getValues<{
        amount: string;
        memberId: string;
        title: string;
      }>();
      const amountFen = parseFen(amount);
      if (amountFen === null) throw new RangeError($t('pay.invalidAmount'));
      if (!active() || !can('pay:demo-order:create')) return;
      const result = await createDemoOrder(
        { requestKey, memberId, title: title.trim(), amountFen },
        operation.config,
      );
      if (active())
        ElMessage.success($t('pay.payOrderId') + ' ' + result.payOrderId);
      if (!active()) return;
      emit('refresh');
      await modal.close();
    } catch (error) {
      if (!active()) return;
      if (isConflict(error)) {
        problem.value = $t('pay.conflict');
      } else if (needsVerification(error)) {
        problem.value =
          $t('pay.unknownResult') +
          ' ' +
          $t('pay.reference') +
          ' ' +
          requestKey;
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
</script>

<template>
  <Modal :title="$t('pay.newOrder')">
    <div class="mx-4 flex flex-col gap-4 pb-4">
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
