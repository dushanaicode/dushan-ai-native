<script setup lang="ts">
import type { VbenFormSchema } from '#/adapter/form';

import { computed } from 'vue';

import { ProfilePasswordSetting, z } from '@vben/common-ui';

import { ElMessage } from 'element-plus';

import { $t } from '#/locales';

const formSchema = computed((): VbenFormSchema[] => {
  return [
    {
      fieldName: 'oldPassword',
      label: $t('authentication.changePassword.oldPassword'),
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.changePassword.oldPasswordTip'),
      },
    },
    {
      fieldName: 'newPassword',
      label: $t('authentication.changePassword.newPassword'),
      component: 'VbenInputPassword',
      componentProps: {
        passwordStrength: true,
        placeholder: $t('authentication.changePassword.newPasswordTip'),
      },
    },
    {
      fieldName: 'confirmPassword',
      label: $t('authentication.changePassword.confirmPassword'),
      component: 'VbenInputPassword',
      componentProps: {
        passwordStrength: true,
        placeholder: $t('authentication.changePassword.confirmPasswordTip'),
      },
      dependencies: {
        rules(values) {
          const { newPassword } = values;
          return z
            .string({
              required_error: $t(
                'authentication.changePassword.confirmPasswordTip',
              ),
            })
            .min(1, {
              message: $t('authentication.changePassword.confirmPasswordTip'),
            })
            .refine((value) => value === newPassword, {
              message: $t('authentication.changePassword.mismatch'),
            });
        },
        triggerFields: ['newPassword'],
      },
    },
  ];
});

function handleSubmit() {
  ElMessage.success($t('page.profile.passwordChanged'));
}
</script>
<template>
  <ProfilePasswordSetting
    class="w-1/3"
    :form-schema="formSchema"
    @submit="handleSubmit"
  />
</template>
