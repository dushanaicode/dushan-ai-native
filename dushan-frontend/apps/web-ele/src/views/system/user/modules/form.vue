<script lang="ts" setup>
import type { SystemUserApi } from '#/api/system/user';

import { computed, ref, watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElButton, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { createUser, getUser, updateUser } from '#/api/system/user';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema, usePasswordPolicyState } from '../data';

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

interface UserFormValues extends SystemUserApi.UserBaseReqVO {
  id?: string;
  password?: string;
}

const mode = ref<'create' | 'edit'>('create');
const targetUserId = ref<null | string>(null);
const initialDetail = ref<null | SystemUserApi.UserRespVO>(null);
const detailReady = ref(false);
const loadError = ref('');
const passwordPolicyState = usePasswordPolicyState();

const title = computed(() => {
  return mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('utils.userSelect.user')])
    : $t('ui.actionTitle.create', [$t('utils.userSelect.user')]);
});

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
  },
  layout: 'horizontal',
  schema: useFormSchema(passwordPolicyState, mode),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});

watch(
  mode,
  (nextMode) => {
    const isEdit = nextMode === 'edit';
    formApi.updateSchema([
      { disabled: isEdit, fieldName: 'username' },
      { fieldName: 'password', hide: isEdit },
    ]);
  },
  { flush: 'sync', immediate: true },
);

function resetModalState() {
  mode.value = 'create';
  targetUserId.value = null;
  initialDetail.value = null;
  detailReady.value = false;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function lockEditError(message: string, error?: unknown) {
  detailReady.value = false;
  initialDetail.value = null;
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
      mode.value === 'edit' &&
      (!detailReady.value ||
        targetUserId.value === null ||
        initialDetail.value === null)
    ) {
      const message =
        loadError.value === ''
          ? $t('page.system.common.notReady', [$t('utils.userSelect.user')])
          : loadError.value;
      ElMessage.error(message);
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const values = (await formApi.getValues()) as UserFormValues;
    if (!isCurrent()) return;
    if (mode.value === 'edit' && !Array.isArray(values.postIds)) {
      ElMessage.error($t('page.system.user.postsNotReady'));
      return;
    }
    if (
      mode.value === 'create' &&
      values.postIds !== undefined &&
      !Array.isArray(values.postIds)
    ) {
      ElMessage.error($t('page.system.user.invalidPosts'));
      return;
    }

    modalApi.lock();
    try {
      if (mode.value === 'edit') {
        const data = buildEditPayload(
          targetUserId.value!,
          initialDetail.value!,
          values,
        );
        await updateUser(data, operation.config);
        if (!isCurrent()) return;
      } else {
        const data = buildCreatePayload(values);
        await createUser(data, operation.config);
        if (!isCurrent()) return;
      }
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
      emit('success');
      modalApi.close();
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetModalState();
      return;
    }

    resetModalState();
    const data = modalApi.getData() as
      | null
      | Partial<SystemUserApi.UserRespVO>
      | undefined;
    const isCreateEntry =
      data === null ||
      data === undefined ||
      (typeof data === 'object' && Object.keys(data).length === 0);

    if (isCreateEntry) {
      mode.value = 'create';
      detailReady.value = true;
      await formApi.setValues({ postIds: [] });
      return;
    }

    mode.value = 'edit';
    modalApi.setState({ confirmDisabled: true });
    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      lockEditError(
        $t('page.system.common.missingDetailId', [$t('utils.userSelect.user')]),
      );
      return;
    }

    targetUserId.value = data.id;
    modalApi.lock();
    try {
      const detail = await getUser(data.id);
      if (!isCurrent()) return;
      if (detail.id !== data.id) {
        throw new Error($t('page.system.user.idMismatch'));
      }
      initialDetail.value = detail;
      await formApi.setValues({
        ...detail,
        email: detail.email ?? '',
        mobile: detail.mobile ?? '',
        postIds: Array.isArray(detail.postIds) ? [...detail.postIds] : [],
        remark: detail.remark ?? '',
      });
      if (!isCurrent()) return;
      detailReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      const fallback =
        error instanceof Error && error.message.trim().length > 0
          ? error.message
          : $t('page.system.common.loadFailed', [$t('utils.userSelect.user')]);
      const resolved = getErrorMessage(error, fallback).trim();
      lockEditError(resolved.length > 0 ? resolved : fallback, error);
    } finally {
      modalApi.unlock();
    }
  },
});

