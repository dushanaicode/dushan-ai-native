import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace AiUsageApi {
  export interface UsageFilter {
    modelId?: string;
    userId?: string;
    startTime: string;
    endTime: string;
  }

  export interface Usage {
    id: string;
    userId: string;
    userName: null | string;
    conversationId: string;
    requestId: string;
    modelId: string;
    modelName: string;
    providerId: string;
    step: number;
    createTime: string;
    elapsedMs: null | number;
    state: 'cancelled' | 'completed' | 'failed' | 'started' | 'unknown';
    meter: 'actual' | 'estimated' | 'unknown';
    inputTokens: null | number;
    outputTokens: null | number;
    errorCode: null | number;
    errorText: null | string;
  }

  export interface UsageSummary {
    calls: number;
    failed: number;
    actualCalls: number;
    estimatedCalls: number;
    unknownCalls: number;
    actualInput: number;
    actualOutput: number;
    estimatedInput: number;
    estimatedOutput: number;
  }
}

export async function getUsagePage(
  params: AiUsageApi.UsageFilter & Required<PageParam>,
  config?: NativeRequestConfig,
) {
  return parsePageResult<AiUsageApi.Usage>(
    await requestClient.get<PageResult<AiUsageApi.Usage>>('/ai/usage/page', {
      ...config,
      params,
    }),
  );
}

export function getUsageSummary(
  params: AiUsageApi.UsageFilter,
  config?: NativeRequestConfig,
) {
  return requestClient.get<AiUsageApi.UsageSummary>('/ai/usage/summary', {
    ...config,
    params,
  });
}
