import type { MemberStatusUpdateReqVO } from '#/api/member/status';
import type { NativeRequestConfig } from '#/api/response';

import { normalizeMemberStatusUpdate } from '#/api/member/status';
import { requestClient } from '#/api/request';
import { parseListResult } from '#/api/response';

export namespace MemberLevelApi {
  export interface LevelRespVO {
    backgroundUrl: null | string;
    createTime: string;
    discountPercent: number;
    experience: number;
    icon: null | string;
    id: string;
    level: number;
    name: string;
    status: number;
  }

  export interface LevelSimpleRespVO {
    icon: null | string;
    id: string;
    name: string;
  }

  export interface LevelListReqVO {
    name?: string;
    status?: number;
  }

  export interface LevelSaveReqVO {
    backgroundUrl?: null | string;
    discountPercent: number;
    experience: number;
    icon?: null | string;
    id?: string;
    level: number;
    name: string;
    status: number;
  }
}

/** 查询会员等级全量列表。 */
export async function getMemberLevelList(
  params?: MemberLevelApi.LevelListReqVO,
) {
  return parseListResult<MemberLevelApi.LevelRespVO>(
    await requestClient.get<MemberLevelApi.LevelRespVO[]>(
      '/member/level/list',
      {
        params,
      },
    ),
  );
}

/** 获取启用状态会员等级精简列表。 */
export async function getSimpleMemberLevelList() {
  return parseListResult<MemberLevelApi.LevelSimpleRespVO>(
    await requestClient.get<MemberLevelApi.LevelSimpleRespVO[]>(
      '/member/level/simple-list',
    ),
  );
}

/** 获取会员等级详情。 */
export function getMemberLevel(id: string, config?: NativeRequestConfig) {
  return requestClient.get<MemberLevelApi.LevelRespVO>('/member/level/get', {
    ...config,
    params: { id },
  });
}

/** 创建会员等级。 */
export function createMemberLevel(
  data: MemberLevelApi.LevelSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<string>('/member/level/create', data, config);
}

/** 更新会员等级。 */
export function updateMemberLevel(
  data: MemberLevelApi.LevelSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/member/level/update', data, config);
}

/** 更新会员等级状态。 */
export function updateMemberLevelStatus(
  data: MemberStatusUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/level/update-status',
    normalizeMemberStatusUpdate(data, '会员等级'),
    config,
  );
}

/** 删除会员等级。 */
export function deleteMemberLevel(id: string, config?: NativeRequestConfig) {
  return requestClient.delete<boolean>('/member/level/delete', {
    ...config,
    params: { id },
  });
}
