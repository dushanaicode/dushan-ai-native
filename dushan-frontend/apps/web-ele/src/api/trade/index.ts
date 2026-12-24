import type { PayRefundApi } from '#/api/pay/refund';
import type { OrderState as PaymentState, Version } from '#/api/pay/types';
import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export const orderStates = [
  'WAIT_PAY',
  'TO_FULFILL',
  'FULFILLING',
  'SHIPPED',
  'COMPLETED',
  'CANCELLED',
  'REFUNDED',
] as const;
export const refundStates = [
  'REQUESTED',
  'APPROVED',
  'REJECTED',
  'SUCCESS',
] as const;
export const fulfillmentTypes = ['EXPRESS', 'MANUAL'] as const;
type OrderState = (typeof orderStates)[number];
type RefundState = (typeof refundStates)[number];
type Fulfillment = (typeof fulfillmentTypes)[number];

interface Summary {
  id: string;
  memberId: string;
  memberNickname: null | string;
  orderNo: string;
  amountFen: number;
  currency: 'CNY';
  createTime: string;
  payState: PaymentState;
  reviewRequired: boolean;
}

export interface Order extends Summary, Version {
  payOrderId: string;
  state: OrderState;
  expiresAt: string;
  productName: string;
  specText: null | string;
  quantity: number;
  unitPriceFen: number;
  fulfillmentType: Fulfillment;
  refundState: null | RefundState;
  claimedBy: null | string;
  claimedByName: null | string;
}

interface Delivery {
  payVersion: number;
  carrier: null | string;
  trackingNo: null | string;
  deliveryRef: null | string;
  completedAt: null | string;
}

export interface OrderDetail extends Delivery, Order {
  spuId: string;
  skuId: string;
  claimedAt: null | string;
  deliveryTarget: null | string;
  receiver: null | { fullAddress: string; mobile: string; name: string };
  shippedAt: null | string;
  autoReceiveAt: null | string;
  deliveryNote: null | string;
  cancelledAt: null | string;
  paidAt: null | string;
  timeline: {
    action:
      | 'APPLY'
      | 'APPROVE'
      | 'AUTO_RECEIVE'
      | 'CANCEL'
      | 'CLAIM'
      | 'COMPLETE'
      | 'CREATE'
      | 'PAID'
      | 'RECEIVE'
      | 'REFUNDED'
      | 'REJECT'
      | 'RELEASE'
      | 'SHIP';
    actorId: null | string;
    actorName: null | string;
    actorType: 'ADMIN' | 'JOB' | 'MEMBER' | 'PAY_NOTICE';
    eventNo: null | string;
    fromState: null | OrderState;
    occurredAt: string;
    orderVersion: number;
    reason: null | string;
    refundId: null | string;
    toState: OrderState;
  }[];
  canClaim: boolean;
  canRelease: boolean;
  canShip: boolean;
  canComplete: boolean;
  canCancel: boolean;
}

interface RefundVersion {
  id: string;
  orderVersion: number;
  refundVersion: number;
}

export interface Refund extends RefundVersion, Summary {
  bizRefundNo: string;
  orderId: string;
  orderState: OrderState;
  state: RefundState;
  payRefundState: null | PayRefundApi.State;
}

export interface RefundDetail extends Delivery, Refund {
  reason: string;
  fulfillmentType: Fulfillment;
  payOrderId: string;
  paidAt: string;
  payRefundId: null | string;
  payRefundVersion: null | number;
  reviewerId: null | string;
  reviewedAt: null | string;
  reviewNote: null | string;
  evidenceRef: null | string;
  reasonCode: null | PayRefundApi.Reason;
  refundedAt: null | string;
  canApprove: boolean;
  canReject: boolean;
  canResume: boolean;
  canRetry: boolean;
}

interface Search extends PageQuery {
  createTime?: string[];
  orderNo?: string;
}
interface OrderQuery extends Search {
  memberId?: string;
  payOrderId?: string;
  fulfillmentType?: Fulfillment;
  state?: OrderState;
}
interface RefundQuery extends Search {
  bizRefundNo?: string;
  state?: RefundState;
}

async function page<T>(
  path: string,
  params: Search,
  config: NativeRequestConfig,
) {
  const result = await requestClient.get<PageResult<T>>(path, {
    ...config,
    params,
    paramsSerializer: 'repeat',
  });
  return parsePageResult<T>(result);
}
export function getOrderPage(params: OrderQuery, config: NativeRequestConfig) {
  return page<Order>('/trade/order/page', params, config);
}
export function getRefundPage(
  params: RefundQuery,
  config: NativeRequestConfig,
) {
  return page<Refund>('/trade/refund/page', params, config);
}
export function getOrder(id: string, config: NativeRequestConfig) {
  return requestClient.get<OrderDetail>('/trade/order/get', {
    ...config,
    params: { id },
  });
}
export function getRefund(id: string, config: NativeRequestConfig) {
  return requestClient.get<RefundDetail>('/trade/refund/get', {
    ...config,
    params: { id },
  });
}

type OrderCommand =
  | ['cancel', Version & { payVersion: number }]
  | ['claim', Version]
  | ['complete', Version & { deliveryNote: string; deliveryRef: string }]
  | ['release', Version & { reason: string }]
  | ['ship', Version & { carrier: string; trackingNo: string }];

export function updateOrder(
  config: NativeRequestConfig,
  ...[action, data]: OrderCommand
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<OrderDetail>(
    `/trade/order/${action}`,
    data,
    options,
  );
}

type Payout = RefundVersion & { payVersion: number };
type RefundCommand =
  | ['resume', Payout]
  | ['retry', Payout & { payRefundVersion: number }]
  | [
      'review',
      Payout & {
        decision: 'APPROVE';
        evidenceRef: null | string;
        reasonCode: PayRefundApi.Reason;
        reviewNote: null | string;
      },
    ]
  | ['review', RefundVersion & { decision: 'REJECT'; reviewNote: string }];

export function updateRefund(
  config: NativeRequestConfig,
  ...[action, data]: RefundCommand
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<RefundDetail>(
    `/trade/refund/${action}`,
    data,
    options,
  );
}
