<script lang="ts" setup>
import type { InfraJobApi } from '#/api/infra/job';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { createJob, getJob, updateJob } from '#/api/infra/job';
import { parseCron } from '#/components/cron-tab/cron';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  cronErrorMessage,
  JOB_MONITOR_TIMEOUT_MAX,
  JOB_RETRY_COUNT_MAX,
  JOB_RETRY_INTERVAL_MAX,
  useFormSchema,
} from '../data';

defineOptions({ name: 'InfraJobForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.infra.job.item')])
    : $t('ui.actionTitle.create', [$t('page.infra.job.item')]),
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

function assertJobDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is InfraJobApi.JobRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error($t('page.infra.job.detailIncomplete'));
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.handlerName !== 'string' ||
    record.handlerName.trim().length === 0 ||
    typeof record.cronExpression !== 'string' ||
    record.cronExpression.trim().length === 0 ||
    typeof record.retryCount !== 'number' ||
    !Number.isInteger(record.retryCount) ||
    typeof record.retryInterval !== 'number' ||
    !Number.isInteger(record.retryInterval)
  ) {
    throw new Error($t('page.infra.job.fieldsMissing'));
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
          ? $t('page.infra.job.detailNotReady')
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
      const values = await formApi.getValues();
      if (!isCurrent()) return;
      const data = normalizeJobValues(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );
      if (!data) {
        return;
      }

      await (mode.value === 'edit'
        ? updateJob(data, operation.config)
        : createJob(data, operation.config));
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
      | Partial<InfraJobApi.JobRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues({
        cronExpression: '* * * * *',
        retryCount: 0,
        retryInterval: 0,
      });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.infra.job.missingId');
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getJob(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertJobDetail(detail, targetId.value);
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
          : $t('page.infra.job.loadFailed');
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

function parseBoundedInt(
  value: unknown,
  min: number,
  max: number,
  label: string,
): null | number {
  if (typeof value !== 'number' || !Number.isInteger(value)) {
    ElMessage.error($t('page.infra.job.integerRequired', [label]));
    return null;
  }
  if (value < min || value > max) {
    ElMessage.error($t('page.infra.job.rangeRequired', [label, min, max]));
    return null;
  }
  return value;
}

function parseOptionalHandlerParam(
  value: unknown,
): { valid: false } | { valid: true; value?: string } {
  if (value === undefined || value === null || value === '') {
    return { valid: true, value: undefined };
  }
  if (typeof value !== 'string') {
    ElMessage.error($t('page.infra.job.invalidParams'));
    return { valid: false };
  }
  return { valid: true, value };
}

function parseOptionalMonitorTimeout(
  value: unknown,
): { valid: false } | { valid: true; value?: number } {
  if (value === undefined || value === null || value === '') {
    return { valid: true, value: undefined };
  }
  if (
    typeof value !== 'number' ||
    !Number.isInteger(value) ||
    value < 1 ||
    value > JOB_MONITOR_TIMEOUT_MAX
  ) {
    ElMessage.error(
      $t('page.infra.job.timeoutRange', [JOB_MONITOR_TIMEOUT_MAX]),
    );
    return { valid: false };
  }
  return { valid: true, value };
}

function normalizeJobValues(
  values: Record<string, unknown>,
  editTargetId: null | string,
): InfraJobApi.JobSaveReqVO | undefined {
  if (typeof values.name !== 'string' || values.name.trim().length === 0) {
    ElMessage.error($t('page.infra.job.nameRequired'));
    return undefined;
  }
  if (
    typeof values.handlerName !== 'string' ||
    values.handlerName.trim().length === 0
  ) {
    ElMessage.error($t('page.infra.job.handlerRequired'));
    return undefined;
  }
  if (
    typeof values.cronExpression !== 'string' ||
    values.cronExpression.trim().length === 0
  ) {
    ElMessage.error($t('page.infra.job.cronRequired'));
    return undefined;
  }
  try {
    parseCron(values.cronExpression);
  } catch (error) {
    ElMessage.error(
      error instanceof Error
        ? cronErrorMessage(error)
        : $t('page.infra.job.invalidCronFormat'),
    );
    return undefined;
  }

  const retryCount = parseBoundedInt(
    values.retryCount,
    0,
    JOB_RETRY_COUNT_MAX,
    $t('page.infra.common.retries'),
  );
  if (retryCount === null) {
    return undefined;
  }
  const retryInterval = parseBoundedInt(
    values.retryInterval,
    0,
    JOB_RETRY_INTERVAL_MAX,
    $t('page.infra.job.retryInterval'),
  );
  if (retryInterval === null) {
    return undefined;
  }

  const handlerParam = parseOptionalHandlerParam(values.handlerParam);
  if (!handlerParam.valid) {
    return undefined;
  }

  const monitorTimeout = parseOptionalMonitorTimeout(values.monitorTimeout);
  if (!monitorTimeout.valid) {
    return undefined;
  }

  if (editTargetId !== null && editTargetId.trim().length === 0) {
    ElMessage.error($t('page.infra.job.invalidId'));
    return undefined;
  }

  const empty = editTargetId === null ? undefined : null;
  return {
    cronExpression: values.cronExpression,
    handlerName: values.handlerName,
    handlerParam: handlerParam.value ?? empty,
    id: editTargetId === null ? undefined : editTargetId,
    monitorTimeout: monitorTimeout.value ?? empty,
    name: values.name,
    retryCount,
    retryInterval,
  };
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
