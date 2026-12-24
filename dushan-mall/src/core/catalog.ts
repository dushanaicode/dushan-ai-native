import { onReachBottom } from '@dcloudio/uni-app'
import { ref } from 'vue'
import { products } from '../modules/product'
import type { Product } from './types'
import { message } from './ui'

export function useCatalog() {
  const items = ref<Product[]>([])
  const busy = ref(false)
  const error = ref('')
  const more = ref(false)
  let filter: Parameters<typeof products>[1]
  let page = 0
  let generation = 0

  // 切分类、连续搜索后，前一次请求不再更新当前列表。
  async function load() {
    if (busy.value) return
    const current = generation
    busy.value = true
    error.value = ''
    try {
      const result = await products(page + 1, filter)
      if (current !== generation) return
      items.value.push(...result.items)
      page++
      more.value = items.value.length < result.total
    } catch (reason) {
      if (current === generation) error.value = message(reason)
    } finally {
      if (current === generation) busy.value = false
    }
  }

  function clear() {
    generation++
    page = 0
    busy.value = false
    error.value = ''
    items.value = []
    more.value = false
  }

  function reset(query: Parameters<typeof products>[1]) {
    clear()
    filter = query
    return load()
  }

  onReachBottom(() => {
    if (more.value && !error.value) load()
  })
  return { items, busy, error, more, load, reset, clear }
}
