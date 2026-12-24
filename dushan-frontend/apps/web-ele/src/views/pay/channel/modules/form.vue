<script lang="ts" setup>
import type { PayChannelApi } from '#/api/pay/channel';
import type { Product } from '#/api/pay/types';

import { nextTick, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getAppPage } from '#/api/pay/app';
import { createChannel, updateChannel } from '#/api/pay/channel';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  isConflict,
  needsVerification,
  usePayAccess,
} from '../../order/operation';
import { useFormSchema } from '../data';

defineOptions({ name: 'PayChannelForm' });
const emit = defineEmits<{ refresh: [] }>();
const operation = useSessionOperation();
const problem = ref('');
const blocked = ref(false);
const can = usePayAccess('pay:channel:query');
const editing = ref(false);
interface Target {
  row: null | PayChannelApi.RespVO;
  products: Product[];
}

const [Form, form] = useVbenForm({
  commonConfig: { labelWidth: 130, componentProps: { class: 'w-full' } },
  schema: [],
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
      const { row, products } = modal.getData<Target>();
      editing.value = row !== null;
      if (
        !can(
          row === null ? 'pay:channel:create' : 'pay:channel:update',
          'pay:app:query',
        )
      )
        return;
      const { items: apps } =
        row === null
          ? await getAppPage({ page: 1, pageSize: 10 }, operation.config)
          : { items: [] };
      if (!active()) return;
      form.setState({ schema: useFormSchema(products, apps, editing.value) });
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
      const { row } = modal.getData<Target>();
      if (row === null) {
        const { appId, product, credentialRef } = await form.getValues<{
          appId: string;
          credentialRef: string;
          product: Product;
        }>();
        if (!active() || !can('pay:channel:create', 'pay:app:query')) return;
        await createChannel(
          { appId, product, credentialRef },
          operation.config,
        );
      } else {
        const { credentialRef } = await form.getValues<{
          credentialRef: string;
        }>();
        if (!active() || !can('pay:channel:update', 'pay:app:query')) return;
        await updateChannel(
          { id: row.id, version: row.version, credentialRef },
          operation.config,
        );
      }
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
  <Modal :title="$t(editing ? 'pay.rotate' : 'pay.bind')">
    <div class="mx-4 flex flex-col gap-4 pb-4">
      <ElAlert type="info" :closable="false" :title="$t('pay.aliasHelp')" />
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
