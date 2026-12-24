import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';
import { UserTypeEnum } from '#/constants/enums';

/** OAuth2 客户端端点（`/system/oauth2/client`）。ID 均为雪花字符串。 */
export namespace SystemOAuth2ClientApi {
  /** OAuth2 客户端信息 RespVO */
  export interface OAuth2ClientRespVO {
    accessTokenValiditySeconds: number;
    additionalInformation?: null | string;
    authorities?: null | string[];
    authorizedGrantTypes: string[];
    autoApproveScopes?: null | string[];
    clientId: string;
    createTime: string;
    credentialRevision: number;
    description?: null | string;
    id: string;
    logo: string;
    name: string;
    redirectUris: string[];
    refreshTokenValiditySeconds: number;
    resourceIds?: null | string[];
    scopes: string[];
    status: number;
    userType: null | number;
  }

  /** OAuth2 客户端详情 RespVO（用于编辑表单回填，授权集合、主体类型与读取版本均已校验） */
  export interface OAuth2ClientDetailRespVO extends OAuth2ClientRespVO {
    additionalInformation: null | string;
    authorities: string[];
    autoApproveScopes: string[];
    credentialRevision: number;
    description: null | string;
    resourceIds: string[];
    scopes: string[];
    userType: number;
  }

  /** OAuth2 客户端创建 ReqVO */
  export interface OAuth2ClientSaveReqVO {
    accessTokenValiditySeconds: number;
    additionalInformation?: null | string;
    authorities?: string[];
    authorizedGrantTypes: string[];
    autoApproveScopes?: string[];
    clientId: string;
    description?: null | string;
    id?: string;
    logo: string;
    name: string;
    redirectUris: string[];
    refreshTokenValiditySeconds: number;
    resourceIds?: string[];
    scopes?: string[];
    secret?: string;
    status: number;
    userType?: number;
  }

  /** OAuth2 客户端整包更新 ReqVO（授权集合、绑定主体类型与读取版本全部必填） */
  export interface OAuth2ClientUpdateReqVO {
    accessTokenValiditySeconds: number;
    additionalInformation?: null | string;
    authorities: string[];
    authorizedGrantTypes: string[];
    autoApproveScopes: string[];
    clientId: string;
    credentialRevision: number;
    description?: null | string;
    id: string;
    logo: string;
    name: string;
    redirectUris: string[];
    refreshTokenValiditySeconds: number;
    resourceIds: string[];
    scopes: string[];
    secret?: string;
    status: number;
    userType: number;
  }

  /** OAuth2 客户端分页查询 ReqVO */
  export interface OAuth2ClientPageReqVO extends PageParam {
    createTime?: string[];
    name?: string;
    status?: number;
    userType?: number;
  }
}

const SNOWFLAKE_ID_PATTERN = /^[1-9][0-9]{0,18}$/;

function assertSnowflakeId(value: unknown, label: string): string {
  if (typeof value !== 'string' || !SNOWFLAKE_ID_PATTERN.test(value)) {
    throw new TypeError(`${label}必须是合法编号字符串`);
  }
  return value;
}

function assertNonEmptyString(value: unknown, label: string): string {
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new TypeError(`${label}必须是非空字符串`);
  }
  return value;
}

function assertInteger(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isInteger(value)) {
    throw new TypeError(`${label}必须是整数`);
  }
  return value;
}

function assertPositiveInteger(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value <= 0) {
    throw new TypeError(`${label}必须是正整数`);
  }
  return value;
}

function assertCredentialRevision(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new TypeError(`${label}必须是非负整数`);
  }
  return value;
}

function assertUserType(value: unknown, label: string): number {
  if (
    value !== UserTypeEnum.MEMBER &&
    value !== UserTypeEnum.ADMIN &&
    value !== UserTypeEnum.CLIENT
  ) {
    throw new TypeError(`${label}必须是合法的主体类型枚举值`);
  }
  return value;
}

function decodeStringList(value: unknown, label: string): string[] {
  if (!Array.isArray(value)) {
    throw new TypeError(`${label}必须是字符串数组`);
  }
  const result: string[] = [];
  for (const item of value) {
    if (typeof item !== 'string') {
      throw new TypeError(`${label}元素必须是字符串`);
    }
    result.push(item);
  }
  return result;
}

