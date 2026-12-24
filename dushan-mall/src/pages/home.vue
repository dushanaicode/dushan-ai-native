<script setup lang="ts">
import { onLoad, onPullDownRefresh } from '@dcloudio/uni-app'
import { ref } from 'vue'
import ProductList from '../components/ProductList.vue'
import Tabs from '../components/Tabs.vue'
import { useCatalog } from '../core/catalog'
import type { Category } from '../core/types'
import { open, t, tab, useTask } from '../core/ui'
import { categories } from '../modules/product'

const { items, busy, error, more, reset, load } = useCatalog()
const { run, error: categoryError } = useTask()
const roots = ref<Category[]>([])
const banners = [
  // #ifdef H5
  '/static/h5/market.svg',
  '/static/h5/boxes.svg',
  // #endif
  // #ifdef MP-WEIXIN
  '/static/mp-weixin/market.png',
  '/static/mp-weixin/boxes.png',
  // #endif
]

function refresh() {
  return Promise.all([
    reset({}),
    run(async () => {
      roots.value = await categories()
    }),
  ])
}
function tabCategory(id: string) {
  uni.reLaunch({ url: '/pages/category?id=' + id })
}
function visit(index: number) {
  if (index === 0) uni.pageScrollTo({ selector: '#products', duration: 220 })
  else tab('category')
}
onLoad(() => {
  uni.setNavigationBarTitle({ title: t('brand') })
  return refresh()
})
onPullDownRefresh(async () => {
  try {
    await refresh()
  } finally {
    uni.stopPullDownRefresh()
  }
})
</script>

<template>
  <view class="screen home">
    <view class="mast row">
      <view class="brand row">
        <wd-icon name="shop" size="24px" />
        {{ t('brand') }}
      </view>
      <view class="grow">
        <wd-search
          disabled
          placeholder-left
          custom-class="search entry"
          :placeholder="t('placeholder')"
          @click="open('search')"
        >
          <template #suffix>
            <wd-button size="small" @click="open('search')">{{ t('search') }}</wd-button>
          </template>
        </wd-search>
      </view>
    </view>
    <view class="card showcase">
      <wd-swiper :list="banners" height="128px" :interval="6500" :indicator="{ type: 'dots-bar' }">
        <template #default="{ index }">
          <view class="banner" :class="{ mint: index === 1 }" @click="visit(index)">
            <image class="art" :src="banners[index]" mode="aspectFit" />
            <view class="slogan">{{ t(index === 0 ? 'featured' : 'chooseCat') }}</view>
            <view class="go">
              {{ t(index === 0 ? 'seeMore' : 'collections') }}
              <wd-icon name="arrow-right" size="12px" />
            </view>
          </view>
        </template>
      </wd-swiper>
    </view>
    <view v-if="categoryError" class="notice between">
      {{ categoryError }}
      <wd-button type="text" @click="refresh">{{ t('refresh') }}</wd-button>
    </view>
    <scroll-view v-if="roots.length" scroll-x :show-scrollbar="false" class="card shortcuts">
      <view class="icons">
        <view v-for="cat in roots" :key="cat.id" class="shortcut" @click="tabCategory(cat.id)">
          <image v-if="cat.imageUrl !== null" class="symbol" :src="cat.imageUrl" mode="aspectFill" />
          <view v-else class="symbol initial">{{ Array.from(cat.name)[0] }}</view>
          <view class="caption">{{ cat.name }}</view>
        </view>
      </view>
    </scroll-view>
    <view id="products" class="between heading shelf">
      <view class="row">
        <view class="stripe" />
        {{ t('browseAll') }}
      </view>
      <view class="muted" @click="tab('category')">
        {{ t('collections') }}
        <wd-icon name="arrow-right" size="12px" />
      </view>
    </view>
    <ProductList :items="items" :busy="busy" :more="more" :error="error" @retry="load" />
    <Tabs active="home" />
  </view>
</template>

<style scoped>
.home {
  background: linear-gradient(180deg, var(--tint), var(--wash) 260px);
}
.mast {
  padding: calc(12px + env(safe-area-inset-top)) 0 var(--edge);
}
.brand {
  gap: 4px;
  font-size: 17px;
  font-weight: 750;
  color: var(--accent);
}
.showcase {
  --wot-swiper-nav-dot-color: rgba(46, 34, 20, 0.18);
  --wot-swiper-nav-dot-active-color: rgba(46, 34, 20, 0.58);
  --wot-swiper-nav-dot-size: 5px;
}
.banner {
  width: 100%;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  justify-content: center;
  position: relative;
  padding: 0 0 7px 6%;
  background: linear-gradient(110deg, #fff2da, #ffd4af 58%, #ff9b69);
  color: #742710;
}
.mint {
  background: linear-gradient(110deg, #e0fbf6, #bbe6ea 58%, #86c0d2);
  color: #144756;
}
.art {
  position: absolute;
  right: 0;
  top: 0;
  width: 58%;
  height: 100%;
}
.slogan {
  position: relative;
  font-size: 26px;
  letter-spacing: 1px;
  font-weight: 800;
}
.go {
  position: relative;
  margin-top: 9px;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  background: var(--action);
  color: var(--on);
  border-radius: 16px;
  padding: 5px 12px;
}
.mint .go {
  background: #146371;
}
.shortcuts {
  margin-top: var(--gap);
}
.icons {
  display: flex;
  padding: 12px 0 10px;
}
.shortcut {
  text-align: center;
  flex: 1 0 20%;
  min-width: 0;
  font-size: 13px;
}
.symbol {
  width: 46px;
  height: 46px;
  border-radius: 16px;
  margin: 0 auto 5px;
}
.initial {
  color: var(--accent);
  background: var(--tint);
  font-size: 21px;
  font-weight: 650;
  line-height: 46px;
}
.caption {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  padding: 0 3px;
}
.shelf {
  margin: 15px 2px 10px;
  font-size: 18px;
}
.shelf .row {
  gap: 7px;
}
.shelf .muted {
  font-weight: 400;
}
.stripe {
  width: 5px;
  height: 17px;
  border-radius: 4px;
  background: var(--brand);
}
</style>
