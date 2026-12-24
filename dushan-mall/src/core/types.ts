export interface Session {
  userId: string
  accessToken: string
  expiresTime: number
  refreshCookie?: string // 仅微信端由网络层保存，H5 由浏览器管理 HttpOnly Cookie
}

export interface Member {
  id: string
  nickname: string | null
  avatar: string | null
  mobile: string | null
  point: number
}

export interface Address {
  id: string
  name: string
  mobile: string
  areaId: number
  areaName: string | null
  detailAddress: string
  defaultStatus: boolean
}

export interface Page<T> {
  items: T[]
  total: number
}

export interface Category {
  id: string
  name: string
  imageUrl: string | null
  children: Category[]
}

export interface Product {
  id: string
  name: string
  categoryName: string
  minPriceFen: number
  maxPriceFen: number
  coverUrl: string
  inStock: boolean
}

export interface Sku {
  id: string
  specs: { propertyName: string; valueName: string }[]
  priceFen: number
  imageUrl: string | null
  inStock: boolean
}

export interface Detail extends Product {
  spuVersion: number
  fulfillmentType: 'EXPRESS' | 'MANUAL'
  description: string | null
  imageUrls: string[]
  skus: Sku[]
}

export interface Receiver {
  name: string
  mobile: string
  fullAddress: string
}

export interface Create {
  requestKey: string
  spuId: string
  skuId: string
  spuVersion: number
  quantity: number
  expectedUnitPriceFen: number
  fulfillmentType: Detail['fulfillmentType']
  deliveryTarget: string | null
  receiver: Receiver | null
}

export interface Apply {
  applyKey: string
  orderId: string
  version: number
  reason: string
}

export interface Refund {
  id: string
  bizRefundNo: string
  state: 'REQUESTED' | 'APPROVED' | 'REJECTED' | 'SUCCESS'
  reason: string
  reviewNote: string | null
  createTime: string
  payRefundState: 'PREPARED' | 'SENDING' | 'PROCESSING' | 'UNKNOWN' | 'SUCCESS' | 'FAILED' | null
  reviewedAt: string | null
  refundedAt: string | null
}

export interface Created {
  id: string
  orderNo: string
}

export interface Order extends Created {
  version: number
  payOrderId: string
  amountFen: number
  state: 'WAIT_PAY' | 'TO_FULFILL' | 'FULFILLING' | 'SHIPPED' | 'COMPLETED' | 'CANCELLED' | 'REFUNDED'
  payState: 'OPEN' | 'CLOSING' | 'CLOSED' | 'PAID' | 'REFUNDING' | 'REFUNDED'
  refundState: Refund['state'] | null
  productName: string
  specText: string | null
  quantity: number
  fulfillmentType: Detail['fulfillmentType']
  createTime: string
  reviewRequired: boolean
}

export interface OrderDetail extends Order {
  receiver: Receiver | null
  deliveryTarget: string | null
  deliveryNote: string | null
  paidAt: string | null
  shippedAt: string | null
  completedAt: string | null
  cancelledAt: string | null
  carrier: string | null
  trackingNo: string | null
  payVersion: number
  canCancel: boolean
  canReceive: boolean
  canApplyRefund: boolean
  canPay: boolean
  refunds: Refund[]
}

export interface Payment {
  id: string
  version: number
  products: string[]
  product: string | null
  amountFen: number
  state: Order['payState']
  attemptState: string | null
  canSubmit: boolean
  reviewRequired: boolean
}
