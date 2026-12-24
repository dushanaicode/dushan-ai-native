<script setup lang="ts">
import { tab, t } from '../core/ui'

defineProps<{ active: Parameters<typeof tab>[0] }>()
</script>

<template>
  <wd-tabbar
    :model-value="active"
    fixed
    :z-index="10"
    safe-area-inset-bottom
    custom-class="mall-nav"
    @change="active !== $event.value && tab($event.value)"
  >
    <wd-tabbar-item name="home" icon="home" :title="t('home')" />
    <wd-tabbar-item name="category" icon="view-module" :title="t('category')" />
    <wd-tabbar-item name="orders" icon="file" :title="t('orderTab')" />
    <wd-tabbar-item name="me" icon="user" :title="t('me')" />
  </wd-tabbar>
</template>
