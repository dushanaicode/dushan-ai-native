import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parsePageResult } from '#/api/response';

export {
  notifySystemError,
  resolveSystemErrorMessage,
  SYSTEM_ERROR_CODES,
} from '#/api/system/error-codes';

export const ANNOUNCEMENT_STATUS_DRAFT = 0;
export const ANNOUNCEMENT_STATUS_WAIT_PUBLISH = 1;
export const ANNOUNCEMENT_STATUS_PUBLISHED = 2;
export const ANNOUNCEMENT_STATUS_EXPIRED = 3;

/** 公告端点（`/system/announcement`）。ID 均为雪花字符串。 */
export namespace SystemAnnouncementApi {
  /** 公告信息 RespVO */
  export interface AnnouncementRespVO {
    category: number;
    content: string;
    createTime: string;
    expireTime?: string;
    id: string;
    isTop: boolean;
    publisher: string;
    publishTime?: string;
    sort: number;
    status: number;
    title: string;
    visibleScope: number;
  }

  /** 公告创建/修改 ReqVO */
  export interface AnnouncementSaveReqVO {
    category: number;
    content: string;
    expireTime?: null | string;
    id?: string;
    isTop?: boolean;
    publisher: string;
    publishTime?: null | string;
    sort?: number;
    status: number;
    title: string;
    visibleScope?: number;
  }

  /** 公告分页查询 ReqVO */
  export interface AnnouncementPageReqVO extends PageParam {
    category?: number;
    createTime?: string[];
    isTop?: boolean;
    status?: number;
    title?: string;
    visibleScope?: number;
  }
}

/** 获取公告分页 */
export async function getAnnouncementPage(
  params: SystemAnnouncementApi.AnnouncementPageReqVO,
) {
  return parsePageResult<SystemAnnouncementApi.AnnouncementRespVO>(
    await requestClient.get<
      PageResult<SystemAnnouncementApi.AnnouncementRespVO>
    >('/system/announcement/page', { params, paramsSerializer: 'repeat' }),
  );
}

/** 获取公告详情 */
export async function getAnnouncement(id: string) {
  return requestClient.get<SystemAnnouncementApi.AnnouncementRespVO>(
    `/system/announcement/get?id=${encodeURIComponent(id)}`,
  );
}

function assertDraftAnnouncementStatus(status: number) {
  if (status !== ANNOUNCEMENT_STATUS_DRAFT) {
    throw new TypeError('公告保存与修改仅允许提交草稿状态（0）');
  }
}

/** 创建公告 */
export async function createAnnouncement(
  data: SystemAnnouncementApi.AnnouncementSaveReqVO,
  config?: NativeRequestConfig,
) {
  assertDraftAnnouncementStatus(data.status);
  return requestClient.post('/system/announcement/create', data, config);
}

/** 更新公告 */
export async function updateAnnouncement(
  data: SystemAnnouncementApi.AnnouncementSaveReqVO,
  config?: NativeRequestConfig,
) {
  assertDraftAnnouncementStatus(data.status);
  return requestClient.put('/system/announcement/update', data, config);
}

/** 删除公告 */
export async function deleteAnnouncement(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.delete(
    `/system/announcement/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除公告 */
export async function deleteAnnouncementList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/announcement/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}

/** 立即发布公告 */
export async function publishAnnouncement(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/announcement/publish', null, {
    ...config,
    params: { id },
  });
}

/** 调度定时发布公告 */
export async function scheduleAnnouncement(
  id: string,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/announcement/schedule-publish', null, {
    ...config,
    params: { id },
  });
}
