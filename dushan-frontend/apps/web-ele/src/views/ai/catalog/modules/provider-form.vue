<script lang="ts" setup>
import type { AiProviderApi } from '#/api/ai/provider';

import { nextTick, onScopeDispose, ref } from 'vue';

import { useAccess } from '@vben/access';
import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import {
  createProvider,
  getProtocols,
  updateProvider,
} from '#/api/ai/provider';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { reportConflict, useProviderFormSchema } from '../data';

const emit = defineEmits<{ saved: [] }>();
const operation = useSessionOperation();
const { hasAccessByCodes } = useAccess();
const controller = new AbortController();
onScopeDispose(() => controller.abort());
const config = { ...operation.config, signal: controller.signal };
const address = ref('');
const target = ref<AiProviderApi.Provider | null>(null);
const [Form, form] = useVbenForm({
  commonConfig: { labelWidth: 135, componentProps: { class: 'w-full' } },
  showDefaultActions: false,
  schema: [],
  handleValuesChange(values) {
    address.value = values.baseUrl;
  },
});
const [Modal, modal] = useVbenModal({
  confirmDisabled: true,
  async onOpenChange(open) {
    operation.changeTarget();
    const active = operation.bindTarget();
    modal.setState({ confirmDisabled: true });
    if (!open) {
      address.value = '';
      await form.resetForm();
      return;
    }
    modal.lock();
    try {
      const { row } = modal.getData<{ row: AiProviderApi.Provider | null }>();

      target.value = row;
      const protocols = row ? [] : await getProtocols(config);
      if (!active()) return;
      form.setState({ schema: useProviderFormSchema(protocols, !!row) });
      await nextTick();
      if (!active()) return;
      if (row) await form.setValues({ name: row.name });
      if (active()) modal.setState({ confirmDisabled: false });
    } finally {
      modal.unlock();
    }
  },
  async onConfirm() {
    const active = operation.bindTarget();
    const row = target.value;
    if (
      !active() ||
      !hasAccessByCodes(['ai:provider:query']) ||
      !hasAccessByCodes([row ? 'ai:provider:update' : 'ai:provider:create'])
    )
      return;
    modal.lock();
    try {
      const { valid } = await form.validate();
      if (!valid || !active()) return;
      const values = await form.getValues<AiProviderApi.ProviderCreate>();
      if (!active()) return;
      await (row
        ? updateProvider(
            { id: row.id, version: row.version, name: values.name },
            config,
          )
        : createProvider(values, config));
      if (!active()) return;
      if (!row) await form.setFieldValue('apiKey', '');
      await modal.close();
      if (operation.isCurrent()) {
        emit('saved');
        ElMessage.success($t('ai.saved'));
      }
    } catch (error) {
      if (!active()) return;
      reportConflict(error);
      modal.setState({ confirmDisabled: true });
    } finally {
      modal.unlock();
    }
  },
});
</script>
<template>
  <Modal :title="target ? $t('ai.editProvider') : $t('ai.addProvider')">
    <ElAlert
      v-if="!target"
      :closable="false"
      type="warning"
      class="mb-4"
      :title="$t('ai.addressHint')"
      :description="$t('ai.httpWarning')"
    />
    <Form />
    <p v-if="address" class="bg-muted rounded p-3 wrap-anywhere">
      {{ $t('ai.destination') }} · <strong>{{ address }}</strong>
    </p>
  </Modal>
</template>
