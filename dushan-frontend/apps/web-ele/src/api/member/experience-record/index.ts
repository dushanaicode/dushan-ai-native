import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace MemberExperienceRecordApi {
  export interface ExperienceRecordRespVO {
    bizId: string;
    bizType: number;
    createTime: string;
    description: string;
    experience: number;
    id: string;
    nickname: null | string;
    title: string;
    totalExperience: number;
    userId: string;
  }

  export interface ExperienceRecordPageReqVO extends PageParam {
    bizId?: string;
    bizType?: number;
    createTime?: string[];
    nickname?: string;
    title?: string;
    userId?: string;
  }
}

/** 分页查询会员经验记录。 */
export async function getMemberExperienceRecordPage(
  params: MemberExperienceRecordApi.ExperienceRecordPageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<MemberExperienceRecordApi.ExperienceRecordRespVO>(
    await requestClient.get<
      PageResult<MemberExperienceRecordApi.ExperienceRecordRespVO>
    >('/member/experience-record/page', {
      ...config,
      params,
      paramsSerializer: 'repeat',
    }),
  );
}

/** 获取会员经验记录详情。 */
export function getMemberExperienceRecord(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.get<MemberExperienceRecordApi.ExperienceRecordRespVO>(
    '/member/experience-record/get',
    { ...config, params: { id } },
  );
}
