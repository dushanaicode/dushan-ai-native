<script setup lang="ts">
import { Page } from '@vben/common-ui';

import ApprovalList from '../components/approval-list.vue';

defineOptions({ name: 'BpmCc' });
</script>

<template>
  <Page auto-content-height>
    <ApprovalList kind="cc" />
  </Page>
</template>
