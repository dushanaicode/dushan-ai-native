import { ElMessage } from 'element-plus';

import { BusinessError } from '#/api/business-error';
import {
  getErrorMessage,
  notifyError,
  readErrorMessage,
} from '#/api/error-feedback';

/**
 * 系统模块业务错误码常量（与后端 `module_system/definitions/constants/error_code_constants.py` 对齐）。
 */
export const SYSTEM_ERROR_CODES = {
  // 部门
  DEPT_NOT_FOUND: 1_002_004_002,

  // 通知
  NOTICE_NOT_FOUND: 1_002_008_001,
  NOTICE_NOT_ENABLE: 1_002_008_002,
  NOTICE_CAN_NOT_UPDATE_SYSTEM_TYPE: 1_002_008_003,
  NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY: 1_002_008_004,

  // 公告
  ANNOUNCEMENT_NOT_FOUND: 1_002_008_010,
  ANNOUNCEMENT_STATUS_ERROR: 1_002_008_011,
  ANNOUNCEMENT_PUBLISH_TIME_REQUIRED: 1_002_008_012,
  ANNOUNCEMENT_PUBLISH_TIME_INVALID: 1_002_008_013,

  // 短信
  SMS_CHANNEL_NOT_EXISTS: 1_002_011_000,
  SMS_CHANNEL_DISABLE: 1_002_011_001,
  SMS_TEMPLATE_API_ERROR: 1_002_012_002,
  SMS_TEMPLATE_DISABLED: 1_002_012_008,

  // 邮件
  MAIL_ACCOUNT_NOT_EXISTS: 1_002_023_000,
  MAIL_ACCOUNT_RELATE_TEMPLATE_EXISTS: 1_002_023_001,
  MAIL_TEMPLATE_NOT_EXISTS: 1_002_024_000,
  MAIL_TEMPLATE_CODE_EXISTS: 1_002_024_001,
  MAIL_TEMPLATE_DISABLED: 1_002_024_002,

  // 通知发送
  NOTICE_SEND_USER_NOT_EXISTS: 1_002_028_002,
  NOTICE_SEND_TEMPLATE_DISABLED: 1_002_028_003,

  // 安全
  SECURITY_DENIED: 1_004_007,
} as const;

export const SYSTEM_ERROR_DEFAULT_MESSAGES: Record<number, string> = {
  [SYSTEM_ERROR_CODES.DEPT_NOT_FOUND]: '目标部门不存在，请刷新后重新选择',
  [SYSTEM_ERROR_CODES.NOTICE_NOT_FOUND]: '通知不存在或已被删除',
  [SYSTEM_ERROR_CODES.NOTICE_NOT_ENABLE]:
    '通知当前处于禁用状态，请先启用后再推送',
  [SYSTEM_ERROR_CODES.NOTICE_CAN_NOT_UPDATE_SYSTEM_TYPE]:
    '系统内置通知不可修改或删除',
  [SYSTEM_ERROR_CODES.NOTICE_MAIL_CHANNEL_SUPER_ADMIN_ONLY]:
    '仅超级管理员可配置邮件推送渠道',
  [SYSTEM_ERROR_CODES.ANNOUNCEMENT_NOT_FOUND]: '公告不存在或已被删除',
  [SYSTEM_ERROR_CODES.ANNOUNCEMENT_STATUS_ERROR]:
    '公告当前状态不允许执行此操作',
  [SYSTEM_ERROR_CODES.ANNOUNCEMENT_PUBLISH_TIME_REQUIRED]:
    '定时发布必须设置发布时间',
  [SYSTEM_ERROR_CODES.ANNOUNCEMENT_PUBLISH_TIME_INVALID]:
    '发布时间必须晚于当前时间，且过期时间必须晚于发布时间',
  [SYSTEM_ERROR_CODES.SMS_CHANNEL_NOT_EXISTS]: '短信渠道不存在',
  [SYSTEM_ERROR_CODES.SMS_CHANNEL_DISABLE]: '短信渠道已禁用，无法发送',
  [SYSTEM_ERROR_CODES.SMS_TEMPLATE_API_ERROR]: '短信平台模板接口调用失败',
  [SYSTEM_ERROR_CODES.SMS_TEMPLATE_DISABLED]: '短信模板已禁用，无法发送',
  [SYSTEM_ERROR_CODES.MAIL_ACCOUNT_NOT_EXISTS]: '邮箱账号不存在',
  [SYSTEM_ERROR_CODES.MAIL_ACCOUNT_RELATE_TEMPLATE_EXISTS]:
    '该邮箱账号仍被邮件模板引用，无法删除',
  [SYSTEM_ERROR_CODES.MAIL_TEMPLATE_NOT_EXISTS]: '邮件模板不存在',
  [SYSTEM_ERROR_CODES.MAIL_TEMPLATE_CODE_EXISTS]: '邮件模板编码已存在',
  [SYSTEM_ERROR_CODES.MAIL_TEMPLATE_DISABLED]: '邮件模板已禁用，无法发送',
  [SYSTEM_ERROR_CODES.NOTICE_SEND_USER_NOT_EXISTS]:
    '推送目标中包含不存在的用户，请核对后重试',
  [SYSTEM_ERROR_CODES.NOTICE_SEND_TEMPLATE_DISABLED]:
    '通知关联的短信或邮件模板已禁用，无法推送',
  [SYSTEM_ERROR_CODES.SECURITY_DENIED]: '当前操作未通过安全校验',
};

/** 优先展示后端业务文案，业务文案为空时按已知系统错误码给出明确提示。 */
export function resolveSystemErrorMessage(
  error: unknown,
  fallback: string,
): string {
  if (error instanceof BusinessError) {
    const resolved = getErrorMessage(error, '').trim();
    if (resolved.length > 0) {
      return resolved;
    }
    const mapped = SYSTEM_ERROR_DEFAULT_MESSAGES[error.code];
    if (mapped !== undefined) {
      return mapped;
    }
    return fallback;
  }
  const message = getErrorMessage(error, fallback).trim();
  return message.length > 0 ? message : fallback;
}

/**
 * 提示系统业务错误：对 message 为空或纯空白的 BusinessError 显式弹出按错误码映射的默认文案，
 * 同时通过 readErrorMessage 登记已展示状态，避免静默无提示或弹出空白提示。
 */
export function notifySystemError(error: unknown, fallback: string): string {
  const message = resolveSystemErrorMessage(error, fallback);
  if (
    error instanceof BusinessError &&
    getErrorMessage(error, '').trim().length === 0
  ) {
    readErrorMessage(error, '');
    ElMessage.error(message);
    return message;
  }
  notifyError(error, message);
  return message;
}
