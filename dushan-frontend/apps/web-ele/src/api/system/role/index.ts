import type { NativeRequestConfig } from '#/api/response';
import type { ExportField, PageParam, PageResult } from '#/api/types';
import type { SessionSnapshot } from '#/services/session/coordinator';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 角色端点（`/system/permission/role`）与权限分配端点（`/system/permission`）。ID 均为雪花字符串。 */
export namespace SystemRoleApi {
  /** 角色信息 RespVO */
  export interface RoleRespVO {
    builtin: number;
    code: string;
    createTime: string;
    dataScope: number;
    dataScopeDeptIds?: string[];
    id: string;
    name: string;
    remark?: string;
    sort: number;
    status: number;
  }

  /** 角色创建/更新 ReqVO（不含 status，状态走 update-status） */
  export interface RoleSaveReqVO {
    code: string;
    id?: string;
    name: string;
    remark?: null | string;
    sort: number;
  }

  /** 角色分页查询 ReqVO */
  export interface RolePageReqVO extends PageParam {
    code?: string;
    createTime?: string[];
    name?: string;
    status?: number;
  }

  /** 导出查询 ReqVO */
  export interface RoleExportReqVO extends RolePageReqVO {
    fields?: string[];
  }

  /** 角色详情及授权基线 RespVO */
  export interface RoleDetailRespVO extends RoleRespVO {
    authorizationRevision: number;
  }

  /** 角色菜单授权基线 RespVO */
  export interface RoleMenuAssignmentRespVO {
    authorizationRevision: number;
    menuIds: string[];
    roleId: string;
  }

  /** 用户角色授权基线 RespVO */
  export interface UserRoleAssignmentRespVO {
    authorizationRevision: number;
    roleIds: string[];
    userId: string;
  }

  /** 角色精简信息 */
  export interface RoleSimpleRespVO {
    id: string;
    name: string;
  }
}

const SNOWFLAKE_ID_PATTERN = /^[1-9][0-9]{0,18}$/;

function assertSnowflakeId(value: unknown, label: string): string {
  if (typeof value !== 'string' || !SNOWFLAKE_ID_PATTERN.test(value)) {
    throw new TypeError(`${label}必须是合法编号字符串`);
  }
  return value;
}

function assertAuthorizationRevision(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new TypeError(`${label}必须是非负整数`);
  }
  return value;
}

function decodeIdList(value: unknown, label: string): string[] {
  if (!Array.isArray(value)) {
    throw new TypeError(`${label}必须是编号数组`);
  }
  return value.map((item) => assertSnowflakeId(item, `${label}元素`));
}

function decodeSimpleRole(item: unknown): SystemRoleApi.RoleSimpleRespVO {
  if (typeof item !== 'object' || item === null || Array.isArray(item)) {
    throw new TypeError('角色精简列表协议错误：角色项必须是对象');
  }
  const record = item as Record<string, unknown>;
  const id = assertSnowflakeId(record.id, '角色精简列表协议错误：角色编号');
  if (typeof record.name !== 'string' || record.name.length === 0) {
    throw new TypeError('角色精简列表协议错误：缺少合法角色名称');
  }
  return { id, name: record.name };
}

function decodeRoleDetail(
  raw: unknown,
  expectedId: string,
): SystemRoleApi.RoleDetailRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('角色详情协议错误：响应必须是对象');
  }
  const record = raw as Record<string, unknown>;
  const id = assertSnowflakeId(record.id, '角色详情协议错误：角色编号');
  if (id !== expectedId) {
    throw new TypeError('角色详情协议错误：返回的角色编号与请求不一致');
  }
  if (typeof record.name !== 'string' || typeof record.code !== 'string') {
    throw new TypeError('角色详情协议错误：缺少角色名称或标识');
  }
  if (typeof record.sort !== 'number' || !Number.isInteger(record.sort)) {
    throw new TypeError('角色详情协议错误：缺少合法显示顺序');
  }
  if (
    typeof record.dataScope !== 'number' ||
    !Number.isInteger(record.dataScope)
  ) {
    throw new TypeError('角色详情协议错误：缺少合法数据范围');
  }
  const authorizationRevision = assertAuthorizationRevision(
    record.authorizationRevision,
    '角色详情协议错误：授权基线版本',
  );
  if (
    record.dataScopeDeptIds !== undefined &&
    record.dataScopeDeptIds !== null
  ) {
    decodeIdList(record.dataScopeDeptIds, '角色详情协议错误：自定义部门集合');
  }
  return {
    ...(record as unknown as SystemRoleApi.RoleRespVO),
    authorizationRevision,
    id,
  };
}