function decodeNullableStringList(
  record: Record<string, unknown>,
  key: string,
  label: string,
): string[] {
  if (!Object.prototype.hasOwnProperty.call(record, key)) {
    throw new TypeError(`${label}字段缺失`);
  }
  const raw = record[key];
  if (raw === null) {
    return [];
  }
  return decodeStringList(raw, label);
}

function decodeOptionalNullableText(
  value: unknown,
  label: string,
): null | string {
  if (value === undefined || value === null) {
    return null;
  }
  if (typeof value !== 'string') {
    throw new TypeError(`${label}必须是字符串或空值`);
  }
  return value;
}

function decodeOAuth2ClientDetail(
  raw: unknown,
  expectedId: string,
): SystemOAuth2ClientApi.OAuth2ClientDetailRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('OAuth2 客户端详情协议错误：响应必须是对象');
  }
  const record = raw as Record<string, unknown>;
  const id = assertSnowflakeId(record.id, 'OAuth2 客户端详情协议错误：编号');
  if (id !== expectedId) {
    throw new TypeError(
      'OAuth2 客户端详情协议错误：返回的客户端编号与请求不一致',
    );
  }
  const clientId = assertNonEmptyString(
    record.clientId,
    'OAuth2 客户端详情协议错误：客户端编号',
  );
  const name = assertNonEmptyString(
    record.name,
    'OAuth2 客户端详情协议错误：客户端名称',
  );
  const logo = assertNonEmptyString(
    record.logo,
    'OAuth2 客户端详情协议错误：客户端图标',
  );
  const status = assertInteger(
    record.status,
    'OAuth2 客户端详情协议错误：状态',
  );
  const userType = assertUserType(
    record.userType,
    'OAuth2 客户端详情协议错误：主体类型',
  );
  const credentialRevision = assertCredentialRevision(
    record.credentialRevision,
    'OAuth2 客户端详情协议错误：凭据基线版本',
  );
  const accessTokenValiditySeconds = assertPositiveInteger(
    record.accessTokenValiditySeconds,
    'OAuth2 客户端详情协议错误：访问令牌有效期',
  );
  const refreshTokenValiditySeconds = assertPositiveInteger(
    record.refreshTokenValiditySeconds,
    'OAuth2 客户端详情协议错误：刷新令牌有效期',
  );
  const redirectUris = decodeStringList(
    record.redirectUris,
    'OAuth2 客户端详情协议错误：重定向地址集合',
  );
  const authorizedGrantTypes = decodeStringList(
    record.authorizedGrantTypes,
    'OAuth2 客户端详情协议错误：授权类型集合',
  );
  const scopes = decodeStringList(
    record.scopes,
    'OAuth2 客户端详情协议错误：授权范围集合',
  );
  const autoApproveScopes = decodeNullableStringList(
    record,
    'autoApproveScopes',
    'OAuth2 客户端详情协议错误：自动授权范围集合',
  );
  const authorities = decodeNullableStringList(
    record,
    'authorities',
    'OAuth2 客户端详情协议错误：权限集合',
  );
  const resourceIds = decodeNullableStringList(
    record,
    'resourceIds',
    'OAuth2 客户端详情协议错误：资源编号集合',
  );
  const description = decodeOptionalNullableText(
    record.description,
    'OAuth2 客户端详情协议错误：客户端描述',
  );
  const additionalInformation = decodeOptionalNullableText(
    record.additionalInformation,
    'OAuth2 客户端详情协议错误：附加信息',
  );
  const createTime = assertNonEmptyString(
    record.createTime,
    'OAuth2 客户端详情协议错误：创建时间',
  );

  return {
    accessTokenValiditySeconds,
    additionalInformation,
    authorities,
    authorizedGrantTypes,
    autoApproveScopes,
    clientId,
    createTime,
    credentialRevision,
    description,
    id,
    logo,
    name,
    redirectUris,
    refreshTokenValiditySeconds,
    resourceIds,
    scopes,
    status,
    userType,
  };
}

/** 创建 OAuth2 客户端 */
export async function createOAuth2Client(
  data: SystemOAuth2ClientApi.OAuth2ClientSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/oauth2/client/create', data, config);
}

