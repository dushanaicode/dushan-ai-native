import type {
  RequestClient,
  RequestClientConfig,
  RequestResponse,
} from '@vben/request';

import type { SessionSnapshot } from '../services/session/coordinator';

import { isAxiosError } from '@vben/request';

import { BusinessError } from './business-error';

export interface FieldError {
  field: string;
  message: string;
}

export interface ErrorDetails {
  fields?: FieldError[];
  retryable?: boolean;
  retryAfter?: number;
  debug?: Record<string, unknown>;
}

export interface ApiResponse<T> {
  code: number;
  message: string;
  data: null | T;
  error: ErrorDetails | null;
}

export interface PageQuery {
  page: number;
  pageSize: number;
}

export interface PageResult<T> {
  items: T[];
  total: number;
}

export type NativeRequestConfig = {
  __isRetryRequest?: boolean;
  /** 只在客户端保存会话上下文，不发送为请求头。 */
  __session?: SessionSnapshot;
  /** 读取请求及Native认证层的过期拒绝默认可重放一次；false明确禁止。 */
  allowAuthReplay?: boolean;
  /** form只将业务错误交给提交表单，网络故障仍由请求层提示。 */
  errorMessageMode?: 'form' | 'message';
} & RequestClientConfig;

export function parsePageResult<T>(value: unknown): PageResult<T> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new TypeError('分页响应格式不符合约定');
  }
  const body = value as Record<string, unknown>;
  if (
    !Object.hasOwn(body, 'items') ||
    !Array.isArray(body.items) ||
    !Object.hasOwn(body, 'total') ||
    typeof body.total !== 'number' ||
    !Number.isSafeInteger(body.total) ||
    body.total < 0
  ) {
    throw new TypeError('分页响应格式不符合约定');
  }
  return {
    items: body.items as T[],
    total: body.total,
  };
}

/** 校验非分页列表响应协议，要求返回数组本身。 */
export function parseListResult<T>(value: unknown): T[] {
  if (!Array.isArray(value)) {
    throw new TypeError('列表响应格式不符合约定');
  }
  return value as T[];
}

export interface NormalizedSimpleDept {
  id: string;
  name: string;
  parentId: string;
}

const ROOT_DEPT_ID = '0';

/**
 * 校验并规范化精简部门列表：
 * - id 与 name 必须为非空字符串；
 * - parentId 键必须显式存在：合法根部门允许为 '0' 或显式 null，缺键或空串一律报错。
 */
export function parseSimpleDeptList(value: unknown): NormalizedSimpleDept[] {
  if (!Array.isArray(value)) {
    throw new TypeError('组织树结构错误：部门列表必须是数组');
  }
  const seenIds = new Set<string>();
  return value.map((entry) => {
    if (typeof entry !== 'object' || entry === null || Array.isArray(entry)) {
      throw new TypeError('组织树结构错误：部门项必须是对象');
    }
    const item = entry as Record<string, unknown>;
    if (
      !Object.hasOwn(item, 'id') ||
      typeof item.id !== 'string' ||
      item.id.trim().length === 0
    ) {
      throw new TypeError('组织树结构错误：部门缺少有效编号');
    }
    if (
      !Object.hasOwn(item, 'name') ||
      typeof item.name !== 'string' ||
      item.name.trim().length === 0
    ) {
      throw new TypeError('组织树结构错误：部门缺少有效名称');
    }
    if (!Object.hasOwn(item, 'parentId')) {
      throw new TypeError('组织树结构错误：部门缺少上级部门标识');
    }
    let parentId: string;
    if (item.parentId === null) {
      parentId = ROOT_DEPT_ID;
    } else if (
      typeof item.parentId === 'string' &&
      item.parentId.trim().length > 0
    ) {
      parentId = item.parentId;
    } else {
      throw new TypeError('组织树结构错误：上级部门标识无效');
    }
    if (seenIds.has(item.id)) {
      throw new Error(`组织树结构错误：存在重复部门编号 ${item.id}`);
    }
    seenIds.add(item.id);
    return {
      id: item.id,
      name: item.name,
      parentId,
    };
  });
}

function parseMediaType(contentType: string): string {
  const semi = contentType.indexOf(';');
  return (semi === -1 ? contentType : contentType.slice(0, semi))
    .trim()
    .toLowerCase();
}

