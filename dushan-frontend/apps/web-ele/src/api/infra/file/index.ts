import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 文件端点（`/infra/file`）。ID 均为雪花字符串。 */
export namespace InfraFileApi {
  export type FileVisibility = 'private' | 'public';
  export type FileUploadUsage =
    | 'avatar'
    | 'form-file'
    | 'form-image'
    | 'logo'
    | 'public-image';

  /** 文件信息 RespVO */
  export interface FileRespVO {
    configId: string;
    createTime: string;
    id: string;
    name: string;
    path: string;
    size: number;
    type?: string;
    url: string;
    visibility: FileVisibility;
  }

  /** 文件分页查询 ReqVO */
  export interface FilePageReqVO extends PageParam {
    configId?: string;
    createTime?: string[];
    path?: string;
    type?: string;
  }

  /** 文件/目录对象信息 */
  export interface FileObjectVO {
    isDirectory?: boolean;
    key: string;
    lastModified?: string;
    name: string;
    size?: number;
    type?: string;
    url?: string;
    visibility?: FileVisibility;
  }

  /** 列举对象响应 VO */
  export interface FileListObjectsRespVO {
    currentPrefix: string;
    isTruncated: boolean;
    nextMarker: string;
    objects: FileObjectVO[];
  }

  /** 新建目录 ReqVO */
  export interface FileCreateDirectoryReqVO {
    configId: string;
    directoryPath: string;
  }

  /** 重命名 ReqVO */
  export interface FileRenameReqVO {
    configId: string;
    newName: string;
    oldKey: string;
  }

  /** 搜索 ReqVO */
  export interface FileSearchReqVO extends PageParam {
    configId: string;
    keyword?: string;
    prefix?: string;
    searchMode?: 'fuzzy' | 'prefix';
  }
}

/** 上传文件（后端中转） */
export async function uploadFile(
  file: File,
  visibility: InfraFileApi.FileVisibility,
  directory: string | undefined,
  configId: string | undefined,
  config: NativeRequestConfig,
) {
  return requestClient.upload<string>(
    '/infra/file/upload',
    {
      configId,
      directory,
      file,
      visibility,
    },
    config,
  );
}

/** 按用途上传业务文件，目录和可见性由服务端决定。 */
export async function uploadBusinessFile(
  file: File,
  usage: InfraFileApi.FileUploadUsage,
  signal: AbortSignal,
  config: NativeRequestConfig,
) {
  return requestClient.upload<string>(
    '/infra/file/business-upload',
    { file, usage },
    { ...config, signal },
  );
}

/** 获得文件分页 */
export async function getFilePage(params: InfraFileApi.FilePageReqVO) {
  return parsePageResult<InfraFileApi.FileRespVO>(
    await requestClient.get<PageResult<InfraFileApi.FileRespVO>>(
      '/infra/file/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

export function parseListObjectsResult(
  payload: unknown,
): InfraFileApi.FileListObjectsRespVO {
  if (
    typeof payload !== 'object' ||
    payload === null ||
    Array.isArray(payload)
  ) {
    throw new TypeError('目录对象清单响应格式无效');
  }
  const record = payload as Record<string, unknown>;
  const objects = parseListResult<InfraFileApi.FileObjectVO>(record.objects);
  if (typeof record.isTruncated !== 'boolean') {
    throw new TypeError('目录对象清单缺少有效截断标记 isTruncated');
  }
  if (typeof record.nextMarker !== 'string') {
    throw new TypeError('目录对象清单缺少有效续页游标 nextMarker');
  }
  if (typeof record.currentPrefix !== 'string') {
    throw new TypeError('目录对象清单缺少有效当前前缀 currentPrefix');
  }
  if (record.isTruncated && record.nextMarker.trim().length === 0) {
    throw new TypeError('目录对象清单已截断但缺少续页游标');
  }
  return {
    currentPrefix: record.currentPrefix,
    isTruncated: record.isTruncated,
    nextMarker: record.nextMarker,
    objects,
  };
}

/** 列举目录内容 */
export async function listObjects(
  params: {
    configId: string;
    delimiter?: string;
    marker?: string;
    maxKeys?: number;
    prefix?: string;
  },
  options?: NativeRequestConfig,
) {
  return parseListObjectsResult(
    await requestClient.get<InfraFileApi.FileListObjectsRespVO>(
      '/infra/file/list-objects',
      { ...options, params },
    ),
  );
}

/** 新建文件夹 */
export async function createDirectory(
  data: InfraFileApi.FileCreateDirectoryReqVO,
  config: NativeRequestConfig,
) {
  return requestClient.post('/infra/file/create-directory', data, config);
}

/** 搜索文件 */
export async function searchFiles(
  params: InfraFileApi.FileSearchReqVO,
  options?: NativeRequestConfig,
) {
  return parsePageResult<InfraFileApi.FileRespVO>(
    await requestClient.get<PageResult<InfraFileApi.FileRespVO>>(
      '/infra/file/search',
      { ...options, params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 删除文件 */
export async function deleteFile(id: string) {
  return requestClient.delete(
    `/infra/file/delete?id=${encodeURIComponent(id)}`,
  );
}

/** 批量删除文件 */
export async function deleteFileList(ids: string[]) {
  return requestClient.delete('/infra/file/delete-list', {
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 通过存储 key 删除文件或文件夹 */
export async function deleteByKey(
  configId: string,
  key: string,
  config: NativeRequestConfig,
) {
  return requestClient.delete('/infra/file/delete-by-key', {
    ...config,
    params: { configId, key },
  });
}

/** 批量通过存储 key 删除文件 */
export async function deleteByKeys(
  configId: string,
  keys: string[],
  config: NativeRequestConfig,
) {
  return requestClient.delete('/infra/file/delete-by-keys', {
    ...config,
    params: { configId, keys },
    paramsSerializer: 'repeat',
  });
}

/** 重命名文件或目录 */
export async function renameFile(
  data: InfraFileApi.FileRenameReqVO,
  config: NativeRequestConfig,
) {
  return requestClient.post('/infra/file/rename', data, config);
}
