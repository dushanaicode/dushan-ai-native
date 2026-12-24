import type { AxiosRequestHeaders, InternalAxiosRequestConfig } from 'axios';

import type { RequestClient } from '../request-client';
import type { SseRequestOptions } from '../types';

/**
 * SSE模块
 */
class SSE {
  private client: RequestClient;

  constructor(client: RequestClient) {
    this.client = client;
  }

  public async postSSE(
    url: string,
    data?: any,
    requestOptions?: SseRequestOptions,
  ) {
    return this.requestSSE(url, data, {
      ...requestOptions,
      method: 'POST',
    });
  }

  /**
   * SSE请求方法
   * @param url - 请求URL
   * @param data - 请求数据
   * @param requestOptions - SSE请求选项
   */
  public async requestSSE(
    url: string,
    data?: any,
    requestOptions?: SseRequestOptions,
  ) {
    const baseUrl = this.client.getBaseUrl() || '';
    const { requestConfig, ...fetchOptions } = requestOptions ?? {};

    let axiosConfig: InternalAxiosRequestConfig<any> = {
      ...requestConfig,
      url,
      method: fetchOptions.method ?? 'GET',
      headers: {} as AxiosRequestHeaders,
    };
    const requestInterceptors = this.client.instance.interceptors
      .request as any;
    if (
      requestInterceptors.handlers &&
      requestInterceptors.handlers.length > 0
    ) {
      for (const handler of requestInterceptors.handlers) {
        if (typeof handler?.fulfilled === 'function') {
          const next = await handler.fulfilled(axiosConfig as any);
          if (next) axiosConfig = next as InternalAxiosRequestConfig<any>;
        }
      }
    }

    const rawHeaders = axiosConfig.headers;
    if (
      typeof rawHeaders !== 'object' ||
      rawHeaders === null ||
      Array.isArray(rawHeaders)
    ) {
      throw new TypeError('SSE 请求拦截器返回的配置缺少有效的 headers 对象');
    }
    const merged = new Headers();
    Object.entries(rawHeaders as Record<string, unknown>).forEach(([k, v]) => {
      // 与 axios 语义一致：拦截器写 null/undefined/false 表示删除该头，
      // 不能字面化成 "null"/"undefined" 发出去（如未登录时的 Authorization）。
      if (v === null || v === undefined || v === false) return;
      merged.set(k, String(v));
    });
    if (requestOptions?.headers) {
      new Headers(requestOptions.headers).forEach((v, k) => merged.set(k, v));
    }
    if (!merged.has('accept')) {
      merged.set('accept', 'text/event-stream');
    }

    let bodyInit = requestOptions?.body ?? data;
    const ct = (merged.get('content-type') || '').toLowerCase();
    if (
      bodyInit &&
      typeof bodyInit === 'object' &&
      !ArrayBuffer.isView(bodyInit as any) &&
      !(bodyInit instanceof ArrayBuffer) &&
      !(bodyInit instanceof Blob) &&
      !(bodyInit instanceof FormData) &&
      ct.includes('application/json')
    ) {
      bodyInit = JSON.stringify(bodyInit);
    }
    const requestInit: RequestInit = {
      ...fetchOptions,
      method: axiosConfig.method,
      headers: merged,
      body: bodyInit,
    };

    const response = await fetch(safeJoinUrl(baseUrl, url), requestInit);
    if (!response.ok) {
      // 状态码交给上层判定（如会话层按 401 触发刷新重试）。
      throw Object.assign(new Error(`HTTP error! status: ${response.status}`), {
        status: response.status,
        response,
      });
    }
    try {
      await requestOptions?.onResponse?.(response);
    } catch (error) {
      try {
        if (!response.bodyUsed) await response.body?.cancel();
      } catch {
        console.warn('SSE响应拒绝后未能关闭流');
      }
      throw error;
    }

    const reader = response.body?.getReader();
    const decoder = new TextDecoder();

    if (!reader) {
      throw new Error('No reader');
    }
    let ended = false;
    let failed = false;
    let failure: unknown;
    try {
      while (true) {
        const { done, value } = await reader.read();
        if (done) {
          ended = true;
          const tail = decoder.decode();
          if (tail) requestOptions?.onMessage?.(tail);
          requestOptions?.onEnd?.();
          break;
        }
        const content = decoder.decode(value, { stream: true });
        requestOptions?.onMessage?.(content);
      }
    } catch (error) {
      failed = true;
      failure = error;
    }
    try {
      if (!ended) await reader.cancel();
    } catch (error) {
      if (failed) {
        console.warn('SSE读取失败后未能关闭流');
      } else {
        failed = true;
        failure = error;
      }
    } finally {
      reader.releaseLock();
    }
    if (failed) {
      throw failure instanceof Error
        ? failure
        : new Error(String(failure), { cause: failure });
    }
  }
}

function safeJoinUrl(baseUrl: string | undefined, url: string): string {
  if (!baseUrl) {
    return url; // 没有 baseUrl，直接返回 url
  }

  // 如果 url 本身就是绝对地址，直接返回
  if (/^https?:\/\//i.test(url)) {
    return url;
  }

  // 与普通请求一致，保留baseURL中的API路径前缀。
  return `${baseUrl.replace(/\/+$/, '')}/${url.replace(/^\/+/, '')}`;
}

export { SSE };
