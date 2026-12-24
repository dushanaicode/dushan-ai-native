<script setup lang="ts">
import { computed } from 'vue'
import type { Address } from '../core/types'
import { message, t } from '../core/ui'
import { fullAddress } from '../modules/member'

const props = defineProps<{ address: Address }>()
const display = computed(() => {
  try {
    return fullAddress(props.address)
  } catch (error) {
    return message(error)
  }
})
</script>

<template>
  <view>
    <view class="wrap">
      <text class="heading">{{ address.name }}</text>
      <text>{{ address.mobile }}</text>
      <wd-tag v-if="address.defaultStatus" type="primary">{{ t('defaultTag') }}</wd-tag>
    </view>
    <view class="muted gap">{{ display }}</view>
  </view>
</template>
