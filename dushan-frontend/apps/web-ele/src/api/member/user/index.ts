import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { normalizeCalendarDate } from '#/api/member/calendar-date';
import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

export { normalizeCalendarDate } from '#/api/member/calendar-date';

const MAX_INT32 = 2_147_483_647;
const MAX_BIZ_ID_LENGTH = 64;

function normalizeUserBirthday(
  user: MemberUserApi.UserRespVO,
): MemberUserApi.UserRespVO {
  if (
    typeof user !== 'object' ||
    user === null ||
    typeof user.birthday !== 'string'
  ) {
    return user;
  }
  return {
    ...user,
    birthday: normalizeCalendarDate(user.birthday),
  };
}

function requireNonBlankString(value: string, label: string): string {
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new Error(`${label}不能为空`);
  }
  return value.trim();
}

export namespace MemberUserApi {
  export interface OnlineDeviceRespVO {
    clientId: string;
    deviceName: null | string;
    familyId: string;
    ipaddr: null | string;
    loginTime: string;
  }

  export interface UserCredentialsRespVO {
    identities: {
      identityType: number;
      mobile: null | string;
      verified: boolean;
    }[];
    passwordSet: boolean;
  }

  export interface UserRespVO {
    areaId: null | number;
    areaName: null | string;
    avatar: null | string;
    birthday: null | string;
    createTime: null | string;
    email: null | string;
    experience: number;
    groupId: null | string;
    groupName: null | string;
    id: string;
    levelId: null | string;
    levelName: null | string;
    loginDate: null | string;
    loginIp: null | string;
    mark: null | string;
    mobile: null | string;
    name: null | string;
    nickname: null | string;
    point: number;
    registerIp: null | string;
    registerTerminal: null | number;
    sex: null | number;
    status: number;
    tagIds: string[];
    tagNames: string[];
    username: null | string;
  }

  export interface UserPageReqVO extends PageParam {
    createTime?: string[];
    email?: string;
    groupId?: string;
    levelId?: string;
    loginDate?: string[];
    mobile?: string;
    nickname?: string;
    status?: number;
    tagIds?: string[];
  }

  export interface UserUpdateReqVO {
    areaId?: null | number;
    avatar?: null | string;
    birthday?: null | string;
    email?: null | string;
    groupId?: null | string;
    id: string;
    mark?: null | string;
    mobile?: null | string;
    name?: null | string;
    nickname?: string;
    sex?: null | number;
    status?: number;
    tagIds?: string[];
  }

  export interface UserUpdateStatusReqVO {
    id: string;
    status: number;
  }

  export interface UserUpdateLevelReqVO {
    id: string;
    levelId: null | string;
    reason: string;
  }

  export interface UserUpdatePointReqVO {
    bizId: string;
    changePoint: number;
    id: string;
  }

  export interface UserPointAdjustmentQueryReqVO {
    bizId: string;
    userId: string;
  }

  export interface UserPointAdjustmentSettledRespVO {
    action: number;
    bizId: string;
    createTime: string;
    point: number;
    recordId: string;
    settled: true;
    totalPoint: number;
    userId: string;
  }

  export interface UserPointAdjustmentUnsettledRespVO {
    action: null;
    bizId: string;
    createTime: null;
    point: null;
    recordId: null;
    settled: false;
    totalPoint: null;
    userId: null;
  }

  export type UserPointAdjustmentRespVO =
    | UserPointAdjustmentSettledRespVO
    | UserPointAdjustmentUnsettledRespVO;

  export interface UserSimpleRespVO {
    id: string;
    mobile: null | string;
    nickname: null | string;
    status: number;
  }

  export interface UserSimplePageReqVO extends PageParam {
    keyword?: string;
  }
}

