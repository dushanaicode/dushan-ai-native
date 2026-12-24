<script lang="ts" setup>
import type { InfraFileConfigApi } from '#/api/infra/file-config';

import { computed, onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { takeErrorMessage } from '#/api/error-feedback';
import {
  createFileConfig,
  getFileConfig,
  updateFileConfig,
} from '#/api/infra/file-config';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { normalizeFileConfigValues, useFormSchema } from '../data';

defineOptions({ name: 'InfraFileConfigForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const editingId = ref('');
const loadError = ref('');
const ready = ref(false);
const formData = ref<InfraFileConfigApi.FileConfigRespVO>();
let loadController: AbortController | null = null;

const title = computed(() =>
  $t(mode.value === 'edit' ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
    $t('page.infra.fileConfig.item'),
  ]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 130,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
});

function abortLoad() {
  if (loadController !== null) {
    loadController.abort();
    loadController = null;
  }
}

onUnmounted(abortLoad);

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (loadError.value.length > 0 || !ready.value) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.infra.fileConfig.detailNotReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as Record<string, unknown>;
      if (!isCurrent()) return;
      const data = normalizeFileConfigValues(values);
      if (mode.value === 'edit') {
        const original = formData.value;
        if (!original || original.id !== editingId.value) {
          ElMessage.error($t('page.infra.fileConfig.invalidTarget'));
          return;
        }
        data.id = original.id;
        data.remark ??= null;
        if (data.storage === 20) {
          data.config.domain ??= null;
        }
        await updateFileConfig(data, operation.config);
        if (!isCurrent()) return;
      } else {
        delete data.id;
        await createFileConfig(data, operation.config);
        if (!isCurrent()) return;
      }
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    abortLoad();
    formData.value = undefined;
    editingId.value = '';
    loadError.value = '';
    ready.value = false;
    if (!isOpen) {
      mode.value = 'create';
      modalApi.setState({ confirmDisabled: true });
      await formApi.resetForm();
      return;
    }

    const data = modalApi.sharedData.payload as
      | InfraFileConfigApi.FileConfigRespVO
      | null
      | undefined;
    if (data === null || data === undefined) {
      mode.value = 'create';
      await formApi.resetForm();
      if (!isCurrent()) return;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
      return;
    }

    mode.value = 'edit';
    if (
      typeof data !== 'object' ||
      typeof data.id !== 'string' ||
      data.id.trim().length === 0
    ) {
      loadError.value = $t('page.infra.fileConfig.missingId');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    const targetId = data.id.trim();
    editingId.value = targetId;
    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ confirmDisabled: true });
    modalApi.lock();
    try {
      const detail = await getFileConfig(targetId, {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      formData.value = detail;
      await formApi.setValues(detail);
      if (currentController.signal.aborted || !isCurrent()) return;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value = takeErrorMessage(
        error,
        $t('page.infra.fileConfig.loadFailed'),
      );
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
    } finally {
      if (loadController === currentController) {
        loadController = null;
      }
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal :title="title" class="w-[min(760px,calc(100vw-32px))]">
    <div class="mx-4 space-y-3">
      <ElAlert
        v-if="loadError"
        :closable="false"
        :title="loadError"
        show-icon
        type="error"
      />
      <Form />
    </div>
  </Modal>
</template>
