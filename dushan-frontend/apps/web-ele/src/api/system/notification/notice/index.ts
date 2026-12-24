import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export {
  notifySystemError,
  resolveSystemErrorMessage,
  SYSTEM_ERROR_CODES,
} from '#/api/system/error-codes';

export const SUPPORTED_NOTICE_CHANNELS = ['INTERNAL', 'SMS', 'MAIL'] as const;
export type NoticeChannelCode = (typeof SUPPORTED_NOTICE_CHANNELS)[number];

const SUPPORTED_NOTICE_CHANNEL_SET = new Set<string>(SUPPORTED_NOTICE_CHANNELS);

/** 系统通知端点（`/system/notification`）。ID 均为雪花字符串。 */
export namespace SystemNoticeApi {
  /** 通知信息 RespVO */
  export interface NoticeRespVO {
    builtin?: number;
    channels: string[];
    code?: string;
    content: string;
    createTime: string;
    id: string;
    mailAccountId?: string;
    publisher: string;
    smsTemplateCode?: string;
    status: number;
    title: string;
    type: number;
    userType: number;
  }

  /** 通知创建/修改 ReqVO */
  export interface NoticeSaveReqVO {
    channels: string[];
    content: string;
    id?: string;
    mailAccountId?: null | string;
    publisher?: string;
    smsTemplateCode?: null | string;
    status: number;
    title: string;
    type: number;
    userType: number;
  }

  /** 通知分页查询 ReqVO */
  export interface NoticePageReqVO extends PageParam {
    channels?: string[];
    createTime?: string[];
    publisher?: string;
    status?: number;
    title?: string;
    type?: number;
    userType?: number;
  }

  /** 定向推送 ReqVO */
  export interface NoticeSendReqVO {
    deptIds?: string[];
    id: string;
    userIds?: string[];
  }

  /** 单渠道定向推送摘要 RespVO */
  export interface NoticeSendChannelRespVO {
    channelCode: string;
    failCount: number;
    failureReasons: string[];
    finalDeliveredCount: number;
    retryUserIds: string[];
    skipReasons: string[];
    skippedCount: number;
    successCount: number;
    unknownCount: number;
  }

  /** 定向推送摘要 RespVO */
  export interface NoticeSendRespVO {
    channelResults: NoticeSendChannelRespVO[];
    failCount: number;
    finalDeliveredCount: number;
    noticeLogId: string;
    partialFailCount: number;
    partialSkippedCount: number;
    skippedCount: number;
    successCount: number;
    totalCount: number;
    unknownCount: number;
  }
}

function assertNonNegativeInt(value: unknown, fieldLabel: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new TypeError(`${fieldLabel}必须是非负整数`);
  }
  return value;
}

function assertStringArray(value: unknown, fieldLabel: string): string[] {
  if (
    !Array.isArray(value) ||
    !value.every((item) => typeof item === 'string')
  ) {
    throw new TypeError(`${fieldLabel}必须是字符串数组`);
  }
  return value;
}

export function validateNoticeChannels(channels: unknown): NoticeChannelCode[] {
  if (!Array.isArray(channels) || channels.length === 0) {
    throw new TypeError('推送渠道必须为非空数组');
  }
  const seen = new Set<string>();
  const validated: NoticeChannelCode[] = [];
  for (const item of channels) {
    if (typeof item !== 'string' || !SUPPORTED_NOTICE_CHANNEL_SET.has(item)) {
      throw new TypeError(
        `不支持的推送渠道：${String(item)}，仅支持 INTERNAL、SMS、MAIL`,
      );
    }
    if (seen.has(item)) {
      throw new TypeError(`推送渠道不能重复：${item}`);
    }
    seen.add(item);
    validated.push(item as NoticeChannelCode);
  }
  return validated;
}

export function validateNoticeSavePayload(
  data: SystemNoticeApi.NoticeSaveReqVO,
): SystemNoticeApi.NoticeSaveReqVO {
  const channels = validateNoticeChannels(data.channels);
  const empty = data.id === undefined ? undefined : null;
  if (
    channels.includes('SMS') &&
    (typeof data.smsTemplateCode !== 'string' ||
      data.smsTemplateCode.trim().length === 0)
  ) {
    throw new TypeError('选择短信渠道时必须填写短信模板编码');
  }
  if (
    channels.includes('MAIL') &&
    (typeof data.mailAccountId !== 'string' ||
      data.mailAccountId.trim().length === 0)
  ) {
    throw new TypeError('选择邮件渠道时必须选择邮箱账号');
  }
  return {
    ...data,
    channels,
    mailAccountId: channels.includes('MAIL')
      ? data.mailAccountId!.trim()
      : empty,
    smsTemplateCode: channels.includes('SMS')
      ? data.smsTemplateCode!.trim()
      : empty,
  };
}

