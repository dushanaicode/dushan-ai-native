import type { Product, Status, Version } from '../types';

import type {
  NativeRequestConfig,
  PageQuery,
  PageResult,
} from '#/api/response';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace PayChannelApi {
  export interface RespVO extends Version {
    appId: string;
    appName: string;
    product: Product;
    merchantMask: string;
    gatewayAppMask: string;
    bindingValid: boolean;
    status: Status;
  }
  export interface PageVO extends PageResult<RespVO> {
    availableProducts: Product[];
  }
  export interface PageReqVO extends PageQuery {
    appId?: string;
    product?: Product;
    status?: Status;
  }
}

export async function getChannelPage(
  params: PayChannelApi.PageReqVO,
  config?: NativeRequestConfig,
) {
  const data = await requestClient.get<PayChannelApi.PageVO>(
    '/pay/channel/page',
    { ...config, params, paramsSerializer: 'repeat' },
  );
  if (!Array.isArray(data.availableProducts))
    throw new TypeError('availableProducts');
  return {
    ...parsePageResult<PayChannelApi.RespVO>(data),
    availableProducts: data.availableProducts,
  };
}

export function getChannel(id: string, config?: NativeRequestConfig) {
  return requestClient.get<PayChannelApi.RespVO>('/pay/channel/get', {
    ...config,
    params: { id },
  });
}

export function createChannel(
  data: { appId: string; credentialRef: string; product: Product },
  config?: NativeRequestConfig,
) {
  return requestClient.post<PayChannelApi.RespVO>(
    '/pay/channel/create',
    data,
    config,
  );
}

export function updateChannel(
  data: Version & { credentialRef: string },
  config?: NativeRequestConfig,
) {
  return requestClient.put<PayChannelApi.RespVO>(
    '/pay/channel/update',
    data,
    config,
  );
}

export function updateChannelStatus(
  data: Version & { status: Status },
  config?: NativeRequestConfig,
) {
  return requestClient.put<PayChannelApi.RespVO>(
    '/pay/channel/update-status',
    data,
    config,
  );
}
