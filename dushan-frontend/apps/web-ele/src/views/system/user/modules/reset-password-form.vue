<script lang="ts" setup>
import type { SystemUserApi } from '#/api/system/user';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElButton, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { updateUserPassword } from '#/api/system/user';
import { useSessionOperation } from '#/services/session/operation';

import { usePasswordPolicyState, useResetPasswordFormSchema } from '../data';

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const formData = ref<null | SystemUserApi.UserRespVO>(null);
const passwordPolicyState = usePasswordPolicyState();

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
  },
  layout: 'horizontal',
  schema: useResetPasswordFormSchema(passwordPolicyState),
  showDefaultActions: false,
});

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (!formData.value)
      throw new Error($t('page.system.user.missingResetUser'));
    const targetId = formData.value.id;
    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as {
        password: string;
      };
      if (!isCurrent()) return;
      await updateUserPassword(targetId, values.password, operation.config);
      if (!isCurrent()) return;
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
      formData.value = null;
      return;
    }

    const data = modalApi.getData() as SystemUserApi.UserRespVO;
    formData.value = data;
    await formApi.setValues({
      id: data.id,
      password: '',
      username: data.username,
    });
  },
});
</script>

<template>
  <Modal class="w-1/3" :title="$t('recovery.submit')">
    <ElAlert
      v-if="passwordPolicyState.error.value"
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