function decodeRoleMenuAssignment(
  raw: unknown,
  expectedRoleId: string,
): SystemRoleApi.RoleMenuAssignmentRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('角色菜单授权基线协议错误：响应必须是对象');
  }
  const record = raw as Record<string, unknown>;
  const roleId = assertSnowflakeId(
    record.roleId,
    '角色菜单授权基线协议错误：角色编号',
  );
  if (roleId !== expectedRoleId) {
    throw new TypeError('角色菜单授权基线协议错误：返回的角色编号与请求不一致');
  }
  const menuIds = decodeIdList(
    record.menuIds,
    '角色菜单授权基线协议错误：菜单集合',
  );
  const authorizationRevision = assertAuthorizationRevision(
    record.authorizationRevision,
    '角色菜单授权基线协议错误：授权基线版本',
  );
  return { authorizationRevision, menuIds, roleId };
}

function decodeUserRoleAssignment(
  raw: unknown,
  expectedUserId: string,
): SystemRoleApi.UserRoleAssignmentRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('用户角色授权基线协议错误：响应必须是对象');
  }
  const record = raw as Record<string, unknown>;
  const userId = assertSnowflakeId(
    record.userId,
    '用户角色授权基线协议错误：用户编号',
  );
  if (userId !== expectedUserId) {
    throw new TypeError('用户角色授权基线协议错误：返回的用户编号与请求不一致');
  }
  const roleIds = decodeIdList(
    record.roleIds,
    '用户角色授权基线协议错误：角色集合',
  );
  const authorizationRevision = assertAuthorizationRevision(
    record.authorizationRevision,
    '用户角色授权基线协议错误：授权基线版本',
  );
  return { authorizationRevision, roleIds, userId };
}

