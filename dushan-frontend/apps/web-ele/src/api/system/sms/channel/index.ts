import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 短信渠道端点（`/system/sms/channel`）。ID 均为雪花字符串。 */
export namespace SystemSmsChannelApi {
  /** 短信渠道信息 RespVO */
  export interface SmsChannelRespVO {
    callbackUrl?: string;
    code: string;
    createTime: string;
    id: string;
    remark?: string;
    signature: string;
    status: number;
  }

  /** 短信渠道创建/修改 ReqVO */
  export interface SmsChannelSaveReqVO {
    apiKey?: string;
    apiSecret?: string;
    callbackUrl?: null | string;
    code: string;
    id?: string;
    remark?: null | string;
    signature: string;
    status: number;
  }

  /** 短信渠道分页查询 ReqVO */
  export interface SmsChannelPageReqVO extends PageParam {
    code?: string;
    createTime?: string[];
    signature?: string;
    status?: number;
  }

  /** 短信渠道精简信息 */
  export interface SmsChannelSimpleRespVO {
    code: string;
    id: string;
    signature: string;
  }
}

/** 创建短信渠道 */
export async function createSmsChannel(
  data: SystemSmsChannelApi.SmsChannelSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/sms/channel/create', data, config);
}

/** 更新短信渠道 */
export async function updateSmsChannel(
  data: SystemSmsChannelApi.SmsChannelSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/system/sms/channel/update', data, config);
}

/** 修改短信渠道状态 */
export async function updateSmsChannelStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/sms/channel/update-status',
    {
      id,
      status,
    },
    config,
  );
}

/** 删除短信渠道 */
export async function deleteSmsChannel(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete(
    `/system/sms/channel/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除短信渠道 */
export async function deleteSmsChannelList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/sms/channel/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 获得短信渠道 */
export async function getSmsChannel(id: string) {
  return requestClient.get<SystemSmsChannelApi.SmsChannelRespVO>(
    `/system/sms/channel/get?id=${encodeURIComponent(id)}`,
  );
}

/** 获得当前短信通道的签名回执地址 */
export async function getSmsChannelCallbackUrl(id: string) {
  return requestClient.get<string>('/system/sms/channel/callback-url', {
    params: { id },
  });
}

/** 获得短信渠道分页 */
export async function getSmsChannelPage(
  params: SystemSmsChannelApi.SmsChannelPageReqVO,
) {
  return parsePageResult<SystemSmsChannelApi.SmsChannelRespVO>(
    await requestClient.get<PageResult<SystemSmsChannelApi.SmsChannelRespVO>>(
      '/system/sms/channel/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 获得短信渠道精简列表 */
export async function getSimpleSmsChannelList() {
  return parseListResult<SystemSmsChannelApi.SmsChannelSimpleRespVO>(
    await requestClient.get<SystemSmsChannelApi.SmsChannelSimpleRespVO[]>(
      '/system/sms/channel/simple-list',
    ),
  );
}
