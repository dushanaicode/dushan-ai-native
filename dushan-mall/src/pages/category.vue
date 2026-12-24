<script setup lang="ts">
import { onLoad } from '@dcloudio/uni-app'
import { ref } from 'vue'
import ProductList from '../components/ProductList.vue'
import Tabs from '../components/Tabs.vue'
import { useCatalog } from '../core/catalog'
import { ApiError } from '../core/request'
import type { Category } from '../core/types'
import { open, routeId, t, useTask } from '../core/ui'
import { categories } from '../modules/product'

const roots = ref<Category[]>([])
const current = ref<Category>()
const selected = ref('')
const { run, busy: loading, error: categoryError } = useTask()
const { items, busy, more, error, reset, load } = useCatalog()
function filter(id: string) {
  selected.value = id
  uni.pageScrollTo({ scrollTop: 0, duration: 0 })
  return reset({ categoryId: id })
}
function choose(id: string) {
  current.value = roots.value.find((cat) => cat.id === id)
  if (!current.value) throw new ApiError(400)
  return filter(id)
}
function init(id: unknown) {
  return run(async () => {
    roots.value = await categories()
    if (!roots.value.length) return
    const target = id === undefined ? roots.value[0].id : routeId(id)
    await choose(target)
  })
}

onLoad((query) => {
  uni.setNavigationBarTitle({ title: t('category') })
  return init(query?.id)
})
</script>

<template>
  <view class="screen category">
    <view class="top-search">
      <wd-search
        custom-class="search entry"
        disabled
        hide-cancel
        placeholder-left
        :placeholder="t('placeholder')"
        @click="open('search')"
      />
    </view>
    <view v-if="categoryError" class="notice between">
      {{ categoryError }}
      <wd-button type="text" @click="init(undefined)">{{ t('refresh') }}</wd-button>
    </view>
    <view v-else-if="current" class="columns">
      <view class="sidebar">
        <wd-sidebar :model-value="current.id" @change="choose($event.value)">
          <wd-sidebar-item v-for="cat in roots" :key="cat.id" :value="cat.id" :label="cat.name" />
        </wd-sidebar>
      </view>
      <view class="grow goods">
        <view class="heading">{{ current.name }}</view>
        <view v-if="current.children.length" class="wrap subcategories">
          <wd-button
            v-for="sub in [current, ...current.children]"
            :key="sub.id"
            size="small"
            :type="selected === sub.id ? 'primary' : 'info'"
            @click="filter(sub.id)"
          >
            {{ sub.id === current.id ? t('all') : sub.name }}
          </wd-button>
        </view>
        <ProductList :items="items" :busy="busy" :more="more" :error="error" compact @retry="load" />
      </view>
    </view>
    <wd-skeleton v-else-if="loading" theme="paragraph" />
    <wd-status-tip v-else :tip="t('empty')">
      <template #image><wd-icon name="view-module" size="48px" /></template>
    </wd-status-tip>
    <Tabs active="category" />
  </view>
</template>

<style scoped>
.category {
  padding: 0 0 calc(54px + env(safe-area-inset-bottom));
  background: var(--paper);
  --bar: calc(62px + env(safe-area-inset-top));
}
.top-search {
  background: var(--paper);
  position: sticky;
  top: 0;
  z-index: 3;
  padding: calc(10px + env(safe-area-inset-top)) var(--edge) 0;
  height: var(--bar);
  border-bottom: 1px solid var(--line);
}
.columns {
  display: flex;
  position: relative;
}
.sidebar {
  position: sticky;
  top: var(--bar);
  height: calc(100vh - var(--bar) - 54px - env(safe-area-inset-bottom));
  width: var(--wot-sidebar-width);
}
.goods {
  padding: var(--pad) var(--edge) 0;
}
.subcategories {
  margin: var(--gap) 0 4px;
}
</style>
