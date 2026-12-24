<script setup lang="ts">
import type { AuthApi } from '#/api/core/auth';

import { onMounted, ref } from 'vue';

import { ElAlert, ElButton, ElMessage } from 'element-plus';

import { useVbenForm, z } from '#/adapter/form';
import { updateUserProfilePassword } from '#/api/core/profile';
import { notifyError } from '#/api/error-feedback';
import { $t } from '#/locales';
import {
  checkPasswordLength,
  loadPasswordPolicy,
  passwordLengthMessage,
} from '#/services/password-policy';
import { useSessionOperation } from '#/services/session/operation';
import { useAuthStore } from '#/store';

const operation = useSessionOperation();

const authStore = useAuthStore();
const passwordPolicy = ref<AuthApi.PasswordPolicyRespVO>();
const policyLoading = ref(false);
const policyError = ref('');

async function fetchPasswordPolicy() {
  policyLoading.value = true;
  policyError.value = '';
  try {
    passwordPolicy.value = await loadPasswordPolicy();
  } catch (error) {
    passwordPolicy.value = undefined;
    policyError.value =
      error instanceof Error && error.message.trim().length > 0
        ? $t('page.profile.policyError', [error.message])
        : $t('page.profile.policyUnavailable');
  } finally {
    policyLoading.value = false;
  }
}

onMounted(fetchPasswordPolicy);

function passwordRules(requiredMessage: string) {
  return z
    .string({ message: requiredMessage })
    .min(1, requiredMessage)
    .superRefine((value, ctx) => {
      const policy = passwordPolicy.value;
      if (!value || !policy) return;
      const issue = checkPasswordLength(value, policy);
      if (issue)
        ctx.addIssue({
          code: 'custom',
          message: passwordLengthMessage(issue, policy),
        });
    });
}

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    labelWidth: 90,
  },
  handleSubmit: async (values) => {
    if (!operation.isCurrent()) return;
    await updateUserProfilePassword(
      {
        newPassword: values.newPassword as string,
        oldPassword: values.oldPassword as string,
      },
      operation.config,
    );
    if (!operation.isCurrent()) return;
    ElMessage.success($t('authentication.changePassword.successRelogin'));
    await formApi.resetForm();
    if (!operation.isCurrent()) return;
    try {
      await authStore.logout(false, operation.config.__session);
    } catch (error) {
      notifyError(error, $t('authentication.signOutUnconfirmed'));
    }
  },
  resetButtonOptions: {
    show: false,
  },
  schema: [
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.changePassword.oldPasswordTip'),
      },
      fieldName: 'oldPassword',
      label: $t('authentication.changePassword.oldPassword'),
      rules: z
        .string({ message: $t('authentication.changePassword.oldPasswordTip') })
        .min(1, $t('authentication.changePassword.oldPasswordTip'))
        .superRefine((value, ctx) => {
          const policy = passwordPolicy.value;
          if (
            policy &&
            new TextEncoder().encode(value).length > policy.maxBytes
          )
            ctx.addIssue({
              code: 'custom',
              message: passwordLengthMessage('tooLong', policy),
            });
        }),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        passwordStrength: true,
        placeholder: $t('authentication.changePassword.newPasswordTip'),
      },
      dependencies: {
        rules(values) {
          return passwordRules(
            $t('authentication.changePassword.newPasswordTip'),
          ).refine(
            (value) => value !== values.oldPassword,
            $t('authentication.changePassword.sameAsOld'),
          );
        },
        triggerFields: ['newPassword', 'oldPassword'],
      },
      fieldName: 'newPassword',
      label: $t('authentication.changePassword.newPassword'),
      rules: 'required',
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.changePassword.confirmPasswordTip'),
      },
      dependencies: {
        rules(values) {
          return passwordRules(
            $t('authentication.changePassword.confirmPasswordTip'),
          ).refine(
            (value) => value === values.newPassword,
            $t('authentication.changePassword.mismatch'),
          );
        },
        triggerFields: ['newPassword', 'confirmPassword'],
      },
      fieldName: 'confirmPassword',
      label: $t('authentication.changePassword.confirmPassword'),
      rules: 'required',
    },
  ],
  submitButtonOptions: {
    content: $t('authentication.changePassword.submit'),
  },
});
</script>

<template>
  <div class="max-w-lg space-y-3">
    <ElAlert
      v-if="policyError"
      :closable="false"
      :title="policyError"
      show-icon
      type="warning"
    >
      <template #default>
        <ElButton
          :loading="policyLoading"
          link
          type="primary"
          @click="fetchPasswordPolicy"
        >
          {{ $t('page.profile.retryPolicy') }}
        </ElButton>
      </template>
    </ElAlert>
    <Form />
  </div>
</template>
