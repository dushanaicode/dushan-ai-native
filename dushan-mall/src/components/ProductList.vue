<script setup lang="ts">
import type { Product } from '../core/types'
import { open, t } from '../core/ui'
import Price from './Price.vue'

defineProps<{
  items: Product[]
  busy: boolean
  error: string
  more: boolean
  compact?: boolean
  search?: boolean
}>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <view class="products" :class="{ compact, results: search }">
    <view v-for="item in items" :key="item.id" class="card product" @click="open('product?id=' + item.id)">
      <view class="cover">
        <image :src="item.coverUrl" mode="aspectFill" lazy-load />
        <view v-if="!item.inStock" class="sold">{{ t('sold') }}</view>
      </view>
      <view class="info grow">
        <view class="name">{{ item.name }}</view>
        <view class="chip">
          <wd-tag type="primary">{{ item.categoryName }}</wd-tag>
        </view>
        <view class="cost" :class="{ long: item.minPriceFen >= 1000000 }">
          <Price :fen="item.minPriceFen" />
          <text v-if="item.maxPriceFen !== item.minPriceFen" class="muted">{{ t('from') }}</text>
        </view>
      </view>
    </view>
    <template v-if="busy && !items.length">
      <view v-for="n in 4" :key="n" class="card product">
        <wd-skeleton theme="image" animation="gradient" />
        <view class="info"><wd-skeleton theme="paragraph" animation="gradient" /></view>
      </view>
    </template>
  </view>
  <view v-if="error" class="notice between">
    {{ error }}
    <wd-button type="text" @click="$emit('retry')">{{ t('refresh') }}</wd-button>
  </view>
  <wd-status-tip v-else-if="!busy && !items.length" :tip="t(search ? 'noResult' : 'empty')">
    <template #image><wd-icon :name="search ? 'search' : 'bags'" size="50px" /></template>
  </wd-status-tip>
  <view v-else-if="items.length && (busy || !more)" class="hint">{{ t(busy ? 'loading' : 'end') }}</view>
</template>

<style scoped>
.products {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--gap);
}
.cover {
  position: relative;
  aspect-ratio: 1;
  width: 100%;
  background: var(--line);
}
.cover image {
  width: 100%;
  height: 100%;
}
.sold {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(20, 20, 24, 0.5);
  color: var(--on);
}
.info {
  padding: 9px 8px 11px;
}
.name {
  font-size: 14px;
  font-weight: 550;
  line-height: 1.4;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.chip {
  margin: 4px 0 7px;
}
.compact .name {
  font-size: 13px;
}
.cost {
  display: flex;
  align-items: baseline;
  gap: 4px;
  flex-wrap: wrap;
}
.long {
  --price-size: 16px;
}
.results {
  grid-template-columns: minmax(0, 1fr);
}
.results .product {
  display: flex;
  align-items: center;
  padding: var(--gap);
}
.results .cover {
  width: 34%;
  max-width: 138px;
  border-radius: var(--small);
  overflow: hidden;
}
.results .info {
  padding: 0 0 0 var(--edge);
}
.results .name {
  font-size: 15px;
}
.compact {
  grid-template-columns: minmax(0, 1fr);
  gap: 0;
}
.compact .product {
  display: flex;
  align-items: center;
  padding: var(--edge) 0;
  border-radius: 0;
  border-bottom: 1px solid var(--line);
}
.compact .cover {
  width: 36%;
  max-width: 112px;
  border-radius: var(--small);
  overflow: hidden;
}
.compact .info {
  padding: 0 0 0 var(--gap);
}
.compact .chip {
  margin: 4px 0;
}
</style>