/** 查询角色分页 */
export async function getRolePage(params: SystemRoleApi.RolePageReqVO) {
  return parsePageResult<SystemRoleApi.RoleRespVO>(
    await requestClient.get<PageResult<SystemRoleApi.RoleRespVO>>(
      '/system/permission/role/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取角色精简列表 */
export async function getSimpleRoleList(): Promise<
  SystemRoleApi.RoleSimpleRespVO[]
> {
  const raw = await requestClient.get<unknown>(
    '/system/permission/role/simple-list',
  );
  if (!Array.isArray(raw)) {
    throw new TypeError('角色精简列表协议错误：响应必须是数组');
  }
  return raw.map((item) => decodeSimpleRole(item));
}

/** 查询角色详情及授权基线 */
export async function getRole(
  id: string,
): Promise<SystemRoleApi.RoleDetailRespVO> {
  const raw = await requestClient.get<unknown>(
    `/system/permission/role/get?id=${encodeURIComponent(id)}`,
  );
  return decodeRoleDetail(raw, id);
}

/** 新增角色 */
export async function createRole(
  data: SystemRoleApi.RoleSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/permission/role/create', data, config);
}

/** 修改角色 */
export async function updateRole(
  data: SystemRoleApi.RoleSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/system/permission/role/update', data, config);
}

/** 修改角色状态 */
export async function updateRoleStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/permission/role/update-status',
    {
      id,
      status,
    },
    config,
  );
}

/** 删除角色 */
export async function deleteRole(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/system/permission/role/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除角色 */
export async function deleteRoleList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/permission/role/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 获取角色可导出字段列表 */
export async function getExportRoleFields() {
  return parseListResult<ExportField>(
    await requestClient.get<ExportField[]>(
      '/system/permission/role/export-fields',
    ),
  );
}

/** 导出角色 Excel */
export async function exportRole(
  params: SystemRoleApi.RoleExportReqVO,
  signal?: AbortSignal,
) {
  return requestClient.download('/system/permission/role/export-excel', {
    params,
    paramsSerializer: 'repeat',
    ...(signal ? { signal } : {}),
  });
}

/** 获得角色已存储的真实菜单编号与授权基线版本 */
export async function getRoleMenuList(
  roleId: string,
): Promise<SystemRoleApi.RoleMenuAssignmentRespVO> {
  const raw = await requestClient.get<unknown>(
    '/system/permission/list-role-menus',
    { params: { roleId } },
  );
  return decodeRoleMenuAssignment(raw, roleId);
}

/** 获得多个角色拥有的菜单编号 */
export async function getRoleMenuListByIds(roleIds: string[]) {
  const raw = await requestClient.get<unknown>(
    '/system/permission/list-role-menus-by-ids',
    { params: { roleIds }, paramsSerializer: 'repeat' },
  );
  return decodeIdList(raw, '多角色菜单查询协议错误：菜单集合');
}

/** 赋予角色菜单 */
export async function assignRoleMenu(
  roleId: string,
  menuIds: string[],
  authorizationRevision: number,
  session?: SessionSnapshot,
) {
  const validRoleId = assertSnowflakeId(roleId, '分配角色菜单：角色编号');
  const validMenuIds = decodeIdList(menuIds, '分配角色菜单：菜单集合');
  const validRevision = assertAuthorizationRevision(
    authorizationRevision,
    '分配角色菜单：授权基线版本',
  );
  const payload = {
    authorizationRevision: validRevision,
    menuIds: validMenuIds,
    roleId: validRoleId,
  };
  if (session !== undefined) {
    const config: NativeRequestConfig = { __session: session };
    return requestClient.post(
      '/system/permission/assign-role-menu',
      payload,
      config,
    );
  }
  return requestClient.post('/system/permission/assign-role-menu', payload);
}

/** 赋予角色数据权限 */
export async function assignRoleDataScope(
  roleId: string,
  dataScope: number,
  authorizationRevision: number,
  dataScopeDeptIds?: string[],
  config?: NativeRequestConfig,
) {
  const validRoleId = assertSnowflakeId(roleId, '分配角色数据权限：角色编号');
  const validRevision = assertAuthorizationRevision(
    authorizationRevision,
    '分配角色数据权限：授权基线版本',
  );
  const payload: {
    authorizationRevision: number;
    dataScope: number;
    dataScopeDeptIds?: string[];
    roleId: string;
  } = {
    authorizationRevision: validRevision,
    dataScope,
    roleId: validRoleId,
  };
  if (dataScopeDeptIds !== undefined) {
    payload.dataScopeDeptIds = decodeIdList(
      dataScopeDeptIds,
      '分配角色数据权限：部门集合',
    );
  }
  return requestClient.post(
    '/system/permission/assign-role-data-scope',
    payload,
    config,
  );
}

/** 获得管理员已存储的真实角色编号与授权基线版本 */
export async function getUserRoleList(
  userId: string,
): Promise<SystemRoleApi.UserRoleAssignmentRespVO> {
  const raw = await requestClient.get<unknown>(
    '/system/permission/list-user-roles',
    { params: { userId } },
  );
  return decodeUserRoleAssignment(raw, userId);
}

/** 赋予用户角色 */
export async function assignUserRole(
  userId: string,
  roleIds: string[],
  authorizationRevision: number,
  config?: NativeRequestConfig,
) {
  const validUserId = assertSnowflakeId(userId, '分配用户角色：用户编号');
  const validRoleIds = decodeIdList(roleIds, '分配用户角色：角色集合');
  const validRevision = assertAuthorizationRevision(
    authorizationRevision,
    '分配用户角色：授权基线版本',
  );
  return requestClient.post(
    '/system/permission/assign-user-role',
    {
      authorizationRevision: validRevision,
      roleIds: validRoleIds,
      userId: validUserId,
    },
    config,
  );
}