function normalizeOptionalString(
  value: '' | null | string | undefined,
): null | string {
  return value === '' || value === null || value === undefined ? null : value;
}

function normalizeOptionalNumber(
  value: '' | null | number | undefined,
): null | number {
  return value === '' || value === null || value === undefined ? null : value;
}

function sameStringSet(left: string[], right: string[]): boolean {
  const leftSet = new Set(left);
  const rightSet = new Set(right);
  if (leftSet.size !== rightSet.size) return false;
  for (const item of rightSet) {
    if (!leftSet.has(item)) return false;
  }
  return true;
}

function buildCreatePayload(
  values: UserFormValues,
): SystemUserApi.UserCreateReqVO {
  if (typeof values.password !== 'string' || values.password.length === 0) {
    throw new Error($t('page.system.user.passwordRequired'));
  }
  const payload: SystemUserApi.UserCreateReqVO = {
    nickname: values.nickname,
    password: values.password,
    username: values.username,
  };
  const deptId = normalizeOptionalString(values.deptId);
  if (deptId !== null) payload.deptId = deptId;
  const email = normalizeOptionalString(values.email);
  if (email !== null) payload.email = email;
  const mobile = normalizeOptionalString(values.mobile);
  if (mobile !== null) payload.mobile = mobile;
  const remark = normalizeOptionalString(values.remark);
  if (remark !== null) payload.remark = remark;
  const sex = normalizeOptionalNumber(values.sex);
  if (sex !== null) payload.sex = sex;
  const avatar = normalizeOptionalString(values.avatar);
  if (avatar !== null) payload.avatar = avatar;
  if (Array.isArray(values.postIds) && values.postIds.length > 0) {
    payload.postIds = [...values.postIds];
  }
  return payload;
}

function buildEditPayload(
  userId: string,
  initial: SystemUserApi.UserRespVO,
  values: UserFormValues,
): SystemUserApi.UserUpdateReqVO {
  const payload: SystemUserApi.UserUpdateReqVO = {
    id: userId,
    nickname: values.nickname,
    username: values.username,
  };

  const nextDeptId = normalizeOptionalString(values.deptId);
  const prevDeptId = normalizeOptionalString(initial.deptId);
  if (nextDeptId !== prevDeptId) {
    payload.deptId = nextDeptId;
  }

  const nextPostIds = values.postIds as string[];
  const prevPostIds = Array.isArray(initial.postIds) ? initial.postIds : [];
  if (!sameStringSet(nextPostIds, prevPostIds)) {
    payload.postIds = [...nextPostIds];
  }

  for (const field of ['email', 'mobile', 'remark', 'avatar'] as const) {
    const nextVal = normalizeOptionalString(values[field]);
    const prevVal = normalizeOptionalString(initial[field]);
    if (nextVal !== prevVal) {
      payload[field] = nextVal;
    }
  }

  const nextSex = normalizeOptionalNumber(values.sex);
  const prevSex = normalizeOptionalNumber(initial.sex);
  if (nextSex !== prevSex) {
    payload.sex = nextSex;
  }

  return payload;
}
</script>

<template>
  <Modal :title="title" class="w-[min(820px,calc(100vw-2rem))]">
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <ElAlert
      v-if="mode === 'create' && passwordPolicyState.error.value"
      :closable="false"
      :title="passwordPolicyState.error.value"
      class="mx-4 mb-3"
      show-icon
      type="warning"
    >
      <template #default>
        <ElButton
          :loading="passwordPolicyState.loading.value"
          link
          type="primary"
          @click="passwordPolicyState.retry"
        >
          {{ $t('page.system.user.retryPolicy') }}
        </ElButton>
      </template>
    </ElAlert>
    <Form />
  </Modal>
</template>
