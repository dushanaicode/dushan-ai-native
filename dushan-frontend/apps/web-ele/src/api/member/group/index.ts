import type { MemberStatusUpdateReqVO } from '#/api/member/status';
import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { normalizeMemberStatusUpdate } from '#/api/member/status';
import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

export namespace MemberGroupApi {
  export interface GroupRespVO {
    createTime: string;
    id: string;
    name: string;
    remark: null | string;
    status: number;
  }

  export interface GroupSimpleRespVO {
    id: string;
    name: string;
  }

  export interface GroupCreateReqVO {
    name: string;
    remark?: null | string;
    status: number;
  }

  export interface GroupUpdateReqVO extends GroupCreateReqVO {
    id: string;
  }

  export interface GroupPageReqVO extends PageParam {
    createTime?: string[];
    name?: string;
    status?: number;
  }
}

/** 分页查询会员分组。 */
export async function getMemberGroupPage(
  params: MemberGroupApi.GroupPageReqVO,
) {
  return parsePageResult<MemberGroupApi.GroupRespVO>(
    await requestClient.get<PageResult<MemberGroupApi.GroupRespVO>>(
      '/member/group/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取已启用会员分组精简列表。 */
export async function getSimpleMemberGroupList() {
  return parseListResult<MemberGroupApi.GroupSimpleRespVO>(
    await requestClient.get<MemberGroupApi.GroupSimpleRespVO[]>(
      '/member/group/simple-list',
    ),
  );
}

/** 获取会员分组详情。 */
export function getMemberGroup(id: string, config?: NativeRequestConfig) {
  return requestClient.get<MemberGroupApi.GroupRespVO>('/member/group/get', {
    ...config,
    params: { id },
  });
}

/** 创建会员分组。 */
export function createMemberGroup(
  data: MemberGroupApi.GroupCreateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<string>('/member/group/create', data, config);
}

/** 更新会员分组。 */
export function updateMemberGroup(
  data: MemberGroupApi.GroupUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/member/group/update', data, config);
}

/** 更新会员分组状态。 */
export function updateMemberGroupStatus(
  data: MemberStatusUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/group/update-status',
    normalizeMemberStatusUpdate(data, '会员分组'),
    config,
  );
}

/** 删除会员分组。 */
export function deleteMemberGroup(id: string, config?: NativeRequestConfig) {
  return requestClient.delete<boolean>('/member/group/delete', {
    ...config,
    params: { id },
  });
}
