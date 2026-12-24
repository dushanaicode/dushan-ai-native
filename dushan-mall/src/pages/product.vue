<script setup lang="ts">
import { onLoad } from '@dcloudio/uni-app'
import { computed, ref, watch } from 'vue'
import Heading from '../components/Heading.vue'
import Price from '../components/Price.vue'
import { session } from '../core/request'
import type { Detail, Sku } from '../core/types'
import { open, routeId, t, tab, useTask } from '../core/ui'
import { product, spec } from '../modules/product'

const sheet = ref(false)
const quantity = ref(1)
const { busy, error, run } = useTask()
const item = ref<Detail>()
const sku = ref<Sku>()
const current = ref(0)
watch(
  sku,
  () => {
    current.value = 0
  },
  { flush: 'sync' }
)
const photos = computed(() => {
  if (!sku.value || !item.value) return []
  const image = sku.value.imageUrl
  const gallery = item.value.imageUrls
  if (image !== null) return [image, ...gallery.filter((url) => url !== image)]
  return gallery.length ? gallery : [item.value.coverUrl]
})

onLoad((query) =>
  run(async () => {
    const data = await product(routeId(query?.id))
    item.value = data
    const available = data.skus.find((option) => option.inStock)
    sku.value = available === undefined ? data.skus[0] : available
  })
)

function buy() {
  if (!item.value || !sku.value || !sku.value.inStock) return
  if (!session.value) return open('login?next=product')
  sheet.value = false
  open(
    `checkout?id=${item.value.id}&sku=${sku.value.id}&version=${item.value.spuVersion}&price=${sku.value.priceFen}&quantity=${quantity.value}&fulfillmentType=${item.value.fulfillmentType}`
  )
}
</script>

<template>
  <view class="screen">
    <Heading title="detail" />
    <view v-if="error" class="notice">{{ error }}</view>
    <wd-skeleton v-if="busy" theme="image" animation="gradient" />
    <template v-if="item && sku">
      <view class="photos">
        <wd-swiper
          v-model:current="current"
          :list="photos"
          height="min(100vw, 560px)"
          :autoplay="false"
          :loop="photos.length > 1"
          image-mode="aspectFit"
          :indicator="{ type: 'fraction', minShowNum: 1 }"
          indicator-position="bottom-right"
        />
      </view>
      <view class="section stack intro">
        <view class="between">
          <view class="wrap range">
            <Price :fen="item.minPriceFen" />
            <template v-if="item.maxPriceFen !== item.minPriceFen">
              <text class="accent">–</text>
              <Price :fen="item.maxPriceFen" />
            </template>
          </view>
          <wd-tag type="primary">{{ t(sku.inStock ? 'stock' : 'sold') }}</wd-tag>
        </view>
        <view class="title">{{ item.name }}</view>
        <view class="muted">{{ item.categoryName }}</view>
      </view>
      <view class="card">
        <wd-cell :title="t('selected')" is-link center @click="sheet = true">
          {{ sku.specs.length ? spec(sku) : t('standard') }} × {{ quantity }}
        </wd-cell>
        <wd-cell :title="t('delivery')" :value="t(item.fulfillmentType)" border />
      </view>
      <view class="section stack description">
        <view class="heading center">{{ t('description') }}</view>
        <view v-if="item.description" class="copy">{{ item.description }}</view>
        <image
          v-for="photo in item.imageUrls"
          :key="photo"
          class="detail-image"
          :src="photo"
          mode="widthFix"
          lazy-load
        />
      </view>
      <view class="dock">
        <view class="center start" @click="tab('home')">
          <wd-icon name="home" size="21px" />
          <view>{{ t('home') }}</view>
        </view>
        <view class="grow">
          <wd-button block size="large" :disabled="!item.inStock" @click="sheet = true">
            {{ t(item.inStock ? 'buy' : 'sold') }}
          </wd-button>
        </view>
      </view>
      <wd-popup v-model="sheet" position="bottom" custom-class="sheet" closable safe-area-inset-bottom>
        <view class="options stack">
          <view class="row">
            <image
              class="thumb"
              :src="sku.imageUrl === null ? item.coverUrl : sku.imageUrl"
              mode="aspectFill"
            />
            <view class="grow">
              <Price :fen="sku.priceFen" />
              <view class="gap muted">{{ t(sku.inStock ? 'stock' : 'sold') }}</view>
              <view class="gap label">{{ sku.specs.length ? spec(sku) : t('standard') }}</view>
            </view>
          </view>
          <view class="label">{{ t('options') }}</view>
          <view class="wrap choices">
            <wd-button
              v-for="option in item.skus"
              :key="option.id"
              :type="option.id === sku.id ? 'primary' : 'info'"
              :plain="option.id === sku.id"
              :round="false"
              @click="sku = option"
            >
              {{ option.specs.length ? spec(option) : t('standard') }}
              <text v-if="!option.inStock">· {{ t('sold') }}</text>
            </wd-button>
          </view>
          <view class="between split">
            <text class="label">{{ t('quantity') }}</text>
            <wd-input-number
              v-if="item.fulfillmentType === 'EXPRESS'"
              v-model="quantity"
              :min="1"
              :max="99"
              disable-input
            />
            <text v-else>1</text>
          </view>
          <wd-button block size="large" :disabled="!sku.inStock" @click="buy">
            {{ t(sku.inStock ? 'buy' : 'sold') }}
          </wd-button>
        </view>
      </wd-popup>
    </template>
  </view>
</template>
<style scoped>
.photos {
  margin: 0 var(--bleed);
  /* #ifdef H5 */
  margin-top: calc(-1 * var(--gap));
  /* #endif */
  background: var(--paper);
}
.intro {
  margin: 0 var(--bleed) var(--gap);
  border-radius: 0 0 var(--radius) var(--radius);
  gap: 6px;
}
.range {
  --price-size: 28px;
  gap: 6px;
}
.description {
  margin-top: var(--gap);
}
.detail-image {
  width: 100%;
  border-radius: var(--small);
}
.copy {
  white-space: pre-line;
  line-height: 1.8;
}
.start {
  min-width: 56px;
  font-size: 12px;
}
.thumb {
  width: 94px;
  height: 94px;
  border-radius: var(--small);
}
.options {
  padding: 20px var(--pad) var(--pad);
  gap: 16px;
  --price-size: 26px;
  --wot-button-medium-radius: var(--small);
}
.options .row {
  padding-right: 32px;
}
.choices {
  max-height: 32vh;
  overflow: auto;
}
</style>
