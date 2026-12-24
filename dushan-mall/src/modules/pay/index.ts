import { ApiError, request } from '../../core/request'
import type { OrderDetail, Payment } from '../../core/types'
import { actions, key, paymentStatus } from '../trade'

export async function payment(order: OrderDetail) {
  const result = await request<Payment>('/pay/order/get', 'GET', { id: order.payOrderId })
  if (result.id !== order.payOrderId || result.amountFen !== order.amountFen) throw new ApiError(-2)
  return result
}

export function channel(order: OrderDetail, pay: Payment | undefined) {
  if (order.state !== 'WAIT_PAY') return 'finished'
  if (order.reviewRequired || pay?.reviewRequired) return 'review'
  const status = paymentStatus(pay && pay.state !== 'OPEN' ? pay.state : order.payState)
  if (status) return status
  // 提交期间撤下旧支付单，重新读取成功后才恢复操作入口。
  if (!pay) return
  if (
    pay.state === 'OPEN' &&
    pay.attemptState !== null &&
    ['PREPARED', 'SENDING', 'WAITING', 'CLOSING', 'UNKNOWN'].includes(pay.attemptState)
  )
    return pay.product === 'MOCK' && pay.attemptState === 'WAITING' ? 'submitted' : 'checking'
  if (actions(order).pay && pay.state === 'OPEN' && pay.canSubmit && pay.products.includes('MOCK'))
    return 'mock'
  return 'noChannel'
}

export function payMock(order: OrderDetail, pay: Payment) {
  if (channel(order, pay) !== 'mock') throw new ApiError(1008002000)
  return request('/pay/order/submit', 'POST', {
    orderId: pay.id,
    version: pay.version,
    product: 'MOCK',
    requestKey: key(),
  })
}
