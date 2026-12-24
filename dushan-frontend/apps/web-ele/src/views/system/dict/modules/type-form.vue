<script lang="ts" setup>
import type { SystemDictTypeApi } from '#/api/system/dict/type';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createDictType,
  getDictType,
  updateDictType,
} from '#/api/system/dict/type';
import { useSessionOperation } from '#/services/session/operation';

import { useTypeFormSchema } from '../data';

defineOptions({ name: 'SystemDictTypeForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('infraTools.dictType')])
    : $t('ui.actionTitle.create', [$t('infraTools.dictType')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 80,
  },
  layout: 'horizontal',
  schema: useTypeFormSchema(),
  showDefaultActions: false,
});

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  detailReady.value = true;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function assertDictTypeDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemDictTypeApi.DictTypeRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [$t('infraTools.dictType')]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.type !== 'string' ||
    record.type.trim().length === 0 ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [$t('infraTools.dictType')]),
    );
  }
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const seq = openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (!isCurrent()) return;
    if (
      mode.value === 'edit' &&
      (!detailReady.value || targetId.value === null)
    ) {
      ElMessage.error(
        loadError.value === ''
          ? $t('page.system.common.notReady', [$t('infraTools.dictType')])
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
      const data =
        (await formApi.getValues()) as SystemDictTypeApi.DictTypeSaveReqVO;
      if (!isCurrent()) return;

      await (mode.value === 'edit'
        ? updateDictType(
            { ...data, id: targetId.value!, remark: data.remark ?? null },
            operation.config,
          )
        : createDictType(data, operation.config));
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
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemDictTypeApi.DictTypeRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingEntityId', [
        $t('infraTools.dictType'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getDictType(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertDictTypeDetail(detail, targetId.value);
      await formApi.setValues(detail);
      if (!isCurrent()) {
        return;
      }
      detailReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) {
        return;
      }
      detailReady.value = false;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.common.loadFailed', [$t('infraTools.dictType')]);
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
  <Modal :title="title">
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
