<script setup lang="ts">
import { onShow, onUnload } from '@dcloudio/uni-app'
import { computed, ref, watch } from 'vue'
import { useToast } from 'wot-design-uni/components/wd-toast'
import Heading from '../components/Heading.vue'
import ProductList from '../components/ProductList.vue'
import { useCatalog } from '../core/catalog'
import { session } from '../core/request'
import { t, tab } from '../core/ui'

const key = computed(() =>
  session.value === null ? 'mall.search.guest' : 'mall.search.member.' + session.value.userId
)
const recent = ref<string[]>([])
const historyError = ref('')
const input = ref('')
const term = ref('')
const { items, busy, more, error, reset, load, clear } = useCatalog()
const toast = useToast()

function hasHistory() {
  // H5 的 getStorageInfoSync 会逐项读取全部值。只检查当前键。
  // #ifdef H5
  return localStorage.getItem(key.value) !== null
  // #endif
  // #ifdef MP-WEIXIN
  return uni.getStorageInfoSync().keys.includes(key.value)
  // #endif
}

function readHistory() {
  recent.value = []
  historyError.value = ''
  let saved: unknown
  try {
    saved = uni.getStorageSync(key.value)
    // uni 对不存在的键也返回空字符串，只有键不存在才是首次使用。
    if (saved === '' && !hasHistory()) return
  } catch {
    historyError.value = t('historyRead')
    return
  }
  if (
    !Array.isArray(saved) ||
    saved.length > 10 ||
    new Set(saved).size !== saved.length ||
    !saved.every(
      (word) => typeof word === 'string' && word.length > 0 && word.length <= 128 && word === word.trim()
    )
  ) {
    historyError.value = t('historyDamaged')
    return
  }
  recent.value = saved
}

function updateHistory(word: string | null) {
  const owner = key.value
  function update() {
    if (owner !== key.value) return
    if (word === null) {
      try {
        uni.removeStorageSync(owner)
      } catch {
        historyError.value = t('historyErase')
        return
      }
      recent.value = []
      historyError.value = ''
      toast.show(t('erased'))
      return
    }
    readHistory()
    if (historyError.value) return
    const next = [word, ...recent.value.filter((v) => v !== word)].slice(0, 10)
    try {
      uni.setStorageSync(owner, next)
    } catch {
      historyError.value = t('historySave')
      return
    }
    recent.value = next
  }
  // #ifdef H5
  // 同一身份的清空和读改写共用浏览器跨标签锁，商品查询不等待锁。
  if (!navigator.locks) {
    historyError.value = t('historyUnavailable')
    return
  }
  return navigator.locks.request(owner, update).catch((reason: unknown) => {
    if (!(reason instanceof DOMException)) throw reason
    if (owner === key.value) historyError.value = t('historyUnavailable')
  })
  // #endif
  // #ifdef MP-WEIXIN
  update()
  // #endif
}

function search(text: string) {
  const keyword = text.trim()
  if (!keyword) return
  input.value = term.value = keyword
  const query = reset({ keyword })
  return Promise.all([query, updateHistory(keyword)])
}
function erase() {
  return updateHistory(null)
}

watch(
  input,
  (value) => {
    if (!value.trim()) {
      term.value = ''
      clear()
    }
  },
  { flush: 'sync' }
)
watch(
  session,
  (next, previous) => {
    if (next?.userId !== previous?.userId) input.value = ''
    readHistory()
  },
  { flush: 'sync' }
)

// #ifdef H5
function syncHistory(event: StorageEvent) {
  if (event.key === null || event.key === key.value) readHistory()
}
onUnload(() => window.removeEventListener('storage', syncHistory))
// #endif
onShow(() => {
  readHistory()
  // #ifdef H5
  window.addEventListener('storage', syncHistory)
  // #endif
})
</script>

<template>
  <view class="screen">
    <Heading title="search" />
    <wd-search
      v-model="input"
      custom-class="search"
      placeholder-left
      :maxlength="128"
      focus
      :placeholder="t('placeholder')"
      @search="search($event.value)"
    >
      <template #suffix>
        <wd-button size="small" @click="search(input)">{{ t('search') }}</wd-button>
      </template>
    </wd-search>
    <view v-if="historyError" class="notice between">
      <text class="grow">{{ historyError }}</text>
      <wd-button type="text" @click="erase">{{ t('erase') }}</wd-button>
    </view>
    <template v-if="term">
      <view class="heading topic">{{ t('results') }} · {{ term }}</view>
      <ProductList :items="items" :busy="busy" :more="more" :error="error" search @retry="load" />
      <view v-if="!busy && !items.length && !error" class="center">
        <wd-button plain @click="tab('category')">{{ t('collections') }}</wd-button>
      </view>
    </template>
    <view v-else class="section top stack">
      <view v-if="recent.length && !historyError" class="between heading">
        {{ t('recent') }}
        <wd-button type="text" icon="delete" @click="erase">{{ t('erase') }}</wd-button>
      </view>
      <view v-if="recent.length" class="wrap">
        <wd-button v-for="item in recent" :key="item" size="small" type="info" @click="search(item)">
          {{ item }}
        </wd-button>
      </view>
      <wd-cell icon="view-module" :title="t('collections')" is-link @click="tab('category')" />
      <wd-cell icon="bags" :title="t('browseAll')" is-link @click="tab('home')" />
    </view>
    <wd-toast />
  </view>
</template>

<style scoped>
.topic {
  margin: 16px 0 var(--gap);
}
.stack {
  --wot-cell-padding: 0px;
}
</style>