/** 整包更新 OAuth2 客户端（必须携带全部授权集合、绑定主体类型及读取版本） */
export async function updateOAuth2Client(
  data: SystemOAuth2ClientApi.OAuth2ClientUpdateReqVO,
  config?: NativeRequestConfig,
) {
  const id = assertSnowflakeId(data.id, '更新 OAuth2 客户端：编号');
  const clientId = assertNonEmptyString(
    data.clientId,
    '更新 OAuth2 客户端：客户端编号',
  );
  const name = assertNonEmptyString(
    data.name,
    '更新 OAuth2 客户端：客户端名称',
  );
  const logo = assertNonEmptyString(
    data.logo,
    '更新 OAuth2 客户端：客户端图标',
  );
  const status = assertInteger(data.status, '更新 OAuth2 客户端：状态');
  const userType = assertUserType(
    data.userType,
    '更新 OAuth2 客户端：主体类型',
  );
  const credentialRevision = assertCredentialRevision(
    data.credentialRevision,
    '更新 OAuth2 客户端：凭据基线版本',
  );
  const accessTokenValiditySeconds = assertPositiveInteger(
    data.accessTokenValiditySeconds,
    '更新 OAuth2 客户端：访问令牌有效期',
  );
  const refreshTokenValiditySeconds = assertPositiveInteger(
    data.refreshTokenValiditySeconds,
    '更新 OAuth2 客户端：刷新令牌有效期',
  );
  const redirectUris = decodeStringList(
    data.redirectUris,
    '更新 OAuth2 客户端：重定向地址集合',
  );
  const authorizedGrantTypes = decodeStringList(
    data.authorizedGrantTypes,
    '更新 OAuth2 客户端：授权类型集合',
  );
  const scopes = decodeStringList(
    data.scopes,
    '更新 OAuth2 客户端：授权范围集合',
  );
  const autoApproveScopes = decodeStringList(
    data.autoApproveScopes,
    '更新 OAuth2 客户端：自动授权范围集合',
  );
  const authorities = decodeStringList(
    data.authorities,
    '更新 OAuth2 客户端：权限集合',
  );
  const resourceIds = decodeStringList(
    data.resourceIds,
    '更新 OAuth2 客户端：资源编号集合',
  );
  const description = decodeOptionalNullableText(
    data.description,
    '更新 OAuth2 客户端：客户端描述',
  );
  const additionalInformation = decodeOptionalNullableText(
    data.additionalInformation,
    '更新 OAuth2 客户端：附加信息',
  );

  const payload: SystemOAuth2ClientApi.OAuth2ClientUpdateReqVO = {
    accessTokenValiditySeconds,
    additionalInformation,
    authorities,
    authorizedGrantTypes,
    autoApproveScopes,
    clientId,
    credentialRevision,
    description,
    id,
    logo,
    name,
    redirectUris,
    refreshTokenValiditySeconds,
    resourceIds,
    scopes,
    status,
    userType,
  };
  if (data.secret !== undefined) {
    payload.secret = assertNonEmptyString(
      data.secret,
      '更新 OAuth2 客户端：客户端密钥',
    );
  }
  return requestClient.put('/system/oauth2/client/update', payload, config);
}

/** 修改 OAuth2 客户端状态 */
export async function updateOAuth2ClientStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/oauth2/client/update-status',
    {
      id,
      status,
    },
    config,
  );
}

/** 删除 OAuth2 客户端 */
export async function deleteOAuth2Client(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete(
    `/system/oauth2/client/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除 OAuth2 客户端 */
export async function deleteOAuth2ClientList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/oauth2/client/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 获得 OAuth2 客户端及凭据基线版本 */
export async function getOAuth2Client(
  id: string,
): Promise<SystemOAuth2ClientApi.OAuth2ClientDetailRespVO> {
  const validId = assertSnowflakeId(id, '查询 OAuth2 客户端：编号');
  const raw = await requestClient.get<unknown>(
    `/system/oauth2/client/get?id=${encodeURIComponent(validId)}`,
  );
  return decodeOAuth2ClientDetail(raw, validId);
}

/** 获得 OAuth2 客户端分页 */
export async function getOAuth2ClientPage(
  params: SystemOAuth2ClientApi.OAuth2ClientPageReqVO,
) {
  return parsePageResult<SystemOAuth2ClientApi.OAuth2ClientRespVO>(
    await requestClient.get<
      PageResult<SystemOAuth2ClientApi.OAuth2ClientRespVO>
    >('/system/oauth2/client/page', { params, paramsSerializer: 'repeat' }),
  );
}
