<script lang="ts" setup>
import type { AiModelApi } from '#/api/ai/model';

import { nextTick, onScopeDispose, ref } from 'vue';

import { useAccess } from '@vben/access';
import { useVbenModal } from '@vben/common-ui';

import { ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { createModel, updateModel } from '#/api/ai/model';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { reportConflict, useModelFormSchema } from '../data';

const emit = defineEmits<{ saved: [] }>();
const operation = useSessionOperation();
const { hasAccessByCodes } = useAccess();
const controller = new AbortController();
onScopeDispose(() => controller.abort());
const config = { ...operation.config, signal: controller.signal };
const providerId = ref<string>();
const target = ref<AiModelApi.Model | null>(null);
const [Form, form] = useVbenForm({
  commonConfig: { labelWidth: 135, componentProps: { class: 'w-full' } },
  showDefaultActions: false,
  schema: [],
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});
const [Modal, modal] = useVbenModal({
  confirmDisabled: true,
  async onOpenChange(open) {
    operation.changeTarget();
    const active = operation.bindTarget();
    modal.setState({ confirmDisabled: true });
    if (!open) {
      await form.resetForm();
      return;
    }
    modal.lock();
    try {
      const { row, providerId: id } = modal.getData<{
        providerId: string;
        row: AiModelApi.Model | null;
      }>();
      providerId.value = id;
      target.value = row;

      form.setState({ schema: useModelFormSchema(!!row) });
      await nextTick();
      if (!active()) return;
      if (row)
        await form.setValues({
          name: row.name,
          contextTokens: row.contextTokens,
          outputTokens: row.outputTokens,
        });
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
      !hasAccessByCodes(['ai:model:query']) ||
      !hasAccessByCodes([row ? 'ai:model:update' : 'ai:model:create'])
    )
      return;
    modal.lock();
    try {
      const { valid } = await form.validate();
      if (!valid || !active()) return;
      const values =
        await form.getValues<Omit<AiModelApi.ModelCreate, 'providerId'>>();
      if (!active()) return;
      const { name, contextTokens, outputTokens, remoteName } = values;
      await (row
        ? updateModel(
            {
              id: row.id,
              version: row.version,
              name,
              contextTokens,
              outputTokens,
            },
            config,
          )
        : createModel(
            {
              providerId: providerId.value!,
              remoteName,
              name,
              contextTokens,
              outputTokens,
            },
            config,
          ));
      if (!active()) return;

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
  <Modal
    class="w-[760px] max-w-[96vw]"
    :title="target ? $t('ai.editModel') : $t('ai.addModel')"
  >
    <Form />
  </Modal>
</template>
