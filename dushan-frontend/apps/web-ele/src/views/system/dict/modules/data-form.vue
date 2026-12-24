<script lang="ts" setup>
import type { SystemDictDataApi } from '#/api/system/dict/data';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createDictData,
  getDictData,
  updateDictData,
} from '#/api/system/dict/data';
import { useSessionOperation } from '#/services/session/operation';

import { useDataFormSchema } from '../data';

defineOptions({ name: 'SystemDictDataForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.dict.entry')])
    : $t('ui.actionTitle.create', [$t('page.system.dict.entry')]),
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
  schema: useDataFormSchema(),
  showDefaultActions: false,
});

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  detailReady.value = true;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function isCreatePrefill(
  data: Partial<SystemDictDataApi.DictDataRespVO> | { dictType?: string },
): boolean {
  if ('id' in data) {
    return false;
  }
  const keys = Object.keys(data);
  return keys.every((key) => key === 'dictType');
}

function assertDictDataDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemDictDataApi.DictDataRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [$t('page.system.dict.entry')]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.dictType !== 'string' ||
    record.dictType.trim().length === 0 ||
    typeof record.label !== 'string' ||
    record.label.trim().length === 0 ||
    typeof record.value !== 'string' ||
    typeof record.sort !== 'number' ||
    !Number.isInteger(record.sort) ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [$t('page.system.dict.entry')]),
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
          ? $t('page.system.common.notReady', [$t('page.system.dict.entry')])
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
        (await formApi.getValues()) as SystemDictDataApi.DictDataSaveReqVO;
      if (!isCurrent()) return;

      await (mode.value === 'edit'
        ? updateDictData(
            {
              ...data,
              id: targetId.value!,
              colorType:
                data.colorType === '' ? null : (data.colorType ?? null),
              tagStyle: data.tagStyle ?? null,
              permission: data.permission ?? null,
              remark: data.remark ?? null,
            },
            operation.config,
          )
        : createDictData(data, operation.config));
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
      | Partial<SystemDictDataApi.DictDataRespVO>
      | undefined
      | { dictType?: string };

    if (data === null || data === undefined || isCreatePrefill(data)) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      if (
        data !== null &&
        data !== undefined &&
        'dictType' in data &&
        data.dictType
      ) {
        await formApi.setValues({
          dictType: data.dictType,
        });
      }
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    const rawId = 'id' in data ? data.id : undefined;
    if (typeof rawId !== 'string' || rawId.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingEntityId', [
        $t('page.system.dict.entry'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    const editId = rawId.trim();
    targetId.value = editId;
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getDictData(editId);
      if (!isCurrent()) {
        return;
      }
      assertDictDataDetail(detail, editId);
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
          : $t('page.system.common.loadFailed', [$t('page.system.dict.entry')]);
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
