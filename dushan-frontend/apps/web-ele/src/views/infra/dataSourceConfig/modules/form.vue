<script lang="ts" setup>
import type { InfraDataSourceConfigApi } from '#/api/infra/data-source-config';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createDataSourceConfig,
  getDataSourceConfig,
  updateDataSourceConfig,
} from '#/api/infra/data-source-config';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'InfraDataSourceConfigForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
const editingIsDefault = ref(false);
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.infra.dataSourceConfig.dataSource')])
    : $t('ui.actionTitle.create', [
        $t('page.infra.dataSourceConfig.dataSource'),
      ]),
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
  editingIsDefault.value = false;
  modalApi.setState({ confirmDisabled: false });
}

function assertDataSourceConfigDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is InfraDataSourceConfigApi.DataSourceConfigRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error($t('page.infra.dataSourceConfig.detailIncomplete'));
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.dbType !== 'string' ||
    record.dbType.trim().length === 0 ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status) ||
    typeof record.isDefault !== 'boolean'
  ) {
    throw new Error($t('page.infra.dataSourceConfig.fieldsMissing'));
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
          ? $t('page.infra.dataSourceConfig.detailNotReady')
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
      const data = normalizeDataSourceValues(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );
      if (!data) {
        return;
      }

      await (mode.value === 'edit'
        ? updateDataSourceConfig(data, operation.config)
        : createDataSourceConfig(data, operation.config));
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
      | Partial<InfraDataSourceConfigApi.DataSourceConfigRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues({
        echo: false,
        isDefault: false,
        maxOverflow: 20,
        poolRecycle: 3600,
        poolSize: 10,
        poolTimeout: 30,
        sourceType: 1,
        status: SwitchStatus.ENABLED,
      });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    editingIsDefault.value = false;
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.infra.dataSourceConfig.missingId');
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getDataSourceConfig(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertDataSourceConfigDetail(detail, targetId.value);
      editingIsDefault.value = detail.isDefault;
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
          : $t('page.infra.dataSourceConfig.loadFailed');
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

function normalizeDataSourceValues(
  values: Record<string, unknown>,
  editTargetId: null | string,
): InfraDataSourceConfigApi.DataSourceConfigSaveReqVO | undefined {
  if (typeof values.name !== 'string' || values.name.trim().length === 0) {
    ElMessage.error($t('page.infra.dataSourceConfig.nameRequired'));
    return undefined;
  }
  if (typeof values.dbType !== 'string' || values.dbType.trim().length === 0) {
    ElMessage.error($t('page.infra.dataSourceConfig.databaseRequired'));
    return undefined;
  }

  const trimmedUrl = normalizeUrl(values.url);
  const url = trimmedUrl.length > 0 ? trimmedUrl : undefined;

  const status = Number(values.status);
  const isDefault = toBoolean(values.isDefault);

  if (editingIsDefault.value && !isDefault) {
    ElMessage.warning($t('page.infra.dataSourceConfig.cannotUnsetDefault'));
    return undefined;
  }

  if (editingIsDefault.value && status === SwitchStatus.DISABLED) {
    ElMessage.warning($t('page.infra.dataSourceConfig.cannotDisableDefault'));
    return undefined;
  }

  if (isDefault && status !== SwitchStatus.ENABLED) {
    ElMessage.warning($t('page.infra.dataSourceConfig.defaultMustBeEnabled'));
    return undefined;
  }

  const empty = editTargetId === null ? undefined : null;
  return {
    dbType: values.dbType,
    echo: toBoolean(values.echo),
    id: editTargetId === null ? undefined : editTargetId,
    isDefault,
    maxOverflow: Number(values.maxOverflow),
    name: values.name.trim(),
    poolRecycle: Number(values.poolRecycle),
    poolSize: Number(values.poolSize),
    poolTimeout: Number(values.poolTimeout),
    remark: toOptionalString(values.remark) ?? empty,
    sourceType: Number(values.sourceType),
    status,
    url,
  };
}

function normalizeUrl(url: unknown) {
  return typeof url === 'string' ? url.trim() : '';
}

function toBoolean(value: unknown) {
  if (typeof value === 'boolean') {
    return value;
  }
  if (value === 'true') {
    return true;
  }
  if (value === 'false') {
    return false;
  }
  return Boolean(value);
}

function toOptionalString(value: unknown) {
  if (typeof value !== 'string') {
    return undefined;
  }
  const trimmedValue = value.trim();
  return trimmedValue.length > 0 ? trimmedValue : undefined;
}
</script>

<template>
  <Modal :title="title" class="w-[min(960px,calc(100vw-32px))]">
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
