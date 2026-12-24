<script setup lang="ts">
import { onPullDownRefresh } from '@dcloudio/uni-app'
import { computed, ref, watch } from 'vue'
import ConfirmAction from '../components/ConfirmAction.vue'
import Heading from '../components/Heading.vue'
import History from '../components/History.vue'
import OrderItem from '../components/OrderItem.vue'
import Pending from '../components/Pending.vue'
import Price from '../components/Price.vue'
import { open, t, tab } from '../core/ui'
import { useOrder } from '../modules/pay/order'
import { actions, key, state, update } from '../modules/trade'
import { forRefund, pending, refused, submit } from '../modules/trade/pending'

const confirmation = ref<InstanceType<typeof ConfirmAction>>()

const { id, order, method, busy, error, run, refresh, change } = useOrder()
const allowed = computed(() => {
  if (!order.value) return
  const flags = actions(order.value)
  flags.pay = flags.pay && (method.value === 'mock' || method.value === 'noChannel')
  return flags
})
const status = computed(() => {
  const current = method.value
  if (current && current !== 'mock' && current !== 'noChannel' && current !== 'finished') return current
  if (order.value) return state(order.value)
})
const editing = ref(false)
const reason = ref('')
const refunds = computed(() => pending.filter((item) => 'applyKey' in item.reference))
const waiting = computed(() => id.value && forRefund(id.value))

watch(order, (value) => {
  if (!value?.canApplyRefund) editing.value = false
})
onPullDownRefresh(async () => {
  try {
    await run(refresh)
  } finally {
    uni.stopPullDownRefresh()
  }
})

function confirm(action: 'receive' | 'cancel') {
  change(async () => {
    if (
      order.value &&
      (await confirmation.value!.ask(action === 'cancel' ? 'cancelConfirm' : 'receiveConfirm'))
    )
      await update(order.value, action)
  })
}

function editReason() {
  editing.value = true
  uni.pageScrollTo({ scrollTop: 0, duration: 180 })
}

function apply() {
  run(async () => {
    if (!order.value || !order.value.canApplyRefund) return
    if (!reason.value.trim()) {
      error.value = t('required')
      return
    }
    try {
      await submit(
        {
          applyKey: key(),
          orderId: order.value.id,
          version: order.value.version,
          reason: reason.value.trim(),
        },
        order.value.orderNo
      )
    } catch (failure) {
      if (refused(failure)) await refresh()
      throw failure
    }
    reason.value = ''
    editing.value = false
    await refresh()
  })
}

function refreshRejected(failure: unknown) {
  run(async () => {
    await refresh()
    throw failure
  })
}

function resolved() {
  reason.value = ''
  editing.value = false
  run(refresh)
}
</script>

<template>
  <view class="screen">
    <Heading title="order" />
    <ConfirmAction ref="confirmation" />
    <view v-if="error" class="notice between">
      {{ error }}
      <wd-button v-if="id && !order" type="text" @click="run(refresh)">{{ t('refresh') }}</wd-button>
    </view>
    <Pending v-if="!busy" :items="refunds" :order-id="id" @resolved="resolved" @rejected="refreshRejected" />
    <template v-if="order && allowed && status">
      <view class="section between status">
        <view class="row grow">
          <wd-icon
            :name="order.reviewRequired ? 'warning' : order.state === 'COMPLETED' ? 'check-circle' : 'file'"
            size="28px"
          />
          <view class="title">{{ t(status) }}</view>
        </view>
        <wd-button
          type="text"
          custom-style="color:var(--on)"
          icon="refresh"
          :disabled="busy"
          @click="run(refresh)"
        >
          {{ t('refresh') }}
        </wd-button>
      </view>
      <view v-if="editing && !waiting && allowed.refund" class="section stack">
        <view class="label">{{ t('reason') }}</view>
        <textarea v-model="reason" class="field" :maxlength="256" :placeholder="t('reasonHint')" />
        <view class="between">
          <wd-button type="info" :disabled="busy" @click="editing = false">{{ t('cancel') }}</wd-button>
          <wd-button :disabled="busy" @click="apply">{{ t('submitRefund') }}</wd-button>
        </view>
      </view>
      <view class="section"><OrderItem :item="order" /></view>
      <view v-if="order.receiver || order.deliveryTarget || order.deliveryNote" class="section stack">
        <template v-if="order.receiver">
          <view class="row label">
            <wd-icon name="location" size="18px" color="var(--accent)" />
            {{ order.receiver.name }} · {{ order.receiver.mobile }}
          </view>
          <view class="muted">{{ order.receiver.fullAddress }}</view>
          <view v-if="order.trackingNo" class="split">{{ order.carrier }} · {{ order.trackingNo }}</view>
        </template>
        <view v-if="order.deliveryTarget">{{ t('target') }} · {{ order.deliveryTarget }}</view>
        <view v-if="order.deliveryNote" class="muted">{{ order.deliveryNote }}</view>
      </view>
      <view class="section stack">
        <view class="between label">
          {{ t('total') }}
          <Price :fen="order.amountFen" />
        </view>
        <view class="label split">{{ t('info') }}</view>
        <view class="muted">
          {{ t('number') }} ·
          <text class="code">{{ order.orderNo }}</text>
        </view>
      </view>
      <History :order="order" />
      <wd-button type="text" block @click="tab('orders')">{{ t('orders') }}</wd-button>
      <view
        v-if="allowed.pay || allowed.cancel || allowed.receive || (allowed.refund && !waiting && !editing)"
        class="dock actions"
      >
        <wd-button v-if="allowed.cancel" type="info" plain :disabled="busy" @click="confirm('cancel')">
          {{ t('cancelOrder') }}
        </wd-button>
        <wd-button v-if="allowed.refund && !waiting && !editing" plain :disabled="busy" @click="editReason">
          {{ t(order.refundState === 'REJECTED' ? 'reapply' : 'refund') }}
        </wd-button>
        <wd-button v-if="allowed.pay" :disabled="busy" @click="open('cashier?id=' + order.id)">
          {{ t('pay') }}
        </wd-button>
        <wd-button v-if="allowed.receive" :disabled="busy" @click="confirm('receive')">
          {{ t('receive') }}
        </wd-button>
      </view>
    </template>
  </view>
</template>
<style scoped>
.status {
  background: var(--order-hero);
  color: var(--on);
  min-height: 84px;
}
.actions {
  justify-content: flex-end;
  --wot-button-medium-padding: 0 14px;
  --wot-button-medium-fs: 14px;
}
</style>
