<script lang="ts" setup>
import type { SystemRoleApi } from '#/api/system/role';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { createRole, getRole, updateRole } from '#/api/system/role';
import { useSessionOperation } from '#/services/session/operation';

import { isSuperAdminRole, useFormSchema } from '../data';

defineOptions({ name: 'SystemRoleForm' });

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetRoleId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
const isReadOnlyTarget = ref(false);

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.role.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.role.entity')]),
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

function setFieldsDisabled(disabled: boolean) {
  formApi.updateSchema([
    { disabled, fieldName: 'name' },
    { disabled, fieldName: 'code' },
    { disabled, fieldName: 'sort' },
    { disabled, fieldName: 'remark' },
  ]);
}

function resetState() {
  mode.value = 'create';
  targetRoleId.value = null;
  detailReady.value = true;
  loadError.value = '';
  isReadOnlyTarget.value = false;
  setFieldsDisabled(false);
  modalApi.setState({ confirmDisabled: false });
}

function assertRoleDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemRoleApi.RoleDetailRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [$t('page.system.role.entity')]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.code !== 'string' ||
    record.code.trim().length === 0 ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.sort !== 'number' ||
    !Number.isInteger(record.sort)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [$t('page.system.role.entity')]),
    );
  }
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (isReadOnlyTarget.value) {
      ElMessage.info($t('page.system.role.superAdminReadonly'));
      return;
    }
    if (
      mode.value === 'edit' &&
      (!detailReady.value || targetRoleId.value === null)
    ) {
      const message =
        loadError.value === ''
          ? $t('page.system.common.notReady', [$t('page.system.role.entity')])
          : loadError.value;
      ElMessage.error(message);
      return;
    }
    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    modalApi.lock();
    try {
      const data = (await formApi.getValues()) as SystemRoleApi.RoleSaveReqVO;
      if (!isCurrent()) return;

      await (mode.value === 'edit'
        ? updateRole(
            { ...data, id: targetRoleId.value!, remark: data.remark ?? null },
            operation.config,
          )
        : createRole(data, operation.config));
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
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetState();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemRoleApi.RoleRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    isReadOnlyTarget.value = false;
    setFieldsDisabled(false);
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetRoleId.value = null;
      loadError.value = $t('page.system.common.missingDetailId', [
        $t('page.system.role.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetRoleId.value = data.id;
    if (isSuperAdminRole(data)) {
      isReadOnlyTarget.value = true;
      setFieldsDisabled(true);
      await formApi.setValues({
        code: data.code,
        id: data.id,
        name: data.name,
        remark: data.remark,
        sort: data.sort,
      });
      if (!isCurrent()) return;
      modalApi.setState({ confirmDisabled: true });
      return;
    }
    modalApi.lock();
    try {
      const detail = await getRole(data.id);
      if (!isCurrent()) return;
      assertRoleDetail(detail, data.id);
      await formApi.setValues({
        code: detail.code,
        id: detail.id,
        name: detail.name,
        remark: detail.remark,
        sort: detail.sort,
      });
      if (!isCurrent()) return;
      if (isSuperAdminRole(detail)) {
        isReadOnlyTarget.value = true;
        detailReady.value = false;
        setFieldsDisabled(true);
        modalApi.setState({ confirmDisabled: true });
        return;
      }
      detailReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      detailReady.value = false;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.common.loadFailed', [
              $t('page.system.role.entity'),
            ]);
      const resolved = getErrorMessage(error, fallback).trim();
      loadError.value = resolved.length > 0 ? resolved : fallback;
      modalApi.setState({ confirmDisabled: true });
      notifyError(error, loadError.value);
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal :title="title">
    <ElAlert
      v-if="isReadOnlyTarget"
      :closable="false"
      :title="$t('page.system.role.superAdminReadonly')"
      class="mx-4 mb-3"
      show-icon
      type="info"
    />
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
