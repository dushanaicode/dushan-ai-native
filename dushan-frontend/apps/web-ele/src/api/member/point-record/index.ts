import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace MemberPointRecordApi {
  export interface PointRecordRespVO {
    action: number;
    bizId: string;
    bizType: number;
    createTime: string;
    description: null | string;
    expireTime: null | string;
    id: string;
    nickname: null | string;
    point: number;
    remainingPoint: number;
    title: string;
    totalPoint: number;
    userId: string;
  }

  export interface PointRecordPageReqVO extends PageParam {
    action?: number;
    bizType?: number;
    createTime?: string[];
    nickname?: string;
    title?: string;
    userId?: string;
  }
}

/** 分页查询会员积分记录。 */
export async function getMemberPointRecordPage(
  params: MemberPointRecordApi.PointRecordPageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<MemberPointRecordApi.PointRecordRespVO>(
    await requestClient.get<PageResult<MemberPointRecordApi.PointRecordRespVO>>(
      '/member/point/record/page',
      { ...config, params, paramsSerializer: 'repeat' },
    ),
  );
}
