import type { Version } from '../types';

import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace PayRefundApi {
  export const states = [
    'PREPARED',
    'SENDING',
    'PROCESSING',
    'UNKNOWN',
    'SUCCESS',
    'FAILED',
  ] as const;
  export type State = (typeof states)[number];
  export type Reason = 'CUSTOMER_REQUEST' | 'ORDER_ERROR';
  export interface Summary extends Version {
    appName: string;
    memberNickname: null | string;
    orderId: string;
    amountFen: number;
    currency: 'CNY';
    state: State;
    refundedAt: null | string;
    bizRefundNo: string;
  }
  export interface RespVO extends Summary {
    appId: string;
    memberId: string;
    receiptId: string;
    outRefundNo: string;
    reasonCode: Reason;
    channelRefundNo: null | string;
    nextCheckAt: null | string;
    checkCount: number;
    lastCode: null | string;
    createTime: string;
  }
  export interface CreateReqVO {
    orderId: string;
    bizRefundNo: string;
    amountFen: number;
    reasonCode: Reason;
    version: number;
  }
  export interface PageReqVO extends PageQuery {
    orderId?: string;
    bizRefundNo?: string;
    outRefundNo?: string;
    state?: State;
    createTime?: string[];
  }
}

export async function getRefundPage(
  params: PayRefundApi.PageReqVO,
  config?: NativeRequestConfig,
) {
  const data = await requestClient.get<PageResult<PayRefundApi.RespVO>>(
    '/pay/refund/page',
    { ...config, params, paramsSerializer: 'repeat' },
  );
  return parsePageResult<PayRefundApi.RespVO>(data);
}

export function getRefund(id: string, config?: NativeRequestConfig) {
  return requestClient.get<PayRefundApi.RespVO>('/pay/refund/get', {
    ...config,
    params: { id },
  });
}

export function createRefund(
  data: PayRefundApi.CreateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<PayRefundApi.RespVO>(
    '/pay/refund/create',
    data,
    config,
  );
}

export function syncRefund(data: Version, config?: NativeRequestConfig) {
  return requestClient.post<PayRefundApi.RespVO>(
    '/pay/refund/sync',
    data,
    config,
  );
}

export function retryRefund(data: Version, config?: NativeRequestConfig) {
  return requestClient.post<PayRefundApi.RespVO>(
    '/pay/refund/retry',
    data,
    config,
  );
}
