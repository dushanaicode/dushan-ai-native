import type { NativeRequestConfig } from '#/api/response';
import type { PageParam, PageResult } from '#/api/types';

import { requestClient } from '#/api/request';
import { parseListResult, parsePageResult } from '#/api/response';

/** 缓存管理端点（`/infra/cache/monitor`）。 */
export namespace InfraRedisCacheApi {
  export interface CleanupPreset {
    code: 'authentication' | 'business' | 'jobs' | 'mq';
    title: string;
    description: string;
    highRisk: boolean;
    available: boolean;
    patterns: string[];
  }
  /** 缓存信息 RespVO */
  export interface CacheInfoRespVO {
    cacheKey?: string;
    cacheName?: string;
    cacheValue?: unknown;
    dbName: string;
  }

  /** Redis DB 信息 */
  export interface CacheDbInfoRespVO {
    dbIndex: number;
    keyCount?: number;
    label: string;
    name: string;
  }

  /** 缓存键详情 */
  export interface CacheKeyDetailRespVO {
    dbName: string;
    key: string;
    keyType: string;
    size?: number;
    ttl: number;
    value?: string;
  }

  /** Redis 键扫描结果 RespVO */
  export interface CacheKeyScanRespVO {
    cursor: string;
    keys: string[];
    limit: number;
    truncated: boolean;
  }

  /** 缓存分组键名分页结果 RespVO（含扫描截断与续扫游标） */
  export interface CacheKeyPageRespVO extends PageResult<string> {
    cursor: string;
    limit: number;
    truncated: boolean;
  }

  /** 缓存键名列表查询 ReqVO */
  export interface CacheKeysReqVO extends PageParam {
    cursor?: string;
    keyPrefix: string;
    limit?: number;
  }

  /** 扫描 DB 键选项 */
  export interface ScanDbKeysOptions {
    cursor?: string;
    limit?: number;
    signal?: AbortSignal;
  }
}

const SCAN_CURSOR_PATTERN = /^\d+$/;
const MAX_SCAN_LIMIT = 5000;

function assertNonNegativeInt(value: unknown, label: string): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0) {
    throw new TypeError(`${label}必须是非负整数`);
  }
  return value;
}

function assertPositiveScanLimit(value: unknown, label: string): number {
  if (
    typeof value !== 'number' ||
    !Number.isSafeInteger(value) ||
    value < 1 ||
    value > MAX_SCAN_LIMIT
  ) {
    throw new TypeError(`${label}必须是 1 到 ${MAX_SCAN_LIMIT} 的整数`);
  }
  return value;
}

function assertScanCursor(value: unknown, label: string): string {
  if (typeof value !== 'string' || !SCAN_CURSOR_PATTERN.test(value)) {
    throw new TypeError(`${label}必须是非负整数字符串`);
  }
  return value;
}

function parseCacheKeyScanResult(
  value: unknown,
): InfraRedisCacheApi.CacheKeyScanRespVO {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new TypeError('缓存键扫描响应格式不符合约定');
  }
  const body = value as Record<string, unknown>;
  if (
    !Array.isArray(body.keys) ||
    !body.keys.every((item) => typeof item === 'string')
  ) {
    throw new TypeError('缓存键扫描响应缺少字符串键数组');
  }
  const cursor = assertScanCursor(body.cursor, '缓存键扫描响应游标');
  if (typeof body.truncated !== 'boolean') {
    throw new TypeError('缓存键扫描响应缺少布尔型截断标志');
  }
  if (body.truncated && cursor === '0') {
    throw new TypeError('缓存键扫描响应自相矛盾：已截断但续扫游标为 0');
  }
  const limit = assertPositiveScanLimit(body.limit, '缓存键扫描响应条数上限');
  return {
    cursor,
    keys: body.keys,
    limit,
    truncated: body.truncated,
  };
}

function parseCacheKeyPageResult(
  value: unknown,
): InfraRedisCacheApi.CacheKeyPageRespVO {
  const page = parsePageResult<string>(value);
  if (!page.items.every((item) => typeof item === 'string')) {
    throw new TypeError('缓存键分页响应元素必须为字符串');
  }
  const body = value as Record<string, unknown>;
  const cursor = assertScanCursor(body.cursor, '缓存键分页响应游标');
  if (typeof body.truncated !== 'boolean') {
    throw new TypeError('缓存键分页响应缺少布尔型截断标志');
  }
  if (body.truncated && cursor === '0') {
    throw new TypeError('缓存键分页响应自相矛盾：已截断但续扫游标为 0');
  }
  const limit = assertPositiveScanLimit(body.limit, '缓存键分页响应条数上限');
  return {
    ...page,
    cursor,
    limit,
    truncated: body.truncated,
  };
}

export async function getCleanupPresets(dbName: string, signal?: AbortSignal) {
  return parseListResult<InfraRedisCacheApi.CleanupPreset>(
    await requestClient.get<InfraRedisCacheApi.CleanupPreset[]>(
      '/infra/cache/monitor/cleanup-presets',
      { params: { dbName }, ...(signal ? { signal } : {}) },
    ),
  );
}

export async function cleanupPreset(
  preset: InfraRedisCacheApi.CleanupPreset['code'],
  dbName: string,
  confirmation?: 'CLEAR',
  config?: NativeRequestConfig,
) {
  return assertNonNegativeInt(
    await requestClient.post<number>(
      '/infra/cache/monitor/cleanup-preset',
      {
        preset,
        dbName,
        confirmation,
      },
      config,
    ),
    '预设清理删除数量',
  );
}

