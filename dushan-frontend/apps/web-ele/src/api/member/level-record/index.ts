import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace MemberLevelRecordApi {
  export interface LevelRecordRespVO {
    createTime: string;
    description: string;
    discountPercent: number;
    experience: number;
    id: string;
    level: number;
    levelId: null | string;
    nickname: null | string;
    remark: null | string;
    userExperience: number;
    userId: string;
  }

  export interface LevelRecordPageReqVO extends PageParam {
    createTime?: string[];
    levelId?: string;
    nickname?: string;
    userId?: string;
  }
}

/** 分页查询会员等级变更记录。 */
export async function getMemberLevelRecordPage(
  params: MemberLevelRecordApi.LevelRecordPageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<MemberLevelRecordApi.LevelRecordRespVO>(
    await requestClient.get<PageResult<MemberLevelRecordApi.LevelRecordRespVO>>(
      '/member/level-record/page',
      { ...config, params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取会员等级变更记录详情。 */
export function getMemberLevelRecord(id: string, config?: NativeRequestConfig) {
  return requestClient.get<MemberLevelRecordApi.LevelRecordRespVO>(
    '/member/level-record/get',
    { ...config, params: { id } },
  );
}
