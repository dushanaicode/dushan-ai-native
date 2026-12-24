import type { NativeRequestConfig } from '#/api/response';
import type { ExportField, PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 字典类型端点（`/system/dict/type`）。ID 均为雪花字符串。 */
export namespace SystemDictTypeApi {
  /** 字典类型信息 RespVO */
  export interface DictTypeRespVO {
    createTime: string;
    id: string;
    name: string;
    remark?: string;
    status: number;
    type: string;
  }

  /** 字典类型创建/修改 ReqVO */
  export interface DictTypeSaveReqVO {
    id?: string;
    name: string;
    remark?: null | string;
    status: number;
    type: string;
  }

  /** 字典类型分页查询 ReqVO */
  export interface DictTypePageReqVO extends PageParam {
    createTime?: string[];
    name?: string;
    status?: number;
    type?: string;
  }

  /** 导出查询 ReqVO */
  export interface DictTypeExportReqVO extends DictTypePageReqVO {
    fields?: string[];
  }

  /** 字典类型精简信息 */
  export interface DictTypeSimpleRespVO {
    id: string;
    name: string;
    type: string;
  }
}

/** 获取字典类型精简列表 */
export async function getSimpleDictTypeList() {
  return parseListResult<SystemDictTypeApi.DictTypeSimpleRespVO>(
    await requestClient.get<SystemDictTypeApi.DictTypeSimpleRespVO[]>(
      '/system/dict/type/simple-list',
    ),
  );
}

/** 查询字典类型分页 */
export async function getDictTypePage(
  params: SystemDictTypeApi.DictTypePageReqVO,
) {
  return parsePageResult<SystemDictTypeApi.DictTypeRespVO>(
    await requestClient.get<PageResult<SystemDictTypeApi.DictTypeRespVO>>(
      '/system/dict/type/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 查询字典类型详情 */
export async function getDictType(id: string) {
  return requestClient.get<SystemDictTypeApi.DictTypeRespVO>(
    `/system/dict/type/get?id=${encodeURIComponent(id)}`,
  );
}

/** 新增字典类型 */
export async function createDictType(
  data: SystemDictTypeApi.DictTypeSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/dict/type/create', data, config);
}

/** 修改字典类型 */
export async function updateDictType(
  data: SystemDictTypeApi.DictTypeSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/system/dict/type/update', data, config);
}

/** 修改字典类型状态 */
export async function updateDictTypeStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/dict/type/update-status',
    { id, status },
    config,
  );
}

/** 删除字典类型 */
export async function deleteDictType(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/system/dict/type/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除字典类型 */
export async function deleteDictTypeList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/dict/type/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 获取字典类型可导出字段列表 */
export async function getExportDictTypeFields() {
  return parseListResult<ExportField>(
    await requestClient.get<ExportField[]>('/system/dict/type/export-fields'),
  );
}

/** 导出字典类型 Excel */
export async function exportDictType(
  params: SystemDictTypeApi.DictTypeExportReqVO,
  signal?: AbortSignal,
) {
  return requestClient.download('/system/dict/type/export-excel', {
    params,
    paramsSerializer: 'repeat',
    ...(signal ? { signal } : {}),
  });
}
