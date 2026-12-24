<script lang="ts" setup>
import type { SystemDeptApi } from '#/api/system/dept';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { createDept, getDept, updateDept } from '#/api/system/dept';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemDeptForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.dept.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.dept.entity')]),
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

function isCreatePrefill(
  data: Partial<SystemDeptApi.DeptRespVO> | { parentId?: string },
): boolean {
  if ('id' in data) {
    return false;
  }
  const keys = Object.keys(data);
  return keys.every((key) => key === 'parentId');
}

function assertDeptDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemDeptApi.DeptRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [$t('page.system.dept.entity')]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.sort !== 'number' ||
    !Number.isInteger(record.sort) ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [$t('page.system.dept.entity')]),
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
          ? $t('page.system.common.notReady', [$t('page.system.dept.entity')])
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
      const values = await formApi.getValues<SystemDeptApi.DeptSaveReqVO>();
      const data = {
        ...values,
        leaderUserId:
          values.leaderUserId === undefined ? null : values.leaderUserId,
      };

      await (mode.value === 'edit'
        ? updateDept(
            {
              ...data,
              id: targetId.value!,
              parentId: data.parentId === '' ? null : (data.parentId ?? null),
              phone: data.phone === '' ? null : (data.phone ?? null),
              email: data.email === '' ? null : (data.email ?? null),
            },
            operation.config,
          )
        : createDept(data, operation.config));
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
      | Partial<SystemDeptApi.DeptRespVO>
      | undefined
      | { parentId?: string };

    if (data === null || data === undefined || isCreatePrefill(data)) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      if (data !== null && data !== undefined && 'parentId' in data) {
        await formApi.setValues({
          parentId: data.parentId,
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
      loadError.value = $t('page.system.common.missingDetailId', [
        $t('page.system.dept.entity'),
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
      const detail = await getDept(editId);
      if (!isCurrent()) {
        return;
      }
      assertDeptDetail(detail, editId);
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
          : $t('page.system.common.loadFailed', [
              $t('page.system.dept.entity'),
            ]);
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