/** 校验外部响应的固定协议，缺字段或类型错误直接报告协议故障。 */
export function parseApiResponse(value: unknown): ApiResponse<unknown> {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new TypeError('接口返回格式不符合约定');
  }
  const body = value as Record<string, unknown>;
  if (
    !Number.isInteger(body.code) ||
    typeof body.message !== 'string' ||
    !Object.hasOwn(body, 'data') ||
    !Object.hasOwn(body, 'error')
  ) {
    throw new TypeError('接口返回格式不符合约定');
  }
  const details = body.error;
  if (details !== null) {
    if (typeof details !== 'object' || Array.isArray(details)) {
      throw new TypeError('接口错误详情必须是对象或null');
    }
    const { fields } = details as Record<string, unknown>;
    if (
      fields !== undefined &&
      (!Array.isArray(fields) ||
        !fields.every(
          (item: unknown) =>
            typeof item === 'object' &&
            item !== null &&
            typeof (item as FieldError).field === 'string' &&
            typeof (item as FieldError).message === 'string',
        ))
    ) {
      throw new TypeError('接口字段错误详情不符合约定');
    }
  }
  return body as unknown as ApiResponse<unknown>;
}

/** 对普通业务JSON解包一次，保留文件下载等body/raw调用方式。 */
export function nativeResponseInterceptor() {
  return {
    rejected(error: unknown) {
      if (isAxiosError(error) && error.response) {
        const response = error.response;
        if (
          typeof response.data === 'object' &&
          response.data !== null &&
          Object.hasOwn(response.data, 'code')
        ) {
          const body = parseApiResponse(response.data);
          if (body.code !== 0)
            throw new BusinessError(body, response.config, response);
        }
      }
      throw error;
    },
    async fulfilled(response: RequestResponse) {
      // 文件失败是JSON且没有下载头，不能把业务错误保存为一个下载文件。
      const mediaType = parseMediaType(
        String(response.headers['content-type'] ?? ''),
      );
      if (
        response.config.responseType === 'blob' &&
        mediaType === 'application/json' &&
        !response.headers['content-disposition']
      ) {
        const body = parseApiResponse(
          JSON.parse(await (response.data as Blob).text()),
        );
        if (body.code !== 0)
          throw new BusinessError(body, response.config, response);
        throw Object.assign(
          new Error('下载接口返回了JSON成功体，缺少文件内容'),
          { config: response.config, response },
        );
      }
      if (response.config.responseReturn === 'raw') return response;
      if (response.config.responseReturn === 'body') return response.data;
      let body: ApiResponse<unknown>;
      try {
        body = parseApiResponse(response.data);
      } catch (error) {
        throw Object.assign(error as Error, {
          config: response.config,
          response,
        });
      }
      if (body.code === 0) return body.data;
      throw new BusinessError(body, response.config, response);
    },
  };
}

const expiredCredentialCode = 1_004_003;

/** Native认证守卫在进入业务处理器前返回的EXPIRED拒绝。 */
export function isExpiredCredentialFailure(error: unknown): boolean {
  return error instanceof BusinessError && error.code === expiredCredentialCode;
}

// 公共未登录码及 SecurityErrorCodes 的凭据失效码；与后端定义逐项对应。
const authenticationErrorCodes = new Set([
  401,
  1_004_001, // MISSING
  1_004_002, // INVALID
  1_004_004, // REVOKED
  1_004_005, // DISABLED
  1_004_006, // CREDENTIALS
  expiredCredentialCode, // EXPIRED
]);

/** 判断错误本身是否属于未登录或凭据失效（含认证端点自身的失败响应）。 */
export function isAuthenticationError(error: unknown): boolean {
  if (error instanceof BusinessError) {
    return authenticationErrorCodes.has(error.code);
  }
  if (isAxiosError(error)) {
    return error.response?.status === 401;
  }
  return false;
}

/** 普通 JSON 按业务 code 判断；真实 HTTP 401 由请求层统一处理。 */
export function isAuthenticationFailure(error: unknown): boolean {
  if (!isAuthenticationError(error)) return false;
  // Axios 分开保存 baseURL 与 url，这里比较接口调用传入的确定路径。
  const url = (error as { config?: RequestClientConfig }).config?.url;
  return (
    url !== '/system/auth/login' &&
    url !== '/system/auth/logout' &&
    url !== '/system/auth/refresh-token'
  );
}

/** 为底层SSE请求安装协议检查，错误继续通过Promise交给调用方处理。 */
export function configureNativeStreaming(client: RequestClient): void {
  const requestSSE = client.requestSSE;
  client.requestSSE = (url, data, options) =>
    requestSSE(url, data, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        ...Object.fromEntries(new Headers(options?.headers).entries()),
      },
      async onResponse(response) {
        const contentType = response.headers.get('content-type');
        const mediaType =
          contentType === null ? undefined : parseMediaType(contentType);
        if (mediaType === 'application/json') {
          const body = parseApiResponse(await response.json());
          if (body.code !== 0)
            throw new BusinessError(body, {
              url,
              method: options?.method ?? 'GET',
            });
          throw new Error('SSE接口返回了JSON成功体，缺少事件流');
        }
        if (mediaType !== 'text/event-stream')
          throw new Error('SSE接口返回了不支持的媒体类型');
        await options?.onResponse?.(response);
      },
    });
  client.postSSE = (url, data, options) =>
    client.requestSSE(url, data, { ...options, method: 'POST' });
}
