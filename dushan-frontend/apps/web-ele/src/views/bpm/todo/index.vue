<script setup lang="ts">
import { Page } from '@vben/common-ui';

import ApprovalList from '../components/approval-list.vue';

defineOptions({ name: 'BpmTodo' });
</script>

<template>
  <Page auto-content-height>
    <ApprovalList kind="todo" />
  </Page>
</template>
