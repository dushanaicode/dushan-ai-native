import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

/** 通知推送日志端点（`/system/notification/log`）。ID 均为雪花字符串。 */
export namespace SystemNoticeLogApi {
  /** 站内信发布者信息 */
  export interface NoticePublisherInfoVO {
    avatar?: string;
    browser?: string;
    deptId?: string;
    id?: string;
    ipaddr?: string;
    loginLocation?: string;
    loginTime?: string;
    nickname?: string;
    os?: string;
    username?: string;
  }

  /** 推送日志信息 RespVO */
  export interface NoticeLogRespVO {
    createTime: string;
    failCount: number;
    finalDeliveredCount: number;
    id: string;
    noticeId: string;
    noticeTitle: string;
    noticeType: number;
    partialFailCount: number;
    partialSkippedCount: number;
    publisherInfo?: NoticePublisherInfoVO;
    pushChannels: string[];
    pushStatus: number;
    pushTargetType: number;
    skippedCount: number;
    successCount: number;
    targetDeptIds?: string[];
    targetDeptNames?: string[];
    targetUserIds?: string[];
    totalCount: number;
    unknownCount: number;
  }

  /** 推送日志分页查询 ReqVO */
  export interface NoticeLogPageReqVO extends PageParam {
    createTime?: string[];
    noticeId?: string;
    noticeTitle?: string;
    noticeType?: number;
    pushStatus?: number;
    pushTargetType?: number;
  }

  /** 推送日志消息明细 VO */
  export interface NoticeLogMessageVO {
    createTime: string;
    id: string;
    nickname?: string;
    readStatus: boolean;
    readTime?: string;
    userId: string;
    username?: string;
    userType: number;
  }

  /** 推送日志详情 RespVO（含消息明细） */
  export interface NoticeLogDetailRespVO extends NoticeLogRespVO {
    messages?: NoticeLogMessageVO[];
  }
}

function assertNonNegativeInt(value: unknown, fieldLabel: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new TypeError(`推送日志响应缺少或包含非法的整型字段：${fieldLabel}`);
  }
  return value;
}

export function parseNoticeLogRespVO(
  raw: unknown,
): SystemNoticeLogApi.NoticeLogRespVO {
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('推送日志响应格式无效：记录必须是对象');
  }
  const record = raw as Record<string, unknown>;
  if (typeof record.id !== 'string' || record.id.trim().length === 0) {
    throw new TypeError('推送日志响应缺少有效日志编号 id');
  }
  if (
    typeof record.noticeId !== 'string' ||
    record.noticeId.trim().length === 0
  ) {
    throw new TypeError('推送日志响应缺少有效通知编号 noticeId');
  }
  const totalCount = assertNonNegativeInt(record.totalCount, 'totalCount');
  const successCount = assertNonNegativeInt(
    record.successCount,
    'successCount',
  );
  const failCount = assertNonNegativeInt(record.failCount, 'failCount');
  const partialFailCount = assertNonNegativeInt(
    record.partialFailCount,
    'partialFailCount',
  );
  const skippedCount = assertNonNegativeInt(
    record.skippedCount,
    'skippedCount',
  );
  const partialSkippedCount = assertNonNegativeInt(
    record.partialSkippedCount,
    'partialSkippedCount',
  );
  const unknownCount = assertNonNegativeInt(
    record.unknownCount,
    'unknownCount',
  );
  const finalDeliveredCount = assertNonNegativeInt(
    record.finalDeliveredCount,
    'finalDeliveredCount',
  );
  return {
    ...(record as unknown as SystemNoticeLogApi.NoticeLogRespVO),
    failCount,
    finalDeliveredCount,
    id: record.id,
    noticeId: record.noticeId,
    partialFailCount,
    partialSkippedCount,
    skippedCount,
    successCount,
    totalCount,
    unknownCount,
  };
}

/** 获得通知日志分页 */
export async function getNoticeLogPage(
  params: SystemNoticeLogApi.NoticeLogPageReqVO,
) {
  const page = parsePageResult<unknown>(
    await requestClient.get<PageResult<SystemNoticeLogApi.NoticeLogRespVO>>(
      '/system/notification/log/page',
      { params, paramsSerializer: 'repeat' },
    ),
  );
  return {
    items: page.items.map((item) => parseNoticeLogRespVO(item)),
    total: page.total,
  };
}

/** 获得通知日志详情（含消息明细） */
export async function getNoticeLogDetail(
  id: string,
): Promise<SystemNoticeLogApi.NoticeLogDetailRespVO> {
  const raw = await requestClient.get<SystemNoticeLogApi.NoticeLogDetailRespVO>(
    `/system/notification/log/get?id=${encodeURIComponent(id)}`,
  );
  return parseNoticeLogRespVO(raw) as SystemNoticeLogApi.NoticeLogDetailRespVO;
}
