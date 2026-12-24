import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

export namespace MemberTagApi {
  export type TagAction = 'add' | 'remove';

  export interface TagRespVO {
    createTime: string;
    id: string;
    name: string;
  }

  export interface TagCreateReqVO {
    name: string;
  }

  export interface TagUpdateReqVO {
    id: string;
    name: string;
  }

  export interface TagPageReqVO extends PageParam {
    createTime?: string[];
    name?: string;
  }

  export interface UserTagUpdateReqVO {
    action: TagAction;
    tagIds: string[];
    userIds: string[];
  }
}

/** 分页查询会员标签。 */
export async function getMemberTagPage(params: MemberTagApi.TagPageReqVO) {
  return parsePageResult<MemberTagApi.TagRespVO>(
    await requestClient.get<PageResult<MemberTagApi.TagRespVO>>(
      '/member/tag/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取会员标签精简列表。 */
export async function getSimpleMemberTagList() {
  return parseListResult<MemberTagApi.TagRespVO>(
    await requestClient.get<MemberTagApi.TagRespVO[]>(
      '/member/tag/simple-list',
    ),
  );
}

/** 按编号列表批量获取会员标签。 */
export async function getMemberTagList(ids: string[]) {
  return parseListResult<MemberTagApi.TagRespVO>(
    await requestClient.get<MemberTagApi.TagRespVO[]>('/member/tag/list', {
      params: { ids },
      paramsSerializer: 'repeat',
    }),
  );
}

/** 获取会员标签详情。 */
export function getMemberTag(id: string, config?: NativeRequestConfig) {
  return requestClient.get<MemberTagApi.TagRespVO>('/member/tag/get', {
    ...config,
    params: { id },
  });
}

/** 创建会员标签。 */
export function createMemberTag(
  data: MemberTagApi.TagCreateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<string>('/member/tag/create', data, config);
}

/** 更新会员标签。 */
export function updateMemberTag(
  data: MemberTagApi.TagUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/member/tag/update', data, config);
}

/** 删除会员标签。 */
export function deleteMemberTag(id: string, config?: NativeRequestConfig) {
  return requestClient.delete<boolean>('/member/tag/delete', {
    ...config,
    params: { id },
  });
}

/** 批量给会员打标或移出标签。 */
export function updateMemberUserTag(
  data: MemberTagApi.UserTagUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<boolean>(
    '/member/tag/update-user-tag',
    data,
    config,
  );
}
