import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';
import type { SwitchStatusValue } from '#/constants/status';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace AiModelApi {
  export interface Model {
    id: string;
    providerId: string;
    remoteName: string;
    name: string;
    contextTokens: number;
    outputTokens: number;
    status: SwitchStatusValue;
    version: number;
  }

  export interface ModelPageQuery extends Required<PageParam> {
    providerId: string;
    name?: string;
    status?: SwitchStatusValue;
  }

  export interface ModelCreate {
    providerId: string;
    remoteName: string;
    name: string;
    contextTokens: number;
    outputTokens: number;
  }

  export interface ModelUpdate {
    id: string;
    name: string;
    contextTokens: number;
    outputTokens: number;
    version: number;
  }

  export interface VersionStatus {
    id: string;
    version: number;
    status: SwitchStatusValue;
  }
}

export async function getModelPage(
  params: AiModelApi.ModelPageQuery,
  config?: NativeRequestConfig,
) {
  return parsePageResult<AiModelApi.Model>(
    await requestClient.get<PageResult<AiModelApi.Model>>('/ai/model/page', {
      ...config,
      params,
    }),
  );
}

export function createModel(
  data: AiModelApi.ModelCreate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.post<string>('/ai/model/create', data, options);
}

export function updateModel(
  data: AiModelApi.ModelUpdate,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<true>('/ai/model/update', data, options);
}

export function setModelStatus(
  data: AiModelApi.VersionStatus,
  config?: NativeRequestConfig,
) {
  const options: NativeRequestConfig = { ...config, allowAuthReplay: false };
  return requestClient.put<true>('/ai/model/update-status', data, options);
}
