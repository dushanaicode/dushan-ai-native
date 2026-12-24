import type { MemberStatusUpdateReqVO } from '#/api/member/status';
import type { MemberUserApi } from '#/api/member/user';
import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { normalizeMemberStatusUpdate } from '#/api/member/status';
import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export namespace MemberSegmentApi {
  export type LogicalOperator = 'and' | 'or';

  export interface SegmentConditionVO {
    field: string;
    operator: string;
    value?: unknown;
  }

  export interface SegmentRuleExpressionVO {
    conditions: SegmentConditionVO[];
    groups: SegmentRuleExpressionVO[];
    logicalOperator: LogicalOperator;
  }

  export interface SegmentRespVO {
    createTime: string;
    description: null | string;
    id: string;
    lastCalculateTime: null | string;
    name: string;
    ruleExpression: SegmentRuleExpressionVO;
    status: number;
    userCount: number;
  }

  export interface SegmentSaveReqVO {
    description?: null | string;
    id?: string;
    name: string;
    ruleExpression: SegmentRuleExpressionVO;
    status: number;
  }

  export interface SegmentPageReqVO extends PageParam {
    createTime?: string[];
    name?: string;
    status?: number;
  }

  export interface SegmentUserPageReqVO extends PageParam {
    id: string;
  }
}

/** 分页查询会员动态分群。 */
export async function getMemberSegmentPage(
  params: MemberSegmentApi.SegmentPageReqVO,
) {
  return parsePageResult<MemberSegmentApi.SegmentRespVO>(
    await requestClient.get<PageResult<MemberSegmentApi.SegmentRespVO>>(
      '/member/segment/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取会员动态分群详情。 */
export function getMemberSegment(id: string, config?: NativeRequestConfig) {
  return requestClient.get<MemberSegmentApi.SegmentRespVO>(
    '/member/segment/get',
    { ...config, params: { id } },
  );
}

/** 创建会员动态分群。 */
export function createMemberSegment(
  data: MemberSegmentApi.SegmentSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post<string>('/member/segment/create', data, config);
}

/** 更新会员动态分群。 */
export function updateMemberSegment(
  data: MemberSegmentApi.SegmentSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/member/segment/update', data, config);
}

/** 更新会员动态分群状态。 */
export function updateMemberSegmentStatus(
  data: MemberStatusUpdateReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>(
    '/member/segment/update-status',
    normalizeMemberStatusUpdate(data, '会员分群'),
    config,
  );
}

/** 删除会员动态分群。 */
export function deleteMemberSegment(id: string, config?: NativeRequestConfig) {
  return requestClient.delete<boolean>('/member/segment/delete', {
    ...config,
    params: { id },
  });
}

/** 分页查询分群命中的会员精简信息。 */
export async function getMemberSegmentUserPage(
  params: MemberSegmentApi.SegmentUserPageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<MemberUserApi.UserSimpleRespVO>(
    await requestClient.get<PageResult<MemberUserApi.UserSimpleRespVO>>(
      '/member/segment/user-page',
      { ...config, params },
    ),
  );
}

/** 分页查询分群命中的会员编号列表。 */
export async function getMemberSegmentUserIds(
  params: MemberSegmentApi.SegmentUserPageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<string>(
    await requestClient.get<PageResult<string>>(
      '/member/segment/get-user-ids',
      {
        ...config,
        params,
      },
    ),
  );
}

/** 清除并重算单个分群缓存。 */
export function clearMemberSegmentCache(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.post<boolean>(
    '/member/segment/clear-cache',
    { id },
    config,
  );
}
