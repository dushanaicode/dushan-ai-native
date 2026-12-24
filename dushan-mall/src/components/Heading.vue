<script setup lang="ts">
import { watchEffect } from 'vue'
import { back, t, type Word } from '../core/ui'

const props = defineProps<{ title: Word; root?: boolean }>()
watchEffect(() => uni.setNavigationBarTitle({ title: t(props.title) }))
</script>

<template>
  <!-- #ifdef H5 -->
  <view class="bar">
    <view v-if="!root" class="previous" :aria-label="t('back')" @click="back">
      <wd-icon name="arrow-left" size="22px" />
    </view>
    <view class="heading">{{ t(title) }}</view>
  </view>
  <!-- #endif -->
</template>

<style scoped>
.bar {
  display: flex;
  align-items: center;
  justify-content: center;
  position: relative;
  background: var(--paper);
  padding: env(safe-area-inset-top) 0 0;
  height: calc(48px + env(safe-area-inset-top));
  margin: 0 var(--bleed) var(--gap);
}
.previous {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 48px;
  height: 48px;
  position: absolute;
  left: 0;
}
</style>
