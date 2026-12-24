<script setup lang="ts">
import { onHide, onLoad, onShow, onUnload } from '@dcloudio/uni-app'
import { computed, ref, watch } from 'vue'
import AddressRow from '../components/AddressRow.vue'
import Heading from '../components/Heading.vue'
import Pending from '../components/Pending.vue'
import Price from '../components/Price.vue'
import { ApiError, epoch } from '../core/request'
import type { Address, Detail, Sku } from '../core/types'
import { open, orderPlaced, requireMember, routeId, t, useTask } from '../core/ui'
import { addresses, fullAddress, selected } from '../modules/member'
import { product, spec } from '../modules/product'
import { key, money } from '../modules/trade'
import { forSku, submit } from '../modules/trade/pending'

const { busy, error, run } = useTask()
const item = ref<Detail>()
const sku = ref<Sku>()
const address = ref<Address>()
const quantity = ref(1)
const account = ref('')
const changed = ref(false)
const reselect = ref<string>()
const amount = computed(() => sku.value && quantity.value * sku.value.priceFen)
const waiting = computed(() => (sku.value ? forSku(sku.value.id) : []))

// 原号在其他标签核对完成后，撤下本页上次查单失败的提示。
watch(
  () => waiting.value.length,
  (count) => {
    if (!count && !busy.value) error.value = ''
  }
)

function deliveryChanged(id: string) {
  sku.value = undefined
  reselect.value = id
  error.value = t('deliveryChanged')
}

function reviewProduct() {
  uni.redirectTo({ url: '/pages/product?id=' + reselect.value })
}

async function loadAddress() {
  address.value = undefined
  const rows = await addresses()
  address.value = rows.find((row) =>
    selected.value === null ? row.defaultStatus : row.id === selected.value
  )
}

onLoad((query) =>
  run(async () => {
    if (!requireMember()) return
    const count = query?.quantity
    if (typeof count !== 'string' || !/^[1-9]\d?$/.test(count)) throw new ApiError(-2)
    const delivery = query?.fulfillmentType
    if (delivery !== 'EXPRESS' && delivery !== 'MANUAL') throw new ApiError(-2)
    selected.value = null
    const data = await product(routeId(query?.id))
    if (data.fulfillmentType !== delivery) return deliveryChanged(data.id)
    if (delivery === 'MANUAL' && count !== '1') {
      error.value = t('manualQuantity')
      return
    }
    const skuId = routeId(query?.sku)
    const option = data.skus.find((value) => value.id === skuId)
    if (!option) throw new ApiError(1008002001)
    changed.value = String(data.spuVersion) !== query?.version || String(option.priceFen) !== query?.price
    quantity.value = Number(count)
    item.value = data
    sku.value = option
    if (data.fulfillmentType === 'EXPRESS') await loadAddress()
  })
)
let visible = false
function hide() {
  visible = false
}
onHide(hide)
onUnload(hide)
onShow(() => {
  visible = true
  if (sku.value && item.value?.fulfillmentType === 'EXPRESS') run(loadAddress)
})

function cashier(id: string) {
  orderPlaced(id, visible)
}

function pickAddress() {
  if (!busy.value) open('addresses?pick=1')
}

async function refreshProduct(failure: unknown) {
  if (!(failure instanceof ApiError) || failure.code !== 1008002001) throw failure
  const data = item.value
  const option = sku.value
  if (!data || !option) throw failure
  changed.value = true
  sku.value = undefined
  const fresh = await product(data.id)
  if (fresh.fulfillmentType !== data.fulfillmentType) return deliveryChanged(fresh.id)
  item.value = fresh
  sku.value = fresh.skus.find((value) => value.id === option.id)
}

function retryRejected(failure: unknown) {
  run(() => refreshProduct(failure))
}

