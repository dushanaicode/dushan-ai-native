import type { NativeRequestConfig } from '#/api/response';
import type { ExportField, PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** MQ 消息定义端点（`/infra/mq`）。ID 均为雪花字符串。 */
export namespace InfraMqApi {
  export interface ConsumerDeclaration {
    key: string;
    topic: string;
    retryCount: number;
  }
  /** MQ 消息定义信息 RespVO */
  export interface MqRespVO {
    concurrency?: number;
    consumer: string;
    createTime: string;
    description?: string;
    enabled: boolean;
    id: string;
    prefetch?: number;
    retryCount: number;
    topic: string;
  }

  /** MQ 消息定义创建/修改 ReqVO */
  export interface MqSaveReqVO {
    concurrency?: number;
    consumer: string;
    description?: null | string;
    enabled?: boolean;
    id?: string;
    prefetch?: number;
    retryCount: number;
    topic: string;
  }

  /** MQ 消息定义分页查询 ReqVO */
  export interface MqPageReqVO extends PageParam {
    consumer?: string;
    createTime?: string[];
    topic?: string;
  }

  /** 导出查询 ReqVO */
  export interface MqExportReqVO extends MqPageReqVO {
    fields?: string[];
  }
}

export async function getRegisteredConsumers() {
  return parseListResult<InfraMqApi.ConsumerDeclaration>(
    await requestClient.get<InfraMqApi.ConsumerDeclaration[]>(
      '/infra/mq/consumers',
    ),
  );
}

/** 创建消息定义 */
export async function createMq(
  data: InfraMqApi.MqSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/infra/mq/create', data, config);
}

/** 更新消息定义 */
export async function updateMq(
  data: InfraMqApi.MqSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/infra/mq/update', data, config);
}

/** 删除消息定义 */
export async function deleteMq(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/infra/mq/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 获得消息定义 */
export async function getMq(id: string) {
  return requestClient.get<InfraMqApi.MqRespVO>(
    `/infra/mq/get?id=${encodeURIComponent(id)}`,
  );
}

/** 获得消息定义分页 */
export async function getMqPage(params: InfraMqApi.MqPageReqVO) {
  return parsePageResult<InfraMqApi.MqRespVO>(
    await requestClient.get<PageResult<InfraMqApi.MqRespVO>>('/infra/mq/page', {
      params,
      paramsSerializer: 'repeat',
    }),
  );
}

/** 获取消息定义可导出字段列表 */
export async function getExportMqFields() {
  return parseListResult<ExportField>(
    await requestClient.get<ExportField[]>('/infra/mq/export-fields'),
  );
}

/** 导出消息定义 */
export async function exportMq(
  params: InfraMqApi.MqExportReqVO,
  signal?: AbortSignal,
) {
  return requestClient.download('/infra/mq/export-excel', {
    params,
    paramsSerializer: 'repeat',
    ...(signal ? { signal } : {}),
  });
}
