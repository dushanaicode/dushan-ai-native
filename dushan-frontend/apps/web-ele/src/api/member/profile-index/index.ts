import type { MemberStatusUpdateReqVO } from '#/api/member/status';
import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { normalizeMemberStatusUpdate } from '#/api/member/status';
import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

export namespace MemberProfileIndexApi {
  export interface ProfileIndexRespVO {
    category: string;
    code: string;
    createTime: string;
    dataType: string;
    description: null | string;
    id: string;
    name: string;
    sourceConfig: null | Record<string, unknown>;
    sourceType: string;
    status: number;
  }

  export interface ProfileIndexSaveReqVO {
    category: string;
    code: string;
    dataType: string;
    description?: null | string;
    id?: string;
    name: string;
    sourceConfig?: null | Record<string, unknown>;
    sourceType: string;
    status: number;
  }

  export interface ProfileIndexPageReqVO extends PageParam {
    category?: string;
    code?: string;
    createTime?: string[];
    dataType?: string;
    name?: string;
    status?: number;
  }
}

/** 分页查询会员画像指标。 */
export async function getMemberProfileIndexPage(
  params: MemberProfileIndexApi.ProfileIndexPageReqVO,
) {
  return parsePageResult<MemberProfileIndexApi.ProfileIndexRespVO>(
    await requestClient.get<
      PageResult<MemberProfileIndexApi.ProfileIndexRespVO>
    >('/member/profile-index/page', { params, paramsSerializer: 'repeat' }),
  );
}

/** 查询会员画像指标列表。 */
export async function getMemberProfileIndexList(ids?: string[]) {
  return parseListResult<MemberProfileIndexApi.ProfileIndexRespVO>(
    await requestClient.get<MemberProfileIndexApi.ProfileIndexRespVO[]>(
      '/member/profile-index/list',
      {
        params: ids ? { ids } : undefined,
        paramsSerializer: 'repeat',
      },
    ),
  );
}

/** 获取会员画像指标详情。 */
export function getMemberProfileIndex(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.get<MemberProfileIndexApi.ProfileIndexRespVO>(
    '/member/profile-index/get',
    { ...config, params: { id } },
  );
}

/** 创建会员画像指标。 */
export function createMemberProfileIndex(
  data: MemberProfileIndexApi.ProfileIndexSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<string>(
    '/member/profile-index/create',
    data,
    config,
  );
}

/** 更新会员画像指标。 */
export function updateMemberProfileIndex(
  data: MemberProfileIndexApi.ProfileIndexSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/profile-index/update',
    data,
    config,
  );
}

/** 更新会员画像指标状态。 */
export function updateMemberProfileIndexStatus(
  data: MemberStatusUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/profile-index/update-status',
    normalizeMemberStatusUpdate(data, '画像指标'),
    config,
  );
}

/** 删除会员画像指标。 */
export function deleteMemberProfileIndex(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete<boolean>('/member/profile-index/delete', {
    ...config,
    params: { id },
  });
}
