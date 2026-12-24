<script lang="ts" setup>
import type { InfraConfigTypeApi } from '#/api/infra/config/type';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createConfigType,
  getConfigType,
  updateConfigType,
} from '#/api/infra/config/type';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useTypeFormSchema } from '../data';

defineOptions({ name: 'InfraConfigTypeForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const dictionary = useDictionary();
const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.infra.config.type')])
    : $t('ui.actionTitle.create', [$t('page.infra.config.type')]),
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

function assertLoadedConfigType(
  detail: unknown,
  expectedId: string,
): asserts detail is InfraConfigTypeApi.ConfigTypeRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error($t('page.infra.config.typeIncomplete'));
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.code !== 'string' ||
    record.code.trim().length === 0 ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error($t('page.infra.config.typeFieldsMissing'));
  }
  if (typeof record.module !== 'string' || record.module.trim().length === 0) {
    throw new Error($t('page.infra.config.moduleNotLoaded'));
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
          ? $t('page.infra.config.typeNotReady')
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
      const values =
        (await formApi.getValues()) as InfraConfigTypeApi.ConfigTypeSaveReqVO;
      if (!isCurrent()) return;
      const data = normalizeTypeValues(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );
      if (!data) {
        return;
      }
      await (mode.value === 'edit'
        ? updateConfigType(data, operation.config)
        : createConfigType(data, operation.config));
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
      | null
      | Partial<InfraConfigTypeApi.ConfigTypeRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues({
        module: 'system',
        status: SwitchStatus.ENABLED,
      });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.infra.config.missingTypeId');
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getConfigType(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertLoadedConfigType(detail, targetId.value);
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
          : $t('page.infra.config.typeLoadFailed');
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

function normalizeTypeValues(
  values: InfraConfigTypeApi.ConfigTypeSaveReqVO,
  editTargetId: null | string,
): InfraConfigTypeApi.ConfigTypeSaveReqVO | undefined {
  if (typeof values.module !== 'string' || values.module.trim().length === 0) {
    ElMessage.error($t('page.infra.config.selectOwnerModule'));
    return undefined;
  }
  const moduleValue = values.module.trim();
  const allowedModules = dictionary.getDictOptions(
    DICT_TYPE.INFRA_CONFIG_MODULE,
    'string',
  );
  if (
    allowedModules.length > 0 &&
    !allowedModules.some((item) => item.value === moduleValue)
  ) {
    ElMessage.error($t('page.infra.config.invalidModule'));
    return undefined;
  }

  const status = Number(values.status);
  if (!Number.isFinite(status)) {
    ElMessage.error($t('page.infra.config.invalidStatus'));
    return undefined;
  }

  const empty = editTargetId === null ? undefined : null;
  return {
    code: values.code,
    id: editTargetId === null ? undefined : editTargetId,
    module: moduleValue,
    name: values.name,
    remark: emptyToUndefined(values.remark) ?? empty,
    status,
  };
}
</script>

<template>
  <Modal :title="title" class="w-1/3">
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
