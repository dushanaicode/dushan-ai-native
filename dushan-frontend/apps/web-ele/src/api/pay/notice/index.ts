import type { Version } from '../types';

import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace PayNoticeApi {
  export const states = [
    'PENDING',
    'RUNNING',
    'RETRY',
    'UNKNOWN',
    'DONE',
    'DEAD',
  ] as const;
  export type State = (typeof states)[number];
  export type EventType = 'PAID' | 'REFUNDED';
  export interface RespVO extends Version {
    eventNo: string;
    orderId: string;
    bizNo: string;
    refundId: null | string;
    eventType: EventType;
    state: State;
    attempts: number;
    nextAt: null | string;
    lastCode: null | string;
    doneAt: null | string;
    createTime: string;
  }
  export interface Log {
    id: string;
    attemptNo: number;
    startedAt: string;
    finishedAt: null | string;
    outcome: 'committed' | 'not_executed' | 'rolled_back' | 'unknown' | null;
    resultCode: null | string;
  }
  export interface Detail extends RespVO {
    logs: Log[];
  }
  export interface PageReqVO extends PageQuery {
    eventNo?: string;
    bizNo?: string;
    eventType?: EventType;
    state?: State;
    createTime?: string[];
  }
}

export async function getNoticePage(
  params: PayNoticeApi.PageReqVO,
  config?: NativeRequestConfig,
) {
  const data = await requestClient.get<PageResult<PayNoticeApi.RespVO>>(
    '/pay/notice/page',
    { ...config, params, paramsSerializer: 'repeat' },
  );
  return parsePageResult<PayNoticeApi.RespVO>(data);
}

export function getNotice(id: string, config?: NativeRequestConfig) {
  return requestClient.get<PayNoticeApi.Detail>('/pay/notice/get', {
    ...config,
    params: { id },
  });
}

export function retryNotice(data: Version, config?: NativeRequestConfig) {
  return requestClient.post<PayNoticeApi.RespVO>(
    '/pay/notice/retry',
    data,
    config,
  );
}
