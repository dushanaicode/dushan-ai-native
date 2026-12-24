<script lang="ts" setup>
import type { SystemUserApi } from '#/api/system/user';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  assignUserRole,
  getSimpleRoleList,
  getUserRoleList,
} from '#/api/system/role';
import { useSessionOperation } from '#/services/session/operation';

import { useAssignRoleFormSchema } from '../data';

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const loadReady = ref(false);
const loadError = ref('');
const targetUserId = ref<null | string>(null);
const authorizationRevision = ref<null | number>(null);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
  },
  layout: 'horizontal',
  schema: useAssignRoleFormSchema(),
  showDefaultActions: false,
});

function sameIdSet(actual: string[], expected: string[]): boolean {
  const actualSet = new Set(actual);
  const expectedSet = new Set(expected);
  if (actualSet.size !== expectedSet.size) return false;
  for (const id of expectedSet) {
    if (!actualSet.has(id)) return false;
  }
  return true;
}

function resetState() {
  loadReady.value = false;
  loadError.value = '';
  targetUserId.value = null;
  authorizationRevision.value = null;
  modalApi.setState({ confirmDisabled: false });
}

function resolveAlertMessage(error: unknown, fallback: string): string {
  const resolved = getErrorMessage(error, fallback).trim();
  return resolved.length > 0 ? resolved : fallback;
}

function lockWithError(message: string, error?: unknown) {
  loadReady.value = false;
  loadError.value = message;
  modalApi.setState({ confirmDisabled: true });
  if (error === undefined) {
    ElMessage.error(message);
  } else {
    notifyError(error, message);
  }
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (
      !loadReady.value ||
      targetUserId.value === null ||
      authorizationRevision.value === null
    ) {
      const message =
        loadError.value === ''
          ? $t('page.system.user.rolesNotReady')
          : loadError.value;
      ElMessage.error(message);
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const values = (await formApi.getValues()) as {
      id?: unknown;
      roleIds?: unknown;
    };
    if (!isCurrent()) return;
    if (!Array.isArray(values.roleIds)) {
      ElMessage.error($t('page.system.user.missingRoles'));
      return;
    }
    const roleIds = values.roleIds as string[];

    modalApi.lock();
    try {
      await assignUserRole(
        targetUserId.value,
        roleIds,
        authorizationRevision.value,
        operation.config,
      );
      if (!isCurrent()) return;
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
      emit('success');
      await modalApi.close();
    } catch (error) {
      if (!isCurrent()) return;
      if (error instanceof BusinessError && error.code === 409) {
        lockWithError(
          resolveAlertMessage(error, $t('page.system.user.rolesChanged')),
          error,
        );
        return;
      }
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.user.saveRolesFailed');
      notifyError(error, fallback);
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetState();
      return;
    }

    resetState();
    modalApi.setState({ confirmDisabled: true });

    const data = modalApi.getData() as
      | null
      | Partial<SystemUserApi.UserRespVO>
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      lockWithError($t('page.system.user.missingRoleUser'));
      return;
    }

    targetUserId.value = data.id;
    modalApi.lock();
    try {
      const [availableRoles, assignment] = await Promise.all([
        getSimpleRoleList(),
        getUserRoleList(data.id),
      ]);
      if (!isCurrent()) return;
      const availableRoleIds = new Set(availableRoles.map((item) => item.id));
      const missingRoleIds = assignment.roleIds.filter(
        (id) => !availableRoleIds.has(id),
      );
      if (missingRoleIds.length > 0) {
        throw new Error($t('page.system.user.unmappedRoles'));
      }

      authorizationRevision.value = assignment.authorizationRevision;
      await formApi.setValues({
        id: data.id,
        nickname: data.nickname,
        roleIds: [...assignment.roleIds],
        username: data.username,
      });
      if (!isCurrent()) return;

      const hydrated = (await formApi.getValues()) as { roleIds?: unknown };
      if (!isCurrent()) return;
      if (
        !Array.isArray(hydrated.roleIds) ||
        !sameIdSet(hydrated.roleIds as string[], assignment.roleIds)
      ) {
        throw new Error($t('page.system.user.uncheckedRoles'));
      }

      loadReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.user.loadRolesFailed');
      lockWithError(resolveAlertMessage(error, fallback), error);
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal class="w-1/3" :title="$t('page.system.user.assignRole')">
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <Form />
  </Modal>
</template>
