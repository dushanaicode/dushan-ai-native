import type { App } from 'vue';

import { $t } from '@vben/locales';
import { isAxiosError } from '@vben/request';

import { ElMessage } from 'element-plus';

import { SessionChangedError } from '../services/session/coordinator';
import { BusinessError, isDemoDenied } from './business-error';

const displayed = new WeakSet<object>();

function formatFieldErrors(error: BusinessError): string {
  const fields = error.details?.fields;
  if (!fields?.length) return '';
  const parts: string[] = [];
  const seen = new Set<string>();
  for (const item of fields) {
    const field = item.field.trim();
    const message = item.message.trim();
    const text = field && message ? `${field}：${message}` : message || field;
    if (text && !seen.has(text)) {
      seen.add(text);
      parts.push(text);
    }
  }
  return parts.join('；');
}

/** 后端业务错误以公开 message 为准；无后端响应时由调用方提供本地说明。 */
export function getErrorMessage(error: unknown, fallback: string): string {
  if (isDemoDenied(error)) return $t('readonlyDemo.denied');
  if (!(error instanceof BusinessError)) return fallback;
  const detail = formatFieldErrors(error);
  return detail ? `${error.message}（${detail}）` : error.message;
}

/** 判断错误是否属于主动取消操作。 */
export function isCancellationError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError') ||
    (isAxiosError(error) && error.code === 'ERR_CANCELED') ||
    error === 'cancel' ||
    error === 'close'
  );
}

/** 同一错误只由请求层或一个局部视图呈现，取消操作不提示。 */
export function takeErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof SessionChangedError || isCancellationError(error))
    return '';
  if (typeof error === 'object' && error !== null) {
    if (displayed.has(error)) return '';
    displayed.add(error);
  }
  return getErrorMessage(error, fallback);
}

/** 供局部故障视图保留说明与重试态：标记已呈现避免重复全局提示，已全局提示时仍返回局部文案。 */
export function readErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof SessionChangedError || isCancellationError(error))
    return '';
  if (typeof error === 'object' && error !== null) {
    displayed.add(error);
  }
  return getErrorMessage(error, fallback);
}

export function notifyError(error: unknown, fallback?: string): void {
  const message = takeErrorMessage(
    error,
    fallback ??
      (error instanceof Error
        ? error.message
        : $t('ui.fallback.http.internalServerError')),
  );
  if (message) {
    if (isDemoDenied(error)) ElMessage.warning(message);
    else ElMessage.error(message);
  }
}

function isDisplayedBusinessError(error: unknown): boolean {
  return error instanceof BusinessError && displayed.has(error);
}

/** 请求仍拒绝以终止成功流程；只在最终 UI 边界消费只读拒绝与已提示的业务错误。 */
export function installErrorBoundary(app: App): () => void {
  const previous = app.config.errorHandler;
  app.config.errorHandler = (error, instance, info) => {
    if (isDemoDenied(error)) {
      notifyError(error);
    } else if (isDisplayedBusinessError(error)) {
      return;
    } else if (previous) {
      previous(error, instance, info);
    } else {
      throw error;
    }
  };
  const onUnhandledRejection = (event: PromiseRejectionEvent) => {
    if (isDemoDenied(event.reason)) {
      notifyError(event.reason);
      event.preventDefault();
      return;
    }
    if (isDisplayedBusinessError(event.reason)) {
      event.preventDefault();
    }
  };
  window.addEventListener('unhandledrejection', onUnhandledRejection);
  return () => {
    app.config.errorHandler = previous;
    window.removeEventListener('unhandledrejection', onUnhandledRejection);
  };
}
