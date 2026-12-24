import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

interface FollowUpQuery extends PageParam {
  customerId: string;
}
interface Note {
  content: string;
  nextFollowDate: null | string;
}
export interface FollowUp extends Note {
  id: string;
  createTime: string;
}

export async function getFollowUpPage(
  params: FollowUpQuery,
  config: NativeRequestConfig,
) {
  return parsePageResult<FollowUp>(
    await requestClient.get<PageResult<FollowUp>>('/crm/follow-up/page', {
      ...config,
      params,
    }),
  );
}

export function createFollowUp(
  data: Note & { customerId: string; version: number },
  config: NativeRequestConfig,
) {
  return requestClient.post<string>('/crm/follow-up/create', data, config);
}