/** 分页查询会员用户。 */
export async function getMemberUserPage(params: MemberUserApi.UserPageReqVO) {
  const page = parsePageResult<MemberUserApi.UserRespVO>(
    await requestClient.get<PageResult<MemberUserApi.UserRespVO>>(
      '/member/user/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
  return {
    ...page,
    items: page.items.map((user) => normalizeUserBirthday(user)),
  };
}

/** 查询会员已绑定的登录凭证及密码设置状态。 */
export function getMemberUserCredentials(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.get<MemberUserApi.UserCredentialsRespVO>(
    '/member/user/credentials',
    { ...config, params: { id } },
  );
}

/** 按会话族查询会员在线设备。 */
export async function getMemberOnlineDevices(
  id: string,
  config?: NativeRequestConfig,
) {
  return parseListResult<MemberUserApi.OnlineDeviceRespVO>(
    await requestClient.get('/member/user/online-devices', {
      ...config,
      params: { id },
    }),
  );
}

/** 仅撤销选中的会员会话族。 */
export function forceLogoutMemberDevice(
  id: string,
  familyId: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete<boolean>('/member/user/online-devices', {
    ...config,
    params: { id, familyId },
  });
}

/** 获取会员用户详情。 */
export async function getMemberUser(id: string, config?: NativeRequestConfig) {
  const detail = await requestClient.get<MemberUserApi.UserRespVO | null>(
    '/member/user/get',
    {
      ...config,
      params: { id },
    },
  );
  if (!detail || detail.id !== id) {
    throw new TypeError('会员详情缺失或会员编号与请求不一致');
  }
  return normalizeUserBirthday(detail);
}

/** 按增量契约更新会员用户资料（未传字段保持原值，tagIds 不接受 null）。 */
export function updateMemberUser(
  data: MemberUserApi.UserUpdateReqVO,
  config?: NativeRequestConfig,
) {
  const id = requireNonBlankString(data.id, '会员编号');
  const payload: Record<string, unknown> = { id };
  let updatedFieldCount = 0;

  for (const [key, value] of Object.entries(data)) {
    if (key === 'id' || value === undefined) {
      continue;
    }
    if (key === 'tagIds' && value === null) {
      throw new Error(
        '会员标签不能为 null，未修改请省略字段，清空请传空数组',
      );
    }
    if (key === 'birthday') {
      payload.birthday = normalizeCalendarDate(
        value as null | string | undefined,
      );
      updatedFieldCount += 1;
      continue;
    }
    payload[key] = value;
    updatedFieldCount += 1;
  }

  if (updatedFieldCount === 0) {
    throw new Error('至少需要提供一个待更新字段');
  }

  return requestClient.put<boolean>('/member/user/update', payload, config);
}

/** 仅更新会员用户启用状态，避免携带其余档案或标签字段。 */
export function updateMemberUserStatus(
  data: MemberUserApi.UserUpdateStatusReqVO,
  config?: NativeRequestConfig,
) {
  return updateMemberUser({ id: data.id, status: data.status }, config);
}

/** 调整会员用户等级。 */
export function updateMemberUserLevel(
  data: MemberUserApi.UserUpdateLevelReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put<boolean>('/member/user/update-level', data, config);
}

function parseUpdatePointResult(value: unknown): true {
  if (value !== true) {
    throw new TypeError('积分调账接口返回值异常，无法确认已落账');
  }
  return true;
}

function parsePointAdjustmentResult(
  value: unknown,
  expected: { bizId: string; userId: string },
): MemberUserApi.UserPointAdjustmentRespVO {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new TypeError('积分调账核对响应格式不符合约定');
  }
  const body = value as Record<string, unknown>;
  if (!Object.hasOwn(body, 'settled') || typeof body.settled !== 'boolean') {
    throw new TypeError('积分调账核对响应缺少合法的 settled 状态');
  }
  if (
    !Object.hasOwn(body, 'bizId') ||
    typeof body.bizId !== 'string' ||
    body.bizId.trim().length === 0 ||
    body.bizId !== expected.bizId
  ) {
    throw new TypeError('积分调账核对响应业务键与请求不一致');
  }
  if (!body.settled) {
    const nullableFields = [
      'action',
      'createTime',
      'point',
      'recordId',
      'totalPoint',
      'userId',
    ] as const;
    for (const field of nullableFields) {
      if (!Object.hasOwn(body, field) || body[field] !== null) {
        throw new TypeError(`积分调账未落账响应字段 ${field} 必须为 null`);
      }
    }
    return {
      action: null,
      bizId: body.bizId,
      createTime: null,
      point: null,
      recordId: null,
      settled: false,
      totalPoint: null,
      userId: null,
    };
  }
  if (
    !Object.hasOwn(body, 'userId') ||
    typeof body.userId !== 'string' ||
    body.userId !== expected.userId
  ) {
    throw new TypeError('积分调账核对响应会员编号与请求不一致');
  }
  if (
    !Object.hasOwn(body, 'recordId') ||
    typeof body.recordId !== 'string' ||
    body.recordId.trim().length === 0
  ) {
    throw new TypeError('积分调账核对响应缺少有效流水编号');
  }
  if (
    !Object.hasOwn(body, 'action') ||
    typeof body.action !== 'number' ||
    !Number.isInteger(body.action)
  ) {
    throw new TypeError('积分调账核对响应缺少有效积分动作');
  }
  if (
    !Object.hasOwn(body, 'point') ||
    typeof body.point !== 'number' ||
    !Number.isInteger(body.point) ||
    body.point === 0 ||
    Math.abs(body.point) > MAX_INT32
  ) {
    throw new TypeError('积分调账核对响应变动积分无效');
  }
  if (
    !Object.hasOwn(body, 'totalPoint') ||
    typeof body.totalPoint !== 'number' ||
    !Number.isInteger(body.totalPoint) ||
    body.totalPoint < 0
  ) {
    throw new TypeError('积分调账核对响应积分余额无效');
  }
  if (
    !Object.hasOwn(body, 'createTime') ||
    typeof body.createTime !== 'string' ||
    body.createTime.trim().length === 0
  ) {
    throw new TypeError('积分调账核对响应缺少有效落账时间');
  }
  return {
    action: body.action,
    bizId: body.bizId,
    createTime: body.createTime,
    point: body.point,
    recordId: body.recordId,
    settled: true,
    totalPoint: body.totalPoint,
    userId: body.userId,
  };
}

/** 按稳定业务键调整会员用户积分。 */
export function updateMemberUserPoint(
  data: MemberUserApi.UserUpdatePointReqVO,
  config?: NativeRequestConfig,
): Promise<true> {
  const id = requireNonBlankString(data.id, '会员编号');
  const bizId = requireNonBlankString(data.bizId, '调账业务键');
  if (bizId.length > MAX_BIZ_ID_LENGTH) {
    throw new Error(`调账业务键长度不能超过 ${MAX_BIZ_ID_LENGTH} 个字符`);
  }
  if (
    !Number.isInteger(data.changePoint) ||
    data.changePoint === 0 ||
    Math.abs(data.changePoint) > MAX_INT32
  ) {
    throw new Error('变动积分必须为非零且在允许范围内的整数');
  }
  return requestClient
    .put<unknown>(
      '/member/user/update-point',
      { bizId, id, changePoint: data.changePoint },
      config,
    )
    .then(parseUpdatePointResult);
}

/** 按业务键核对管理员积分调账是否已落账。 */
export function getMemberUserPointAdjustment(
  params: MemberUserApi.UserPointAdjustmentQueryReqVO,
  config?: NativeRequestConfig,
): Promise<MemberUserApi.UserPointAdjustmentRespVO> {
  const userId = requireNonBlankString(params.userId, '会员编号');
  const bizId = requireNonBlankString(params.bizId, '调账业务键');
  if (bizId.length > MAX_BIZ_ID_LENGTH) {
    throw new Error(`调账业务键长度不能超过 ${MAX_BIZ_ID_LENGTH} 个字符`);
  }
  return requestClient
    .get<unknown>('/member/user/point-adjustment', {
      ...config,
      params: { bizId, userId },
    })
    .then((raw) => parsePointAdjustmentResult(raw, { bizId, userId }));
}

/** 分页查询会员精简列表（供通知推送等场景选择会员）。 */
export async function getSimpleMemberUserPage(
  params: MemberUserApi.UserSimplePageReqVO,
  config?: NativeRequestConfig,
) {
  return parsePageResult<MemberUserApi.UserSimpleRespVO>(
    await requestClient.get<PageResult<MemberUserApi.UserSimpleRespVO>>(
      '/member/user/simple-page',
      { ...config, params },
    ),
  );
}

/** 按编号列表批量获取会员精简信息。 */
export async function getSimpleMemberUserListByIds(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return parseListResult<MemberUserApi.UserSimpleRespVO>(
    await requestClient.get<MemberUserApi.UserSimpleRespVO[]>(
      '/member/user/simple-list-by-ids',
      { ...config, params: { ids }, paramsSerializer: 'repeat' },
    ),
  );
}
