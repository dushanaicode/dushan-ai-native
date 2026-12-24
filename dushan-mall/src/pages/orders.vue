<script setup lang="ts">
import { onPullDownRefresh, onReachBottom, onShow } from '@dcloudio/uni-app'
import { ref } from 'vue'
import Heading from '../components/Heading.vue'
import OrderItem from '../components/OrderItem.vue'
import Pending from '../components/Pending.vue'
import Tabs from '../components/Tabs.vue'
import type { Order } from '../core/types'
import { open, requireMember, t, useTask } from '../core/ui'
import { localTime, orders, state } from '../modules/trade'
import { pending } from '../modules/trade/pending'

const { busy, error, run } = useTask()
const items = ref<Order[]>([])
const more = ref(true)
let page = 0

function load(reset: boolean) {
  return run(async () => {
    if (!requireMember()) return
    const next = reset ? 1 : page + 1
    const result = await orders(next)
    items.value = reset ? result.items : items.value.concat(result.items)
    more.value = items.value.length < result.total
    page = next
  })
}

function link(item: Order) {
  if (item.reviewRequired) return t('details')
  if (item.refundState !== null) return t('refundInfo')
  if (item.state === 'WAIT_PAY') return t('payInfo')
  if (item.state === 'SHIPPED') return t('tracking')
  return t('details')
}
function view(id: string) {
  open('order?id=' + id)
}

onShow(() => load(true))
onReachBottom(() => {
  if (more.value) load(false)
})
onPullDownRefresh(async () => {
  try {
    await load(true)
  } finally {
    uni.stopPullDownRefresh()
  }
})
</script>

<template>
  <view class="screen">
    <Heading title="orders" root />
    <Pending :items="pending" @resolved="view" />
    <view v-if="error" class="notice between">
      {{ error }}
      <wd-button type="text" @click="load(true)">{{ t('refresh') }}</wd-button>
    </view>
    <view v-for="item in items" :key="item.id" class="section stack">
      <view class="between" @click="view(item.id)">
        <view class="muted row">
          <wd-icon name="time" size="16px" />
          {{ localTime(item.createTime).slice(0, 10) }}
        </view>
        <wd-tag type="primary">{{ t(state(item)) }}</wd-tag>
      </view>
      <view @click="view(item.id)"><OrderItem :item="item" /></view>
      <view class="between split">
        <view class="grow code" @click="view(item.id)">
          <view>{{ t('number') }}</view>
          <view class="reference">{{ item.orderNo }}</view>
        </view>
        <wd-button
          size="small"
          plain
          :type="
            item.state === 'WAIT_PAY' || item.refundState !== null || item.state === 'SHIPPED'
              ? 'primary'
              : 'info'
          "
          @click="view(item.id)"
        >
          {{ link(item) }}
        </wd-button>
      </view>
    </view>
    <wd-skeleton v-if="busy" theme="paragraph" animation="gradient" />
    <wd-status-tip v-else-if="!error && !items.length" :tip="t('noOrders')">
      <template #image><wd-icon name="note" size="48px" /></template>
    </wd-status-tip>
    <view v-else-if="!error && !more" class="hint">{{ t('end') }}</view>
    <Tabs active="orders" />
  </view>
</template>
<style scoped>
.reference {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
