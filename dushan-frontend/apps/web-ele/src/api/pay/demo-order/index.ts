import type { PayRefundApi } from '../refund';
import type { OrderState, Product, Version } from '../types';

import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace PayDemoOrderApi {
  export interface RespVO extends Version {
    memberId: string;
    memberNickname: null | string;
    title: string;
    amountFen: number;
    payOrderId: string;
    paid: boolean;
    refunded: boolean;
    createTime: string;
    orderState: OrderState;
    orderVersion: number;
    attemptId: null | string;
    product: null | Product;
    reviewRequired: boolean;
    refundId: null | string;
    canMockPay: boolean;
    canRefund: boolean;
  }
  export interface CreateReqVO {
    requestKey: string;
    memberId: string;
    title: string;
    amountFen: number;
  }
  export interface RefundReqVO extends Version {
    orderVersion: number;
    bizRefundNo: string;
    reasonCode: PayRefundApi.Reason;
  }
  export interface MockPayReqVO extends Version {
    orderVersion: number;
    attemptId: string;
  }
  export interface PageReqVO extends PageQuery {
    memberId?: string;
    payOrderId?: string;
    paid?: boolean;
    refunded?: boolean;
    createTime?: string[];
  }
}

export async function getDemoOrderPage(
  params: PayDemoOrderApi.PageReqVO,
  config?: NativeRequestConfig,
) {
  const data = await requestClient.get<PageResult<PayDemoOrderApi.RespVO>>(
    '/pay/demo-order/page',
    { ...config, params, paramsSerializer: 'repeat' },
  );
  return parsePageResult<PayDemoOrderApi.RespVO>(data);
}

export function getDemoOrder(id: string, config?: NativeRequestConfig) {
  return requestClient.get<PayDemoOrderApi.RespVO>('/pay/demo-order/get', {
    ...config,
    params: { id },
  });
}

export function createDemoOrder(
  data: PayDemoOrderApi.CreateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<PayDemoOrderApi.RespVO>(
    '/pay/demo-order/create',
    data,
    config,
  );
}

export function refundDemoOrder(
  data: PayDemoOrderApi.RefundReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<PayRefundApi.Summary>(
    '/pay/demo-order/refund',
    data,
    config,
  );
}

export function mockPayDemoOrder(
  data: PayDemoOrderApi.MockPayReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<PayDemoOrderApi.RespVO>(
    '/pay/demo-order/mock-pay',
    data,
    config,
  );
}
