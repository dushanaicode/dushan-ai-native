<script setup lang="ts">
import type { Order } from '../core/types'
import { t } from '../core/ui'
import Price from './Price.vue'

defineProps<{ item: Order }>()
</script>
<template>
  <view class="row">
    <view class="placeholder">
      <wd-icon :name="item.fulfillmentType === 'MANUAL' ? 'read' : 'goods'" size="33px" />
    </view>
    <view class="grow">
      <view class="label">{{ item.productName }}</view>
      <view class="muted gap">{{ item.specText === null ? t('standard') : item.specText }}</view>
      <view class="muted gap">{{ t(item.fulfillmentType) }} × {{ item.quantity }}</view>
    </view>
    <Price :fen="item.amountFen" />
  </view>
</template>
<style scoped>
.row {
  --price-size: 18px;
  align-items: flex-start;
}
.placeholder {
  width: 68px;
  height: 68px;
  background: var(--wash);
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--small);
  color: var(--muted);
}
</style>
