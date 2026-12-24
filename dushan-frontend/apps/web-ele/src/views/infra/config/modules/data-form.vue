<script lang="ts" setup>
import type { InfraConfigDataApi } from '#/api/infra/config/data';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createConfigData,
  getConfigData,
  updateConfigData,
} from '#/api/infra/config/data';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useDataFormSchema } from '../data';

defineOptions({ name: 'InfraConfigDataForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

interface ConfigDataFormModalData extends Partial<InfraConfigDataApi.ConfigDataRespVO> {
  lockTypeId?: boolean;
}

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.infra.config.data')])
    : $t('ui.actionTitle.create', [$t('page.infra.config.data')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 90,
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

function isCreatePrefill(data: ConfigDataFormModalData) {
  if ('id' in data) {
    return false;
  }
  const keys = Object.keys(data);
  return keys.every((key) => key === 'lockTypeId' || key === 'typeId');
}

function assertLoadedConfigData(
  detail: unknown,
  expectedId: string,
): asserts detail is InfraConfigDataApi.ConfigDataRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error($t('page.infra.config.dataIncomplete'));
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.typeId !== 'string' ||
    record.typeId.trim().length === 0 ||
    typeof record.key !== 'string' ||
    record.key.trim().length === 0 ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.value !== 'string' ||
    typeof record.sort !== 'number' ||
    !Number.isFinite(record.sort) ||
    typeof record.visible !== 'boolean'
  ) {
    throw new Error($t('page.infra.config.dataFieldsMissing'));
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
          ? $t('page.infra.config.dataNotReady')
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
      const values = (await formApi.getValues()) as Record<string, unknown>;
      if (!isCurrent()) return;
      const data = normalizeDataValues(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );
      if (!data) {
        return;
      }
      await (mode.value === 'edit'
        ? updateConfigData(data, operation.config)
        : createConfigData(data, operation.config));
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
      await formApi.resetForm();
      return;
    }

    const data = modalApi.getData() as
      | ConfigDataFormModalData
      | null
      | undefined;

    if (data === null || data === undefined || isCreatePrefill(data)) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues({
        lockTypeId:
          data !== null && data !== undefined && Boolean(data.lockTypeId),
        sort: 0,
        typeId: data === null || data === undefined ? undefined : data.typeId,
        visible: true,
      });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.infra.config.missingDataId');
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getConfigData(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertLoadedConfigData(detail, targetId.value);
      await formApi.setValues({
        ...detail,
        lockTypeId: false,
      });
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
          : $t('page.infra.config.dataLoadFailed');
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

function emptyToUndefined(value?: null | string) {
  return value === '' || value === null ? undefined : value;
}

function normalizeInputProps(
  value: unknown,
): { valid: false } | { valid: true; value?: string } {
  if (typeof value !== 'string') {
    return { valid: true };
  }

  const inputProps = value.trim();
  if (!inputProps) {
    return { valid: true };
  }

  try {
    JSON.parse(inputProps);
    return { valid: true, value: inputProps };
  } catch {
    ElMessage.error($t('page.infra.config.invalidProps'));
    return { valid: false };
  }
}

function parseFiniteSort(value: unknown): null | number {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === 'string' && value.trim().length > 0) {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) {
      return parsed;
    }
  }
  return null;
}

function parseRequiredBoolean(value: unknown): boolean | null {
  if (typeof value === 'boolean') {
    return value;
  }
  if (value === 'true') {
    return true;
  }
  if (value === 'false') {
    return false;
  }
  return null;
}

function normalizeDataValues(
  values: Record<string, unknown>,
  editTargetId: null | string,
): InfraConfigDataApi.ConfigDataSaveReqVO | undefined {
  const typeId = asOptionalString(values.typeId);
  if (!typeId) {
    ElMessage.error($t('page.infra.config.selectType'));
    return undefined;
  }

  if (typeof values.key !== 'string' || values.key.trim().length === 0) {
    ElMessage.error($t('page.infra.config.keyRequired'));
    return undefined;
  }

  if (typeof values.name !== 'string' || values.name.trim().length === 0) {
    ElMessage.error($t('page.infra.config.nameRequired'));
    return undefined;
  }

  if (typeof values.value !== 'string' || values.value.length === 0) {
    ElMessage.error($t('page.infra.config.valueRequired'));
    return undefined;
  }

  const sort = parseFiniteSort(values.sort);
  if (sort === null) {
    ElMessage.error($t('page.infra.config.orderRequired'));
    return undefined;
  }

  const visible = parseRequiredBoolean(values.visible);
  if (visible === null) {
    ElMessage.error($t('page.infra.config.visibilityRequired'));
    return undefined;
  }

  const inputProps = normalizeInputProps(values.inputProps);
  if (!inputProps.valid) {
    return undefined;
  }

  const empty = editTargetId === null ? undefined : null;
  return {
    description:
      emptyToUndefined(asOptionalString(values.description)) ?? empty,
    id: editTargetId === null ? undefined : editTargetId,
    inputProps: inputProps.value ?? empty,
    inputType: emptyToUndefined(asOptionalString(values.inputType)) ?? empty,
    key: values.key,
    name: values.name,
    remark: emptyToUndefined(asOptionalString(values.remark)) ?? empty,
    sort,
    typeId,
    value: values.value,
    visible,
  };
}

function asOptionalString(value: unknown) {
  return typeof value === 'string' ? value : undefined;
}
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
