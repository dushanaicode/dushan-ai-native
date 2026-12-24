import { ApiError, request } from '../../core/request'
import type { Order, OrderDetail, Page, Refund } from '../../core/types'

export function money(fen: number) {
  if (!Number.isSafeInteger(fen) || fen < 0) throw new ApiError(-2)
  return '¥' + Math.floor(fen / 100) + '.' + String(fen % 100).padStart(2, '0')
}

// 服务端只返回无偏移的 UTC 整秒。按数值构造，避免各端对日期字符串解析不一致。
export function localTime(value: string) {
  const parts = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})$/.exec(value)
  if (!parts) throw new ApiError(-2)
  const [year, month, day, hour, minute, second] = parts.slice(1).map(Number)
  const date = new Date(Date.UTC(year, month - 1, day, hour, minute, second))
  if (date.toISOString().slice(0, 19) !== value) throw new ApiError(-2)
  const pad = (n: number) => String(n).padStart(2, '0')
  const localDay = [date.getFullYear(), pad(date.getMonth() + 1), pad(date.getDate())].join('-')
  return localDay + ' ' + [date.getHours(), date.getMinutes(), date.getSeconds()].map(pad).join(':')
}

export function key() {
  // 业务去重号，不用作身份凭据。
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16))
    .join('')
    .toUpperCase()
}

export function refundStatus(refund: Refund) {
  return refund.state === 'APPROVED' && refund.payRefundState === 'FAILED' ? 'refundFailed' : refund.state
}

export function paymentStatus(value: Order['payState']) {
  if (value === 'PAID') return 'confirming'
  if (value === 'CLOSING') return 'closing'
  if (value === 'CLOSED') return 'closed'
}

export function state(order: Order | OrderDetail) {
  if (order.reviewRequired) return 'review'
  if (order.state === 'WAIT_PAY') {
    const status = paymentStatus(order.payState)
    if (status) return status
  }
  if (
    order.refundState === 'APPROVED' &&
    'refunds' in order &&
    order.refunds.some((item) => refundStatus(item) === 'refundFailed')
  )
    return 'refundFailed'
  if (order.refundState === 'REQUESTED' || order.refundState === 'APPROVED') return order.refundState
  return order.state
}

export function actions(order: OrderDetail) {
  return {
    pay: order.canPay && order.payState === 'OPEN',
    cancel: order.canCancel,
    receive: order.canReceive,
    refund: order.canApplyRefund,
  }
}

export const orders = (page: number) =>
  request<Page<Order>>('/trade/order/page', 'GET', { page, pageSize: 10 })
export async function detail(id: string) {
  const value = await request<OrderDetail>('/trade/order/get', 'GET', { id })
  if (
    value.id !== id ||
    ![value.canCancel, value.canPay, value.canReceive, value.canApplyRefund].every(
      (flag) => typeof flag === 'boolean'
    )
  )
    throw new ApiError(-2)
  return value
}

export async function update(order: OrderDetail, action: 'cancel' | 'receive') {
  const { id, version, payVersion } = order
  if (!actions(order)[action]) throw new ApiError(1008002000)
  await request(
    '/trade/order/' + action,
    'POST',
    action === 'cancel' ? { id, version, payVersion } : { id, version }
  )
}
