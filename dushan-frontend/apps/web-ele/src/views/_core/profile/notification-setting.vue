<script setup lang="ts">
import { computed } from 'vue';

import { ProfileNotificationSetting } from '@vben/common-ui';

import { $t } from '#/locales';

const formSchema = computed(() => {
  return [
    {
      value: true,
      fieldName: 'accountPassword',
      label: $t('page.profile.accountPassword'),
      description: $t('page.profile.userNotifications'),
    },
    {
      value: true,
      fieldName: 'systemMessage',
      label: $t('page.profile.system'),
      description: $t('page.profile.systemNotifications'),
    },
    {
      value: true,
      fieldName: 'todoTask',
      label: $t('page.profile.tasks'),
      description: $t('page.profile.taskNotifications'),
    },
  ];
});
</script>
<template>
  <ProfileNotificationSetting :form-schema="formSchema" />
</template>
