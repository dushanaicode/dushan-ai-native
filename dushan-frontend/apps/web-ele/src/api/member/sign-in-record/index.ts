import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace MemberSignInRecordApi {
  export interface SignInRecordRespVO {
    createTime: string;
    day: number;
    experience: number;
    id: string;
    nickname: null | string;
    point: number;
    signDate: string;
    userId: string;
  }

  export interface SignInRecordPageReqVO extends PageParam {
    createTime?: string[];
    day?: number;
    nickname?: string;
    signDate?: string[];
    userId?: string;
  }
}

/** 分页查询签到记录。 */
export async function getMemberSignInRecordPage(
  params: MemberSignInRecordApi.SignInRecordPageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<MemberSignInRecordApi.SignInRecordRespVO>(
    await requestClient.get<
      PageResult<MemberSignInRecordApi.SignInRecordRespVO>
    >('/member/sign-in/record/page', {
      ...config,
      params,
      paramsSerializer: 'repeat',
    }),
  );
}