function place() {
  run(async () => {
    const data = item.value
    const option = sku.value
    if (!data || !option || !option.inStock) throw new ApiError(1008002001)
    if (quantity.value * option.priceFen > 9999999999) {
      error.value = t('amountLimit')
      return
    }
    const owner = epoch.value
    const addressId = selected.value
    const receiver = address.value
    const express = data.fulfillmentType === 'EXPRESS'
    if (express && !receiver) return open('addresses?pick=1')
    if (!express && !account.value.trim()) {
      error.value = t('required')
      return
    }
    try {
      const id = await submit(
        {
          requestKey: key(),
          spuId: data.id,
          skuId: option.id,
          spuVersion: data.spuVersion,
          quantity: quantity.value,
          expectedUnitPriceFen: option.priceFen,
          fulfillmentType: data.fulfillmentType,
          receiver: receiver
            ? { name: receiver.name, mobile: receiver.mobile, fullAddress: fullAddress(receiver) }
            : null,
          deliveryTarget: express ? null : account.value.trim(),
        },
        data.name + ' · ' + (option.specs.length ? spec(option) : t('standard'))
      )
      cashier(id)
    } catch (reason) {
      if (
        reason instanceof ApiError &&
        (reason.code === 1008001003 || (reason.code === 1008001002 && waiting.value.length))
      )
        return
      await refreshProduct(reason)
    } finally {
      if (
        owner === epoch.value &&
        express &&
        addressId !== selected.value &&
        item.value?.fulfillmentType === 'EXPRESS'
      )
        await loadAddress()
    }
  })
}
</script>

<template>
  <view class="screen">
    <Heading title="checkout" />
    <view v-if="error" class="notice">{{ error }}</view>
    <wd-button v-if="reselect" block @click="reviewProduct">{{ t('reviewProduct') }}</wd-button>
    <Pending v-if="!busy" :items="waiting" checkout @resolved="cashier" @rejected="retryRejected" />
    <view v-if="changed && !error" class="notice">{{ t('changed') }}</view>
    <template v-if="item && sku && (!waiting.length || busy)">
      <view v-if="item.fulfillmentType === 'EXPRESS'" class="section row destination" @click="pickAddress">
        <wd-icon name="location" size="23px" color="var(--accent)" />
        <AddressRow v-if="address" class="grow" :address="address" />
        <text v-else class="grow heading">{{ t('choose') }}</text>
        <wd-icon name="arrow-right" color="var(--muted)" />
      </view>
      <view v-else class="section stack">
        <text class="label">{{ t('target') }}</text>
        <input v-model="account" :disabled="busy" class="field" :maxlength="128" :placeholder="t('target')" />
      </view>
      <view class="section stack">
        <view class="row">
          <image
            class="thumb"
            :src="sku.imageUrl === null ? item.coverUrl : sku.imageUrl"
            mode="aspectFill"
          />
          <view class="grow">
            <view class="label">{{ item.name }}</view>
            <view class="gap muted">{{ sku.specs.length ? spec(sku) : t('standard') }}</view>
            <view class="gap"><Price :fen="sku.priceFen" /></view>
          </view>
        </view>
        <view class="between split">
          {{ t('quantity') }}
          <wd-input-number
            v-if="item.fulfillmentType === 'EXPRESS'"
            v-model="quantity"
            :min="1"
            :max="99"
            disable-input
            :disabled="busy"
          />
          <text v-else>1</text>
        </view>
        <view class="between">
          {{ t('delivery') }}
          <text class="muted">{{ t(item.fulfillmentType) }}</text>
        </view>
      </view>
      <view v-if="amount" class="section stack">
        <view class="between">
          {{ t('subtotal') }}
          <text>{{ money(sku.priceFen) }} × {{ quantity }}</text>
        </view>
        <view class="between split label">
          {{ t('due') }}
          <Price :fen="amount" />
        </view>
      </view>
      <view v-if="amount" class="dock">
        <view class="grow wrap">
          <text>{{ t('total') }}</text>
          <Price :fen="amount" />
        </view>
        <wd-button size="large" :disabled="!sku.inStock || busy" @click="place">
          {{ t(sku.inStock ? 'place' : 'sold') }}
        </wd-button>
      </view>
    </template>
  </view>
</template>

<style scoped>
.destination {
  position: relative;
  min-height: 88px;
  padding-bottom: 18px;
}
.destination::after {
  content: '';
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  height: 3px;
  background: repeating-linear-gradient(
    -52deg,
    var(--brand) 0 11px,
    transparent 11px 16px,
    #76a5ec 16px 27px,
    transparent 27px 32px
  );
}
.thumb {
  width: 94px;
  height: 94px;
  border-radius: var(--small);
}
</style>
