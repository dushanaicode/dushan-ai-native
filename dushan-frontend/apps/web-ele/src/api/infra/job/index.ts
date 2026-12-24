import type { NativeRequestConfig } from '#/api/response';
import type { ExportField, PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 定时任务端点（`/infra/job`）。ID 均为雪花字符串。 */
export namespace InfraJobApi {
  /** 定时任务信息 RespVO */
  export interface JobRespVO {
    createTime: string;
    cronExpression: string;
    handlerName: string;
    handlerParam?: string;
    id: string;
    monitorTimeout?: number;
    name: string;
    retryCount: number;
    retryInterval: number;
    status: number;
  }

  /** 定时任务创建/修改 ReqVO */
  export interface JobSaveReqVO {
    cronExpression: string;
    handlerName: string;
    handlerParam?: null | string;
    id?: string;
    monitorTimeout?: null | number;
    name: string;
    retryCount: number;
    retryInterval: number;
  }

  /** 定时任务分页查询 ReqVO */
  export interface JobPageReqVO extends PageParam {
    createTime?: string[];
    handlerName?: string;
    name?: string;
    status?: number;
  }

  /** 导出查询 ReqVO */
  export interface JobExportReqVO extends JobPageReqVO {
    fields?: string[];
  }
}

/** 创建定时任务 */
export async function createJob(
  data: InfraJobApi.JobSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/infra/job/create', data, config);
}

/** 更新定时任务 */
export async function updateJob(
  data: InfraJobApi.JobSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/infra/job/update', data, config);
}

/** 更新定时任务的状态 */
export async function updateJobStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/infra/job/update-status', null, {
    ...config,
    params: { id, status },
  });
}

/** 删除定时任务 */
export async function deleteJob(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/infra/job/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除定时任务 */
export async function deleteJobList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/infra/job/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 触发定时任务 */
export async function triggerJob(id: string, config?: NativeRequestConfig) {
  return requestClient.put('/infra/job/trigger', null, {
    ...config,
    params: { id },
  });
}

/** 同步定时任务 */
export async function syncJob(config?: NativeRequestConfig) {
  return requestClient.post('/infra/job/sync', undefined, config);
}

/** 获得定时任务 */
export async function getJob(id: string) {
  return requestClient.get<InfraJobApi.JobRespVO>(
    `/infra/job/get?id=${encodeURIComponent(id)}`,
  );
}

/** 获得定时任务分页 */
export async function getJobPage(params: InfraJobApi.JobPageReqVO) {
  return parsePageResult<InfraJobApi.JobRespVO>(
    await requestClient.get<PageResult<InfraJobApi.JobRespVO>>(
      '/infra/job/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获取定时任务可导出字段列表 */
export async function getExportJobFields() {
  return parseListResult<ExportField>(
    await requestClient.get<ExportField[]>('/infra/job/export-fields'),
  );
}

/** 导出定时任务 Excel */
export async function exportJob(
  params: InfraJobApi.JobExportReqVO,
  signal?: AbortSignal,
) {
  return requestClient.download('/infra/job/export-excel', {
    params,
    paramsSerializer: 'repeat',
    ...(signal ? { signal } : {}),
  });
}

/** 获得定时任务的下 n 次执行时间 */
export async function getJobNextTimes(id: string, count = 5) {
  const list = parseListResult<unknown>(
    await requestClient.get<string[]>('/infra/job/get_next_times', {
      params: { count, id },
    }),
  );
  return list.map((item) => {
    if (
      typeof item !== 'string' ||
      item.trim().length === 0 ||
      Number.isNaN(Date.parse(item))
    ) {
      throw new Error(`定时任务后续执行时间包含非法日期：${String(item)}`);
    }
    return item;
  });
}
