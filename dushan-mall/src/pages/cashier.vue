<script setup lang="ts">
import Heading from '../components/Heading.vue'
import Price from '../components/Price.vue'
import { t } from '../core/ui'
import { payMock } from '../modules/pay'
import { useOrder } from '../modules/pay/order'

const { id, order, pay, method, busy, error, run, refresh, change } = useOrder()

function submit() {
  change(async () => {
    if (!order.value || !pay.value) return
    const current = pay.value
    pay.value = undefined
    await payMock(order.value, current)
  })
}

function viewOrder() {
  const pages = getCurrentPages()
  // 两端页面实例的 options 是打开该页时的路由参数。
  const previous = pages[pages.length - 2] as { route: string; options: { id?: string } } | undefined
  if (previous?.route === 'pages/order' && previous.options.id === id.value) uni.navigateBack()
  else uni.redirectTo({ url: '/pages/order?id=' + id.value })
}
</script>

<template>
  <view class="screen">
    <Heading title="cashier" />
    <view v-if="error" class="notice">{{ error }}</view>
    <template v-if="order">
      <view class="section receipt">
        <view class="center">
          <view class="muted">{{ t('due') }}</view>
          <view class="amount" :class="{ large: order.amountFen >= 100000000 }">
            <Price :fen="order.amountFen" />
          </view>
          <view class="label">{{ order.productName }}</view>
        </view>
        <view class="number stack">
          <text class="muted">{{ t('number') }}</text>
          <text class="code">{{ order.orderNo }}</text>
        </view>
      </view>
      <view v-if="method === 'mock'" class="card">
        <view class="heading method">{{ t('payment') }}</view>
        <wd-cell :title="t('mock')" icon="wallet" title-width="78%" :label="t('mockHint')" center>
          <wd-radio-group model-value="mock"><wd-radio value="mock" /></wd-radio-group>
        </wd-cell>
      </view>
      <view v-else-if="method" class="notice row">
        <wd-icon name="info-circle" size="20px" />
        {{ t(method) }}
      </view>
    </template>
    <view class="stack top">
      <wd-button v-if="method === 'mock'" size="large" block :disabled="busy" @click="submit">
        {{ t('mock') }}
      </wd-button>
      <wd-button
        v-else-if="id && method !== 'finished'"
        size="large"
        block
        :disabled="busy"
        @click="run(refresh)"
      >
        {{ t('check') }}
      </wd-button>
      <wd-button
        v-if="order"
        block
        :type="method === 'finished' ? 'primary' : 'text'"
        :disabled="busy"
        @click="viewOrder"
      >
        {{ t('viewOrder') }}
      </wd-button>
    </view>
  </view>
</template>
<style scoped>
.receipt {
  padding-top: 30px;
}
.amount {
  --price-size: 40px;
  margin: 8px 0 12px;
}
.amount.large {
  --price-size: 32px;
}
.number {
  margin-top: 24px;
  gap: 4px;
  padding-top: var(--pad);
  border-top: 1px dashed var(--line);
}
.method {
  margin: var(--pad) var(--pad) 0;
}
</style>
