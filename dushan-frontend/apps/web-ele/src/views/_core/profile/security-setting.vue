<script setup lang="ts">
import { computed } from 'vue';

import { ProfileSecuritySetting } from '@vben/common-ui';

import { $t } from '#/locales';

const formSchema = computed(() => {
  return [
    {
      value: true,
      fieldName: 'accountPassword',
      label: $t('page.profile.accountPassword'),
      description: $t('page.profile.strength'),
    },
    {
      value: true,
      fieldName: 'securityPhone',
      label: $t('page.profile.recoveryPhone'),
      description: $t('page.profile.linkedPhone'),
    },
    {
      value: true,
      fieldName: 'securityQuestion',
      label: $t('page.profile.securityQuestion'),
      description: $t('page.profile.noQuestion'),
    },
    {
      value: true,
      fieldName: 'securityEmail',
      label: $t('page.profile.recoveryEmail'),
      description: $t('page.profile.linkedEmail'),
    },
    {
      value: false,
      fieldName: 'securityMfa',
      label: $t('page.profile.mfa'),
      description: $t('page.profile.noMfa'),
    },
  ];
});
</script>
<template>
  <ProfileSecuritySetting :form-schema="formSchema" />
</template>
