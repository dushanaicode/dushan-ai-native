import type { MemberStatusUpdateReqVO } from '#/api/member/status';
import type { NativeRequestConfig } from '#/api/response';

import { normalizeMemberStatusUpdate } from '#/api/member/status';
import { requestClient } from '#/api/request';
import { parseListResult } from '#/api/response';

export namespace MemberSignInConfigApi {
  export interface SignInConfigRespVO {
    createTime: string;
    day: number;
    experience: number;
    id: string;
    point: number;
    status: number;
  }

  export interface SignInConfigSaveReqVO {
    day: number;
    experience: number;
    id?: string;
    point: number;
    status: number;
  }
}

/** 查询签到规则列表。 */
export async function getMemberSignInConfigList() {
  return parseListResult<MemberSignInConfigApi.SignInConfigRespVO>(
    await requestClient.get<MemberSignInConfigApi.SignInConfigRespVO[]>(
      '/member/sign-in/config/list',
    ),
  );
}

/** 获取签到规则详情。 */
export function getMemberSignInConfig(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.get<MemberSignInConfigApi.SignInConfigRespVO>(
    '/member/sign-in/config/get',
    { ...config, params: { id } },
  );
}

/** 创建签到规则。 */
export function createMemberSignInConfig(
  data: MemberSignInConfigApi.SignInConfigSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<string>(
    '/member/sign-in/config/create',
    data,
    config,
  );
}

/** 更新签到规则。 */
export function updateMemberSignInConfig(
  data: MemberSignInConfigApi.SignInConfigSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/sign-in/config/update',
    data,
    config,
  );
}

/** 更新签到规则状态。 */
export function updateMemberSignInConfigStatus(
  data: MemberStatusUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/sign-in/config/update-status',
    normalizeMemberStatusUpdate(data, '签到规则'),
    config,
  );
}

/** 删除签到规则。 */
export function deleteMemberSignInConfig(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete<boolean>('/member/sign-in/config/delete', {
    ...config,
    params: { id },
  });
}
