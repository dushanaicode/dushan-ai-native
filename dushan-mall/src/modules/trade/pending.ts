import { shallowReactive, watch } from 'vue'
import { ApiError, epoch, memberFor, request } from '../../core/request'
import type { Apply, Create, Created, Order, Page } from '../../core/types'
import { detail } from './index'

type Intent = Create | Apply
type Reference = { userId: string } & (Pick<Create, 'requestKey'> | Pick<Apply, 'orderId' | 'applyKey'>)

export interface PendingItem {
  reference: Reference
  input: Intent | null
  label: string | null
  phase: 'sending' | 'checking' | 'unknown' | 'empty'
  priceChange?: ApiError
}

export const pendingPrefix = 'mall.pending.'
export const pending = shallowReactive<PendingItem[]>([])
watch(
  epoch,
  () => {
    pending.length = 0
  },
  { flush: 'sync' }
)

export function forSku(skuId: string) {
  // 重开后没有商品字段，须先核实或清除本人的旧单号。
  return pending.filter(
    ({ reference, input }) =>
      'requestKey' in reference && (input === null || ('skuId' in input && input.skuId === skuId))
  )
}

export function forRefund(orderId: string) {
  return pending.some(({ reference }) => 'orderId' in reference && reference.orderId === orderId)
}

export function storageKey(ref: Reference) {
  const key = 'requestKey' in ref ? 'order.' + ref.requestKey : 'refund.' + ref.applyKey
  return pendingPrefix + ref.userId + '.' + key
}

function remove(item: PendingItem) {
  const index = pending.indexOf(item)
  if (index < 0) return // 另一标签已核对并移除。
  uni.removeStorageSync(storageKey(item.reference))
  pending.splice(index, 1)
}

export function dismiss(item: PendingItem) {
  if (item.phase !== 'empty') throw new ApiError(1008001002)
  remove(item)
}

async function lookup(input: Reference) {
  if ('requestKey' in input) {
    const result = await request<Page<Order>>('/trade/order/page', 'GET', {
      orderNo: input.requestKey,
      page: 1,
      pageSize: 1,
    })
    if (result.total === 0 && result.items.length === 0) return null
    if (
      result.total !== 1 ||
      result.items.length !== 1 ||
      result.items[0].orderNo !== input.requestKey ||
      typeof result.items[0].id !== 'string'
    )
      throw new ApiError(-2)
    return result.items[0].id
  }
  const order = await detail(input.orderId)
  return order.refunds.some((item) => item.bizRefundNo === input.applyKey) ? order.id : null
}

// 只列入口拒绝及写事务明确拒绝的业务码。未知提交、传输和未识别的错误仍按原号核对。
const rejected = [
  400, 403, 413, 422, 429, 502, 1004005, 1004007, 1004008, 1008021, 1006001000, 1006001002, 1006002000,
  1006002001, 1006005003, 1006006000, 1008001000, 1008001001, 1008001002, 1008002000, 1008002001, 1008002003,
  1008003000, 1008003001, 1008004000, 1008004001,
]

export function refused(error: unknown) {
  return error instanceof ApiError && rejected.includes(error.code)
}

// 持久化只写编号。恢复的记录永远没有原始请求，不能用于重发。
export function restorePending(userId: string) {
  const prefix = pendingPrefix + userId + '.'
  const keys = new Set(uni.getStorageInfoSync().keys.filter((name) => name.startsWith(prefix)))
  // 按当前存储合并，忽略事件先后。已有条目保留原始内容和核对进度。
  for (let i = pending.length - 1; i >= 0; i--) {
    if (!keys.delete(storageKey(pending[i].reference))) pending.splice(i, 1)
  }
  for (const name of keys) {
    const ref: Reference | '' = uni.getStorageSync(name)
    if (ref === '') continue // 枚举后已被另一标签删除。
    if (!ref || ref.userId !== userId || storageKey(ref) !== name) throw new ApiError(-2)
    pending.push(shallowReactive({ reference: ref, input: null, label: null, phase: 'unknown' }))
  }
}

async function read(item: PendingItem, missing: 'unknown' | 'empty') {
  item.phase = 'checking'
  try {
    const id = await lookup(item.reference)
    if (id !== null) remove(item)
    else item.phase = missing
    return id
  } finally {
    if (item.phase === 'checking') item.phase = 'unknown'
  }
}

export function check(item: PendingItem) {
  if (!pending.includes(item) || item.phase === 'sending' || item.phase === 'checking')
    throw new ApiError(1008001002)
  return read(item, 'empty')
}

async function post(input: Intent) {
  if ('requestKey' in input) {
    const order = await request<Created>('/trade/order/create', 'POST', input)
    if (
      order.orderNo !== input.requestKey ||
      typeof order.id !== 'string' ||
      !/^[1-9]\d{0,18}$/.test(order.id)
    )
      throw new ApiError(-2)
    return order.id
  }
  const result = await request<{ id: string }>('/trade/refund/apply', 'POST', input)
  if (typeof result.id !== 'string' || !/^[1-9]\d{0,18}$/.test(result.id)) throw new ApiError(-2)
  return input.orderId
}

async function write(item: PendingItem, input: Intent, retry: boolean) {
  item.phase = 'sending'
  let id: string
  try {
    id = await post(input)
  } catch (error) {
    if (!pending.includes(item)) throw error
    if (!retry && refused(error)) {
      remove(item)
      throw error
    }
    // 重发被拒仅说明本次未写入，首次请求可能仍在途。
    if (error instanceof ApiError && error.code === 1008002001) item.priceChange = error
    const found = await read(item, item.priceChange ? 'empty' : 'unknown')
    if (found !== null) return found
    if (refused(error)) throw error
    throw new ApiError(1008001003)
  }
  remove(item)
  return id
}

export async function submit(input: Intent, label: string) {
  const { userId } = memberFor(epoch.value)
  restorePending(userId)
  if ('skuId' in input ? forSku(input.skuId).length > 0 : forRefund(input.orderId))
    throw new ApiError(1008001002)
  const reference =
    'requestKey' in input
      ? { userId, requestKey: input.requestKey }
      : { userId, orderId: input.orderId, applyKey: input.applyKey }
  const item = shallowReactive<PendingItem>({ reference, input, label, phase: 'sending' })
  uni.setStorageSync(storageKey(reference), reference)
  pending.push(item)
  return write(item, input, false)
}

export async function resend(item: PendingItem) {
  if (item.phase !== 'empty' || item.priceChange || !item.input || !pending.includes(item))
    throw new ApiError(1008001002)
  // 会员点重发时再读一次，防止核对后原请求已经完成。
  const found = await read(item, 'empty')
  if (found !== null) return found
  restorePending(memberFor(epoch.value).userId)
  if (!pending.includes(item)) throw new ApiError(1008001002)
  return write(item, item.input, true)
}
