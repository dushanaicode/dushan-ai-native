import { ref } from 'vue'
import { ApiError, session } from './request'
import { en, zh } from './words'

export type Word = keyof typeof zh
export const locale = ref<'zh' | 'en'>('zh')

export function language() {
  const saved = uni.getStorageSync('mall.language')
  if (saved === 'zh' || saved === 'en') {
    locale.value = saved
    return
  }
  locale.value = uni.getLocale().toLowerCase().startsWith('zh') ? 'zh' : 'en'
}

export function t(word: Word) {
  return (locale.value === 'zh' ? zh : en)[word]
}

export function validMobile(mobile: string) {
  return /^1[3-9][0-9]{9}$/.test(mobile)
}

export function message(error: unknown): string {
  if (!(error instanceof ApiError)) throw error
  switch (error.code) {
    case -1:
      return t('offline')
    case 401:
      return t('expired')
    case 400:
    case 422:
      return t('required')
    case 429:
    case 1008021:
    case 1002014004:
    case 1002014005:
      return t('wait')
    case 1003003000:
    case 1003003002:
    case 1002014000:
    case 1002014001:
    case 1002014002:
    case 1002014003:
      return t('badLogin')
    case 1006001002:
    case 1008001002:
    case 1008001001:
    case 1008002000:
    case 1008002003:
    case 1008003001:
      return t('conflict')
    case 1006005003:
    case 1008004000:
    case 1008004001:
      return t('fundsReview')
    case 1008003000:
      return t('refundClosed')
    case 1004005:
    case 1006006000:
      return t('memberUnavailable')
    case 1008001003:
      return t('unknown')
    case 1006002000:
    case 1006002001:
      return t('noChannel')
    case 1007001000:
      return t('gone')
    case 1008002001:
      return t('changed')
    default:
      return t('unavailable')
  }
}

export function useTask() {
  const busy = ref(false)
  const error = ref('')
  async function run(task: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      await task()
    } catch (reason) {
      error.value = message(reason)
    } finally {
      busy.value = false
    }
  }
  return { busy, error, run }
}

export function open(page: string) {
  uni.navigateTo({ url: '/pages/' + page })
}

export function tab(name: 'home' | 'category' | 'orders' | 'me') {
  if (name === 'orders' && !session.value) return open('login?next=orders')
  uni.reLaunch({ url: '/pages/' + name })
}

export function orderPlaced(id: string, visible: boolean) {
  if (visible) uni.redirectTo({ url: '/pages/cashier?id=' + id })
  else uni.showToast({ title: t('placed'), icon: 'none', duration: 3000 })
}

export function back() {
  if (getCurrentPages().length > 1) uni.navigateBack()
  else tab('home')
}

export function requireMember() {
  if (session.value) return true
  uni.reLaunch({ url: '/pages/login' })
  return false
}

export function routeId(value: unknown) {
  if (typeof value !== 'string' || !/^[1-9]\d{0,18}$/.test(value)) throw new ApiError(-2)
  return value
}
