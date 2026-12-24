<script lang="ts" setup>
import type { InfraMqApi } from '#/api/infra/mq';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createMq,
  getMq,
  getRegisteredConsumers,
  updateMq,
} from '#/api/infra/mq';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'InfraMqForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
const consumers = ref<InfraMqApi.ConsumerDeclaration[]>([]);
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.infra.mq.item')])
    : $t('ui.actionTitle.create', [$t('page.infra.mq.item')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 110,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
});

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  detailReady.value = true;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function assertMqDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is InfraMqApi.MqRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error($t('page.infra.mq.detailIncomplete'));
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.topic !== 'string' ||
    record.topic.trim().length === 0 ||
    typeof record.consumer !== 'string' ||
    record.consumer.trim().length === 0 ||
    typeof record.retryCount !== 'number' ||
    !Number.isInteger(record.retryCount) ||
    typeof record.enabled !== 'boolean'
  ) {
    throw new Error($t('page.infra.mq.fieldsMissing'));
  }
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const seq = openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (!isCurrent()) return;
    if (
      !detailReady.value ||
      (mode.value === 'edit' && targetId.value === null)
    ) {
      ElMessage.error(
        loadError.value === ''
          ? $t('page.infra.mq.detailNotReady')
          : loadError.value,
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    modalApi.lock();
    try {
      const data = await formApi.getValues<InfraMqApi.MqSaveReqVO>();

      await (mode.value === 'edit'
        ? updateMq(
            {
              ...data,
              id: targetId.value!,
              description: data.description ?? null,
            },
            operation.config,
          )
        : createMq(data, operation.config));
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    const seq = ++openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetState();
      modalApi.unlock();
      await formApi.reset();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<InfraMqApi.MqRespVO>
      | undefined;
    const isEdit =
      data !== null && data !== undefined && Object.keys(data).length > 0;
    mode.value = isEdit ? 'edit' : 'create';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (isEdit) {
      if (typeof data.id !== 'string' || data.id.trim().length === 0) {
        targetId.value = null;
        loadError.value = $t('page.infra.mq.missingId');
        ElMessage.error(loadError.value);
        return;
      }
      targetId.value = data.id.trim();
    } else {
      targetId.value = null;
    }

    modalApi.lock();
    try {
      await formApi.reset();
      if (!isCurrent()) return;
      consumers.value = await getRegisteredConsumers();
      if (!isCurrent()) {
        return;
      }
      formApi.updateSchema([
        {
          fieldName: 'consumer',
          componentProps: {
            options: consumers.value.map((item) => ({
              label: item.key,
              value: item.key,
            })),
            onChange: (key: string) => {
              const selected = consumers.value.find((item) => item.key === key);
              if (selected) {
                formApi.setFieldValue('topic', selected.topic);
                formApi.setFieldValue('retryCount', selected.retryCount);
              }
            },
          },
        },
      ]);
      if (isEdit && targetId.value !== null) {
        const detail = await getMq(targetId.value);
        if (!isCurrent()) {
          return;
        }
        assertMqDetail(detail, targetId.value);
        await formApi.setValues(detail);
        if (!isCurrent()) {
          return;
        }
      }
      detailReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) {
        return;
      }
      detailReady.value = false;
      const fallback =
        error instanceof Error ? error.message : $t('page.infra.mq.loadFailed');
      const resolved = getErrorMessage(error, fallback).trim();
      loadError.value = resolved.length > 0 ? resolved : fallback;
      modalApi.setState({ confirmDisabled: true });
      notifyError(error, loadError.value);
    } finally {
      if (seq === openSeq) {
        modalApi.unlock();
      }
    }
  },
});
</script>

<template>
  <Modal :title="title" class="w-1/2">
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <Form class="mx-4" />
  </Modal>
</template>