/** 获得所有缓存名称 */
export async function getCacheNames(params: PageParam, signal?: AbortSignal) {
  return parsePageResult<InfraRedisCacheApi.CacheInfoRespVO>(
    await requestClient.get<PageResult<InfraRedisCacheApi.CacheInfoRespVO>>(
      '/infra/cache/monitor/get-names',
      { params, ...(signal ? { signal } : {}) },
    ),
  );
}

/** 获得指定缓存名称下的键列表（含游标与截断状态） */
export async function getCacheKeys(
  params: InfraRedisCacheApi.CacheKeysReqVO,
  signal?: AbortSignal,
): Promise<InfraRedisCacheApi.CacheKeyPageRespVO> {
  if (params.cursor !== undefined) {
    assertScanCursor(params.cursor, '扫描游标');
  }
  if (params.limit !== undefined) {
    assertPositiveScanLimit(params.limit, '扫描条数上限');
  }
  return parseCacheKeyPageResult(
    await requestClient.get<InfraRedisCacheApi.CacheKeyPageRespVO>(
      '/infra/cache/monitor/get-keys',
      { params, ...(signal ? { signal } : {}) },
    ),
  );
}

/** 获得指定缓存键的值 */
export async function getCacheValue(
  keyPrefix: string,
  cacheKey: string,
  signal?: AbortSignal,
) {
  return requestClient.get<InfraRedisCacheApi.CacheInfoRespVO>(
    '/infra/cache/monitor/get-value',
    { params: { cacheKey, keyPrefix }, ...(signal ? { signal } : {}) },
  );
}

/** 清除指定缓存名称下的所有缓存，返回实际删除数量 */
export async function clearCacheByName(
  keyPrefix: string,
  config?: NativeRequestConfig,
): Promise<number> {
  if (!keyPrefix.trim()) {
    throw new Error('目标缓存分组不能为空');
  }
  return assertNonNegativeInt(
    await requestClient.delete<number>(
      '/infra/cache/monitor/clear-cache-name',
      { ...config, params: { keyPrefix } },
    ),
    '清理分组删除数量',
  );
}

/** 按精确键清除指定连接上的单个缓存键，返回实际删除数量（0 或 1） */
export async function clearCacheByKey(
  dbName: string,
  cacheKey: string,
  config?: NativeRequestConfig,
): Promise<number> {
  if (!dbName.trim()) {
    throw new Error('目标 Redis 连接不能为空');
  }
  if (!cacheKey) {
    throw new Error('目标缓存键不能为空');
  }
  return assertNonNegativeInt(
    await requestClient.delete<number>('/infra/cache/monitor/clear-cache-key', {
      ...config,
      params: { cacheKey, dbName },
    }),
    '清理缓存键删除数量',
  );
}

/** 清空指定 Redis 连接当前库(FLUSHDB) */
export async function clearAllCaches(
  dbName: string,
  confirmation: 'CLEAR',
  config?: NativeRequestConfig,
) {
  if (!dbName.trim()) {
    throw new Error('目标 Redis 连接不能为空');
  }
  if (confirmation !== 'CLEAR') {
    throw new Error('高风险清空必须明确传入 CLEAR 确认');
  }
  return requestClient.delete('/infra/cache/monitor/clear-cache-all', {
    ...config,
    params: { confirmation, dbName },
  });
}

/** 获取所有配置的 Redis DB 列表 */
export async function getDbList(signal?: AbortSignal) {
  return parseListResult<InfraRedisCacheApi.CacheDbInfoRespVO>(
    await requestClient.get<InfraRedisCacheApi.CacheDbInfoRespVO[]>(
      '/infra/cache/monitor/db-list',
      { ...(signal ? { signal } : {}) },
    ),
  );
}

/** 按游标扫描指定 DB 中的 key */
export async function scanDbKeys(
  dbName: string,
  pattern = '*',
  options: InfraRedisCacheApi.ScanDbKeysOptions = {},
): Promise<InfraRedisCacheApi.CacheKeyScanRespVO> {
  const { cursor, limit, signal } = options;
  if (cursor !== undefined) {
    assertScanCursor(cursor, '扫描游标');
  }
  if (limit !== undefined) {
    assertPositiveScanLimit(limit, '扫描条数上限');
  }
  const params: Record<string, number | string> = { dbName, pattern };
  if (cursor !== undefined) {
    params.cursor = cursor;
  }
  if (limit !== undefined) {
    params.limit = limit;
  }
  return parseCacheKeyScanResult(
    await requestClient.get<InfraRedisCacheApi.CacheKeyScanRespVO>(
      '/infra/cache/monitor/db-keys',
      {
        params,
        ...(signal ? { signal } : {}),
      },
    ),
  );
}

/** 获取指定 key 的详细信息 */
export async function getKeyDetail(
  dbName: string,
  key: string,
  signal?: AbortSignal,
) {
  return requestClient.get<InfraRedisCacheApi.CacheKeyDetailRespVO>(
    '/infra/cache/monitor/key-detail',
    { params: { dbName, key }, ...(signal ? { signal } : {}) },
  );
}

/** 删除指定 DB 中的单个 key */
export async function deleteKey(
  dbName: string,
  key: string,
  config?: NativeRequestConfig,
) {
  if (!dbName.trim()) {
    throw new Error('目标 Redis 连接不能为空');
  }
  if (!key) {
    throw new Error('目标缓存键不能为空');
  }
  return requestClient.delete('/infra/cache/monitor/delete-key', {
    ...config,
    params: { dbName, key },
  });
}