function parseNoticeSendChannelResult(
  raw: unknown,
  index: number,
): SystemNoticeApi.NoticeSendChannelRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError(`推送结果第 ${index + 1} 项渠道摘要必须是对象`);
  }
  const record = raw as Record<string, unknown>;
  if (
    typeof record.channelCode !== 'string' ||
    record.channelCode.trim().length === 0
  ) {
    throw new TypeError(`推送结果第 ${index + 1} 项缺少渠道编码`);
  }
  return {
    channelCode: record.channelCode,
    failCount: assertNonNegativeInt(
      record.failCount,
      `渠道 ${record.channelCode} 的 failCount`,
    ),
    failureReasons: assertStringArray(
      record.failureReasons,
      `渠道 ${record.channelCode} 的 failureReasons`,
    ),
    finalDeliveredCount: assertNonNegativeInt(
      record.finalDeliveredCount,
      `渠道 ${record.channelCode} 的 finalDeliveredCount`,
    ),
    retryUserIds: assertStringArray(
      record.retryUserIds,
      `渠道 ${record.channelCode} 的 retryUserIds`,
    ),
    skipReasons: assertStringArray(
      record.skipReasons,
      `渠道 ${record.channelCode} 的 skipReasons`,
    ),
    skippedCount: assertNonNegativeInt(
      record.skippedCount,
      `渠道 ${record.channelCode} 的 skippedCount`,
    ),
    successCount: assertNonNegativeInt(
      record.successCount,
      `渠道 ${record.channelCode} 的 successCount`,
    ),
    unknownCount: assertNonNegativeInt(
      record.unknownCount,
      `渠道 ${record.channelCode} 的 unknownCount`,
    ),
  };
}

export function parseNoticeSendRespVO(
  raw: unknown,
): SystemNoticeApi.NoticeSendRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('通知推送响应格式无效：响应必须是对象');
  }
  const record = raw as Record<string, unknown>;
  if (
    typeof record.noticeLogId !== 'string' ||
    record.noticeLogId.trim().length === 0
  ) {
    throw new TypeError('通知推送响应缺少有效日志编号 noticeLogId');
  }
  if (!Array.isArray(record.channelResults)) {
    throw new TypeError('通知推送响应缺少分渠道结果数组 channelResults');
  }
  return {
    channelResults: record.channelResults.map((item, index) =>
      parseNoticeSendChannelResult(item, index),
    ),
    failCount: assertNonNegativeInt(record.failCount, 'failCount'),
    finalDeliveredCount: assertNonNegativeInt(
      record.finalDeliveredCount,
      'finalDeliveredCount',
    ),
    noticeLogId: record.noticeLogId,
    partialFailCount: assertNonNegativeInt(
      record.partialFailCount,
      'partialFailCount',
    ),
    partialSkippedCount: assertNonNegativeInt(
      record.partialSkippedCount,
      'partialSkippedCount',
    ),
    skippedCount: assertNonNegativeInt(record.skippedCount, 'skippedCount'),
    successCount: assertNonNegativeInt(record.successCount, 'successCount'),
    totalCount: assertNonNegativeInt(record.totalCount, 'totalCount'),
    unknownCount: assertNonNegativeInt(record.unknownCount, 'unknownCount'),
  };
}

/** 查询通知分页 */
export async function getNoticePage(params: SystemNoticeApi.NoticePageReqVO) {
  return parsePageResult<SystemNoticeApi.NoticeRespVO>(
    await requestClient.get<PageResult<SystemNoticeApi.NoticeRespVO>>(
      '/system/notification/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
}

/** 查询通知详情 */
export async function getNotice(id: string) {
  return requestClient.get<SystemNoticeApi.NoticeRespVO>(
    `/system/notification/get?id=${encodeURIComponent(id)}`,
  );
}

/** 创建通知 */
export async function createNotice(
  data: SystemNoticeApi.NoticeSaveReqVO,
  config?: NativeRequestConfig,
) {
  const payload = validateNoticeSavePayload(data);
  return requestClient.post('/system/notification/create', payload, config);
}

/** 更新通知 */
export async function updateNotice(
  data: SystemNoticeApi.NoticeSaveReqVO,
  config?: NativeRequestConfig,
) {
  const payload = validateNoticeSavePayload(data);
  return requestClient.put('/system/notification/update', payload, config);
}

/** 修改通知状态 */
export async function updateNoticeStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/notification/update-status',
    {
      id,
      status,
    },
    config,
  );
}

/** 删除通知 */
export async function deleteNotice(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/system/notification/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除通知 */
export async function deleteNoticeList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/notification/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 定向推送系统通知 */
export async function pushNoticeToTargets(
  data: SystemNoticeApi.NoticeSendReqVO,
  config?: NativeRequestConfig,
): Promise<SystemNoticeApi.NoticeSendRespVO> {
  return parseNoticeSendRespVO(
    await requestClient.post<SystemNoticeApi.NoticeSendRespVO>(
      '/system/notification/push-targets',
      data,
      config,
    ),
  );
}
