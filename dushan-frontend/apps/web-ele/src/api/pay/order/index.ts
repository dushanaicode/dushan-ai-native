import type { PayRefundApi } from '../refund';
import type { OrderState, Product, Version } from '../types';

import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace PayOrderApi {
  export interface RespVO extends Version {
    appId: string;
    appName: string;
    bizNo: string;
    memberId: string;
    memberNickname: null | string;
    subject: string;
    amountFen: number;
    currency: 'CNY';
    state: OrderState;
    expiresAt: string;
    attemptCount: number;
    paidSeq: null | number;
    paidAt: null | string;
    closedAt: null | string;
    reviewRequired: boolean;
    createTime: string;
  }
  export interface Attempt extends Version {
    seqNo: number;
    channelId: string;
    product: Product;
    outTradeNo: string;
    state:
      | 'CLOSED'
      | 'CLOSING'
      | 'FAILED'
      | 'PAID'
      | 'PREPARED'
      | 'SENDING'
      | 'UNKNOWN'
      | 'WAITING';
    expiresAt: string;
    nextCheckAt: null | string;
    checkCount: number;
    lastCode: null | string;
    createTime: string;
  }
  export interface Receipt {
    id: string;
    attemptId: string;
    provider: 'ALIPAY' | 'MOCK' | 'WECHAT';
    tradeNo: string;
    amountFen: number;
    currency: 'CNY';
    paidAt: string;
    disposition: 'APPLIED' | 'REVIEW';
    reasonCode: null | string;
  }
  export interface Detail extends RespVO {
    attempts: Attempt[];
    receipts: Receipt[];
    refund: null | PayRefundApi.Summary;
    reviewCode: null | string;
  }
  export interface PageReqVO extends PageQuery {
    appId?: string;
    bizNo?: string;
    outTradeNo?: string;
    state?: OrderState;
    reviewRequired?: boolean;
    createTime?: string[];
  }
}

export async function getOrderPage(
  params: PayOrderApi.PageReqVO,
  config?: NativeRequestConfig,
) {
  const data = await requestClient.get<PageResult<PayOrderApi.RespVO>>(
    '/pay/order/page',
    { ...config, params, paramsSerializer: 'repeat' },
  );
  return parsePageResult<PayOrderApi.RespVO>(data);
}

export function getOrder(id: string, config?: NativeRequestConfig) {
  return requestClient.get<PayOrderApi.Detail>('/pay/order/get', {
    ...config,
    params: { id },
  });
}

export function syncOrder(data: Version, config?: NativeRequestConfig) {
  return requestClient.post<PayOrderApi.Detail>(
    '/pay/order/sync',
    data,
    config,
  );
}

export function closeOrder(data: Version, config?: NativeRequestConfig) {
  return requestClient.post<PayOrderApi.Detail>(
    '/pay/order/close',
    data,
    config,
  );
}

export function mockPay(
  data: Version & { attemptId: string },
  config: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<PayOrderApi.Detail>(
    '/pay/order/mock-pay',
    data,
    options,
  );
}
