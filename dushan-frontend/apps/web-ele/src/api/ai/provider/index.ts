import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';
import type { SwitchStatusValue } from '#/constants/status';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace AiProviderApi {
  export interface Provider {
    id: string;
    code: string;
    name: string;
    protocol: string;
    baseUrl: string;
    status: SwitchStatusValue;
    version: number;
    hasKey: boolean;
  }

  export interface ProviderPageQuery extends Required<PageParam> {
    name?: string;
    status?: SwitchStatusValue;
  }

  export interface ProviderCreate {
    code: string;
    name: string;
    protocol: string;
    baseUrl: string;
    apiKey: string;
  }

  export interface ProviderUpdate {
    id: string;
    version: number;
    name: string;
  }

  export interface ProviderRotate {
    id: string;
    version: number;
    apiKey: string;
    baseUrl: string;
  }

  export type ProtocolList = {
    code: string;
    name: string;
  }[];

  export interface VersionStatus {
    id: string;
    version: number;
    status: SwitchStatusValue;
  }
}

export function getProtocols(config?: NativeRequestConfig) {
  return requestClient.get<AiProviderApi.ProtocolList>(
    '/ai/provider/protocol-list',
    config,
  );
}

export async function getProviderPage(
  params: AiProviderApi.ProviderPageQuery,
  config?: NativeRequestConfig,
) {
  return parsePageResult<AiProviderApi.Provider>(
    await requestClient.get<PageResult<AiProviderApi.Provider>>(
      '/ai/provider/page',
      { ...config, params },
    ),
  );
}

export function createProvider(
  data: AiProviderApi.ProviderCreate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<string>('/ai/provider/create', data, options);
}

export function updateProvider(
  data: AiProviderApi.ProviderUpdate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<true>('/ai/provider/update', data, options);
}

export function setProviderStatus(
  data: AiProviderApi.VersionStatus,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<true>('/ai/provider/update-status', data, options);
}

export function rotateKey(
  data: AiProviderApi.ProviderRotate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<true>('/ai/provider/rotate-key', data, options);
}
