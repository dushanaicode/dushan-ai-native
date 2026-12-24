import type { Status, Version } from '../types';

import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace PayAppApi {
  export interface RespVO extends Version {
    appCode: 'DEMO' | 'TRADE';
    name: string;
    status: Status;
  }
  export interface PageReqVO extends PageQuery {
    name?: string;
    status?: Status;
  }
}

export async function getAppPage(
  params: PayAppApi.PageReqVO,
  config?: NativeRequestConfig,
) {
  const data = await requestClient.get<PageResult<PayAppApi.RespVO>>(
    '/pay/app/page',
    { ...config, params, paramsSerializer: 'repeat' },
  );
  return parsePageResult<PayAppApi.RespVO>(data);
}

export function getApp(id: string, config?: NativeRequestConfig) {
  return requestClient.get<PayAppApi.RespVO>('/pay/app/get', {
    ...config,
    params: { id },
  });
}

export function updateApp(
  data: Version & { name: string },
  config?: NativeRequestConfig,
) {
  return requestClient.put<PayAppApi.RespVO>('/pay/app/update', data, config);
}

export function updateAppStatus(
  data: Version & { status: Status },
  config?: NativeRequestConfig,
) {
  return requestClient.put<PayAppApi.RespVO>(
    '/pay/app/update-status',
    data,
    config,
  );
}
