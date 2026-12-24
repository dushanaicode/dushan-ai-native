import type { NativeRequestConfig } from '#/api/response';
import type { ExportField, PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 配置类型端点（`/infra/config/type`）。ID 均为雪花字符串。 */
export namespace InfraConfigTypeApi {
  /** 配置类型信息 RespVO */
  export interface ConfigTypeRespVO {
    code: string;
    createTime: string;
    id?: string;
    module: string;
    name: string;
    remark?: string;
    status: number;
  }

  /** 配置类型创建/修改 ReqVO */
  export interface ConfigTypeSaveReqVO {
    code: string;
    id?: string;
    module?: string;
    name: string;
    remark?: null | string;
    status: number;
  }

  /** 配置类型分页查询 ReqVO */
  export interface ConfigTypePageReqVO extends PageParam {
    code?: string;
    createTime?: string[];
    module?: string;
    name?: string;
    status?: number;
  }

  /** 导出查询 ReqVO */
  export interface ConfigTypeExportReqVO extends ConfigTypePageReqVO {
    fields?: string[];
  }

  /** 配置类型精简信息 */
  export interface ConfigTypeSimpleRespVO {
    code: string;
    id?: string;
    module: string;
    name: string;
  }
}

/** 创建配置类型 */
export async function createConfigType(
  data: InfraConfigTypeApi.ConfigTypeSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/infra/config/type/create', data, config);
}

/** 修改配置类型 */
export async function updateConfigType(
  data: InfraConfigTypeApi.ConfigTypeSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/infra/config/type/update', data, config);
}

/** 修改配置类型状态 */
export async function updateConfigTypeStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/infra/config/type/update-status',
    {
      id,
      status,
    },
    config,
  );
}

/** 删除配置类型 */
export async function deleteConfigType(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete(
    `/infra/config/type/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除配置类型 */
export async function deleteConfigTypeList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/infra/config/type/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 获得配置类型分页列表 */
export async function getConfigTypePage(
  params: InfraConfigTypeApi.ConfigTypePageReqVO,
) {
  return parsePageResult<InfraConfigTypeApi.ConfigTypeRespVO>(
    await requestClient.get<PageResult<InfraConfigTypeApi.ConfigTypeRespVO>>(
      '/infra/config/type/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 查询配置类型详细 */
export async function getConfigType(id: string) {
  return requestClient.get<InfraConfigTypeApi.ConfigTypeRespVO>(
    `/infra/config/type/get?id=${encodeURIComponent(id)}`,
  );
}

/** 获得全部配置类型精简列表 */
export async function getSimpleConfigTypeList(module?: string) {
  return parseListResult<InfraConfigTypeApi.ConfigTypeSimpleRespVO>(
    await requestClient.get<InfraConfigTypeApi.ConfigTypeSimpleRespVO[]>(
      '/infra/config/type/simple-list',
      { params: module === undefined ? {} : { module } },
    ),
  );
}

/** 获取配置类型可导出字段列表 */
export async function getExportConfigTypeFields() {
  return requestClient.get<ExportField[]>('/infra/config/type/export-fields');
}

/** 导出配置类型 Excel */
export async function exportConfigType(
  params: InfraConfigTypeApi.ConfigTypeExportReqVO,
  signal?: AbortSignal,
) {
  return requestClient.download('/infra/config/type/export-excel', {
    params,
    paramsSerializer: 'repeat',
    ...(signal ? { signal } : {}),
  });
}
