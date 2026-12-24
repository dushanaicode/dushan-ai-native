<script setup lang="ts">
import { ref, shallowReactive } from 'vue'
import { open, t, useTask } from '../core/ui'
import { check, dismiss, refused, resend, storageKey, type PendingItem } from '../modules/trade/pending'
import ConfirmAction from './ConfirmAction.vue'
import Price from './Price.vue'

const confirmation = ref<InstanceType<typeof ConfirmAction>>()

defineProps<{ items: PendingItem[]; orderId?: string; checkout?: boolean }>()
const emit = defineEmits<{ resolved: [id: string]; rejected: [failure: unknown] }>()
const { busy, error, run } = useTask()
const folded = shallowReactive(new Set<PendingItem>())

function verify(item: PendingItem) {
  run(async () => {
    const id = await check(item)
    if (id !== null) emit('resolved', id)
  })
}

function retry(item: PendingItem) {
  run(async () => {
    try {
      emit('resolved', await resend(item))
    } catch (failure) {
      if (item.priceChange) emit('rejected', item.priceChange)
      else if (refused(failure)) emit('rejected', failure)
      throw failure
    }
  })
}

function clear(item: PendingItem) {
  run(async () => {
    if (await confirmation.value!.ask('clearConfirm')) dismiss(item)
  })
}
</script>

<template>
  <ConfirmAction ref="confirmation" />
  <view v-for="item in items" :key="storageKey(item.reference)" class="section stack notice">
    <view v-if="checkout && item.input" class="heading">{{ t('sameSku') }}</view>
    <view v-else class="heading">
      {{ t('requestKey' in item.reference ? 'pendingOrder' : 'pendingRefund') }}
    </view>
    <view v-if="item.label" class="label">{{ item.label }}</view>
    <view v-if="item.input && 'skuId' in item.input" class="price">
      <Price :fen="item.input.expectedUnitPriceFen * item.input.quantity" />
    </view>
    <view v-if="'orderId' in item.reference && !item.label" class="code">
      {{ t('order') }} · {{ item.reference.orderId }}
    </view>
    <wd-button
      v-if="'orderId' in item.reference && item.reference.orderId !== orderId"
      type="text"
      @click="open('order?id=' + item.reference.orderId)"
    >
      {{ t('relatedOrder') }}
    </wd-button>
    <wd-button v-else-if="folded.has(item)" type="text" @click="folded.delete(item)">
      {{ t('resume') }}
    </wd-button>
    <template v-else>
      <view class="code">
        {{ 'requestKey' in item.reference ? item.reference.requestKey : item.reference.applyKey }}
      </view>
      <view v-if="item.phase === 'sending' || item.phase === 'checking'" class="muted">
        {{ t(item.phase === 'sending' ? 'sending' : 'verifying') }}
      </view>
      <template v-else>
        <view class="muted">{{ t(item.phase === 'empty' ? 'notFound' : 'verifyHint') }}</view>
        <view v-if="!item.input" class="muted">{{ t('noOriginal') }}</view>
        <wd-button
          v-if="item.input && !item.priceChange && item.phase === 'empty'"
          block
          :disabled="busy"
          @click="retry(item)"
        >
          {{ t('resend') }}
        </wd-button>
        <view class="between wrap">
          <wd-button type="text" :disabled="busy" @click="verify(item)">{{ t('verify') }}</wd-button>
          <wd-button v-if="item.phase === 'empty'" type="text" :disabled="busy" @click="clear(item)">
            {{ t('clearRecord') }}
          </wd-button>
          <wd-button type="text" :disabled="busy" @click="folded.add(item)">{{ t('later') }}</wd-button>
        </view>
      </template>
    </template>
  </view>
  <view v-if="error" class="notice">{{ error }}</view>
</template>
