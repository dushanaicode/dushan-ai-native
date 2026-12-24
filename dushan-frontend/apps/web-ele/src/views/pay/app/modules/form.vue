<script lang="ts" setup>
import type { PayAppApi } from '#/api/pay/app';

import { nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { updateApp } from '#/api/pay/app';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  isConflict,
  needsVerification,
  usePayAccess,
} from '../../order/operation';
import { useFormSchema } from '../data';

defineOptions({ name: 'PayAppForm' });
const emit = defineEmits<{ refresh: [] }>();
const operation = useSessionOperation();
const problem = ref('');
const blocked = ref(false);
const can = usePayAccess('pay:app:query');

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
      if (!can('pay:app:update')) return;
      const { name } = modal.getData<PayAppApi.RespVO>();
      await form.setValues({ name });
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
      const { id, version } = modal.getData<PayAppApi.RespVO>();
      const { name } = await form.getValues<{ name: string }>();
      if (!active() || !can('pay:app:update')) return;
      await updateApp({ id, version, name: name.trim() }, operation.config);
      if (!active()) return;
      emit('refresh');
      await modal.close();
    } catch (error) {
      if (!active()) return;
      if (isConflict(error)) {
        problem.value = $t('pay.conflict');
      } else if (needsVerification(error)) {
        problem.value = $t('pay.unknownResult');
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
  <Modal :title="$t('pay.editApp')">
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
