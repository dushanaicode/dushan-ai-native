<script setup lang="ts">
import { computed } from 'vue'
import type { OrderDetail } from '../core/types'
import { t, type Word } from '../core/ui'
import { localTime, refundStatus } from '../modules/trade'

const props = defineProps<{ order: OrderDetail }>()
const events = computed(() => {
  const order = props.order
  const rows: { time: string; name: Word }[] = []
  function add(time: string | null, name: Word) {
    if (time !== null) rows.push({ time, name })
  }
  add(order.createTime, 'created')
  add(order.paidAt, 'paid')
  add(order.shippedAt, 'SHIPPED')
  add(order.completedAt, order.fulfillmentType === 'MANUAL' ? 'activated' : 'COMPLETED')
  add(order.cancelledAt, 'CANCELLED')
  for (const refund of [...order.refunds].reverse()) {
    add(refund.createTime, 'requested')
    add(refund.reviewedAt, refund.state === 'REJECTED' ? 'REJECTED' : 'approved')
    add(refund.refundedAt, 'REFUNDED')
  }
  return rows.sort((a, b) => a.time.localeCompare(b.time)).reverse()
})
</script>

<template>
  <view class="section">
    <view class="label">{{ t('timeline') }}</view>
    <view class="top">
      <view v-for="(event, index) in events" :key="index" class="between event">
        <text>{{ t(event.name) }}</text>
        <text class="muted fixed">{{ localTime(event.time) }}</text>
      </view>
    </view>
  </view>
  <view v-if="order.refunds.length" class="section stack">
    <view class="label">{{ t('afterSale') }}</view>
    <view v-for="record in order.refunds" :key="record.id" class="panel stack">
      <view class="accent">{{ t(refundStatus(record)) }}</view>
      <view>{{ record.reason }}</view>
      <view v-if="record.reviewNote" class="muted">{{ record.reviewNote }}</view>
      <view class="code">{{ t('refundNumber') }} · {{ record.bizRefundNo }}</view>
    </view>
  </view>
</template>

<style scoped>
.event {
  position: relative;
  padding: 0 0 18px 18px;
  margin-left: 4px;
  font-size: 14px;
}
.event:first-child {
  color: var(--accent);
  font-weight: 600;
}
.event:last-child {
  padding-bottom: 0;
}
.event:not(:last-child)::before {
  content: '';
  position: absolute;
  top: 10px;
  bottom: -10px;
  left: 0;
  border-left: 1px solid var(--line);
}
.event::after {
  content: '';
  position: absolute;
  top: 7px;
  left: -3px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--muted);
}
.event:first-child::after {
  background: var(--accent);
}
</style>
