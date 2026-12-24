import type { NativeRequestConfig } from '#/api/response';
import type { ExportField, PageParam, PageResult } from '#/api/types';

import { BusinessError } from '#/api/business-error';
import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 用户端点（`/system/user`）。ID 均为雪花字符串。 */
export namespace SystemUserApi {
  /** 用户信息 RespVO */
  export interface UserRespVO {
    avatar?: string;
    createTime: string;
    deptId?: string;
    deptName?: string;
    email?: string;
    id: string;
    loginDate?: string;
    loginIp?: string;
    mobile?: string;
    nickname: string;
    postIds?: string[];
    remark?: string;
    sex?: number;
    status: number;
    username: string;
  }

  /** 用户公共请求字段 */
  export interface UserBaseReqVO {
    avatar?: null | string;
    deptId?: null | string;
    email?: null | string;
    mobile?: null | string;
    nickname: string;
    postIds?: string[];
    remark?: null | string;
    sex?: null | number;
    username: string;
  }

  /** 新增用户 ReqVO（禁止传主键，密码必填） */
  export interface UserCreateReqVO extends UserBaseReqVO {
    id?: never;
    password: string;
  }

  /** 修改用户 ReqVO（主键必填，禁止传密码） */
  export interface UserUpdateReqVO extends UserBaseReqVO {
    id: string;
    password?: never;
  }

  /** 用户分页查询 ReqVO */
  export interface UserPageReqVO extends PageParam {
    createTime?: string[];
    deptId?: string;
    mobile?: string;
    roleId?: string;
    status?: number;
    username?: string;
  }

  /** 导出查询 ReqVO */
  export interface UserExportReqVO extends UserPageReqVO {
    fields?: string[];
  }

  /** 用户精简信息 */
  export interface UserSimpleRespVO {
    deptId?: string;
    deptName?: string;
    id: string;
    nickname: string;
  }

  /** 用户导入 RespVO */
  export interface UserImportRespVO {
    createUsernames: string[];
    failureUsernames: Record<string, string>;
    updateUsernames: string[];
  }
}

/** 查询用户分页 */
export async function getUserPage(params: SystemUserApi.UserPageReqVO) {
  return parsePageResult<SystemUserApi.UserRespVO>(
    await requestClient.get<PageResult<SystemUserApi.UserRespVO>>(
      '/system/user/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取用户精简列表（开启状态，下拉选项用） */
export async function getSimpleUserList() {
  return parseListResult<SystemUserApi.UserSimpleRespVO>(
    await requestClient.get<SystemUserApi.UserSimpleRespVO[]>(
      '/system/user/simple-list',
    ),
  );
}

/** 查询用户详情 */
export async function getUser(id: string) {
  const trimmedId = id.trim();
  if (!trimmedId) {
    throw new Error('缺少用户编号，无法加载用户详情');
  }
  const url = `/system/user/get?id=${encodeURIComponent(trimmedId)}`;
  const detail = await requestClient.get<null | SystemUserApi.UserRespVO>(url);
  if (detail === null) {
    throw new BusinessError(
      {
        code: 1_002_003_003,
        data: null,
        error: null,
        message: '用户不存在或无权访问',
      },
      { url },
    );
  }
  if (
    typeof detail !== 'object' ||
    typeof detail.id !== 'string' ||
    detail.id.trim().length === 0
  ) {
    throw new Error('用户详情响应格式无效');
  }
  return detail;
}

/** 新增用户 */
export async function createUser(
  data: SystemUserApi.UserCreateReqVO,
  config?: NativeRequestConfig,
) {
  if ('id' in data && data.id !== undefined) {
    throw new Error('新增用户禁止传入主键编号');
  }
  if (typeof data.password !== 'string' || data.password.length === 0) {
    throw new Error('新增用户必须提供密码');
  }
  return requestClient.post('/system/user/create', data, config);
}

/** 修改用户 */
export async function updateUser(
  data: SystemUserApi.UserUpdateReqVO,
  config?: NativeRequestConfig,
) {
  if (typeof data.id !== 'string' || data.id.trim().length === 0) {
    throw new Error('修改用户必须提供有效用户编号');
  }
  if ('password' in data) {
    throw new Error('修改用户接口禁止提交密码字段');
  }
  return requestClient.put('/system/user/update', data, config);
}

/** 删除用户 */
export async function deleteUser(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/system/user/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除用户 */
export async function deleteUserList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/user/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 重置用户密码 */
export async function updateUserPassword(
  id: string,
  password: string,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/user/update-password',
    { id, password },
    config,
  );
}

/** 修改用户状态 */
export async function updateUserStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/user/update-status',
    { id, status },
    config,
  );
}

/** 获取用户可导出字段列表 */
export async function getExportUserFields() {
  return parseListResult<ExportField>(
    await requestClient.get<ExportField[]>('/system/user/export-fields'),
  );
}

/** 导出用户 Excel */
export async function exportUser(
  params: SystemUserApi.UserExportReqVO,
  signal?: AbortSignal,
) {
  return requestClient.download('/system/user/export-excel', {
    params,
    paramsSerializer: 'repeat',
    ...(signal ? { signal } : {}),
  });
}

/** 获得导入用户模板 */
export async function importUserTemplate() {
  return requestClient.download('/system/user/get-import-template');
}

/** 导入用户（multipart：file + updateSupport） */
export async function importUser(
  file: File,
  updateSupport: boolean,
  config?: NativeRequestConfig,
) {
  return requestClient.upload<SystemUserApi.UserImportRespVO>(
    '/system/user/import',
    { file, updateSupport: String(updateSupport) },
    config,
  );
}
