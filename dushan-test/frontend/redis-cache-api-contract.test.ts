import { beforeEach, describe, expect, it, vi } from 'vitest';

const requestClient = vi.hoisted(() => ({
  delete: vi.fn(),
  get: vi.fn(),
  post: vi.fn(),
}));

vi.mock('#/api/request', () => ({ requestClient }));

import {
  clearAllCaches,
  clearCacheByKey,
  clearCacheByName,
  deleteKey,
  getCacheKeys,
  getKeyDetail,
  scanDbKeys,
} from '#/api/infra/redis-cache';

beforeEach(() => {
  vi.clearAllMocks();
  requestClient.delete.mockResolvedValue(1);
  requestClient.get.mockResolvedValue({
    cursor: '0',
    keys: [],
    limit: 5000,
    truncated: false,
  });
});

describe('redis-cache API 目标参数、游标扫描与删除计数契约', () => {
  it('clearAllCaches 强制校验 dbName 与 CLEAR 并通过 query 透传', async () => {
    await expect(clearAllCaches('', 'CLEAR')).rejects.toThrow(
      '目标 Redis 连接不能为空',
    );
    await expect(clearAllCaches('   ', 'CLEAR')).rejects.toThrow(
      '目标 Redis 连接不能为空',
    );
    await expect(
      clearAllCaches('default', 'WRONG' as 'CLEAR'),
    ).rejects.toThrow('CLEAR');
    expect(requestClient.delete).not.toHaveBeenCalled();

    requestClient.delete.mockResolvedValueOnce(true);
    await clearAllCaches('default', 'CLEAR');
    expect(requestClient.delete).toHaveBeenCalledWith(
      '/infra/cache/monitor/clear-cache-all',
      {
        params: { confirmation: 'CLEAR', dbName: 'default' },
      },
    );
  });

  it('clearCacheByKey 使用精确 cacheKey 参数返回整数删除计数，clearCacheByName 返回整数删除计数', async () => {
    await expect(clearCacheByKey('', 'k')).rejects.toThrow(
      '目标 Redis 连接不能为空',
    );
    await expect(clearCacheByKey('default', '')).rejects.toThrow(
      '目标缓存键不能为空',
    );
    await expect(deleteKey('', 'k')).rejects.toThrow('目标 Redis 连接不能为空');
    await expect(deleteKey('default', '')).rejects.toThrow(
      '目标缓存键不能为空',
    );
    await expect(clearCacheByName('')).rejects.toThrow(
      '目标缓存分组不能为空',
    );
    expect(requestClient.delete).not.toHaveBeenCalled();

    requestClient.delete.mockResolvedValueOnce(1);
    expect(await clearCacheByKey('secondary', 'sys:dict:1')).toBe(1);
    expect(requestClient.delete).toHaveBeenCalledWith(
      '/infra/cache/monitor/clear-cache-key',
      {
        params: { cacheKey: 'sys:dict:1', dbName: 'secondary' },
      },
    );

    requestClient.delete.mockResolvedValueOnce(0);
    expect(await clearCacheByKey('secondary', 'sys:dict:*')).toBe(0);

    requestClient.delete.mockResolvedValueOnce(3);
    expect(await clearCacheByName('sys:dict')).toBe(3);
    expect(requestClient.delete).toHaveBeenCalledWith(
      '/infra/cache/monitor/clear-cache-name',
      {
        params: { keyPrefix: 'sys:dict' },
      },
    );

    requestClient.delete.mockResolvedValueOnce(true);
    await deleteKey('secondary', 'shared:key');
    expect(requestClient.delete).toHaveBeenCalledWith(
      '/infra/cache/monitor/delete-key',
      {
        params: { dbName: 'secondary', key: 'shared:key' },
      },
    );
  });

  it('scanDbKeys 与 getCacheKeys 支持游标与上限并校验响应协议，getKeyDetail 透传 AbortSignal', async () => {
    const controller = new AbortController();
    requestClient.get.mockResolvedValueOnce({
      cursor: '42',
      keys: ['shared:a'],
      limit: 100,
      truncated: true,
    });
    const scanResult = await scanDbKeys('dbA', 'shared:*', {
      cursor: '0',
      limit: 100,
      signal: controller.signal,
    });
    expect(scanResult).toEqual({
      cursor: '42',
      keys: ['shared:a'],
      limit: 100,
      truncated: true,
    });
    expect(requestClient.get).toHaveBeenCalledWith(
      '/infra/cache/monitor/db-keys',
      {
        params: { cursor: '0', dbName: 'dbA', limit: 100, pattern: 'shared:*' },
        signal: controller.signal,
      },
    );

    requestClient.get.mockResolvedValueOnce({
      cursor: '88',
      items: ['sys:dict:1'],
      limit: 200,
      total: 1,
      truncated: true,
    });
    const pageResult = await getCacheKeys(
      { cursor: '0', keyPrefix: 'sys:dict', limit: 200, page: 1, pageSize: 200 },
      controller.signal,
    );
    expect(pageResult).toEqual({
      cursor: '88',
      items: ['sys:dict:1'],
      limit: 200,
      total: 1,
      truncated: true,
    });

    requestClient.get.mockResolvedValueOnce(['legacy-array']);
    await expect(scanDbKeys('dbA', '*')).rejects.toThrow(/响应格式/);

    requestClient.get.mockResolvedValueOnce({
      cursor: '0',
      keys: ['shared:a'],
      limit: 100,
      truncated: true,
    });
    await expect(scanDbKeys('dbA', '*')).rejects.toThrow(/截断|游标/);

    requestClient.get.mockResolvedValueOnce({
      cursor: '0',
      items: ['sys:dict:1'],
      limit: 200,
      total: 1,
      truncated: true,
    });
    await expect(
      getCacheKeys({ keyPrefix: 'sys:dict', page: 1, pageSize: 200 }),
    ).rejects.toThrow(/截断|游标/);

    requestClient.get.mockResolvedValueOnce({
      dbName: 'dbA',
      key: 'shared:key',
      keyType: 'string',
      ttl: 60,
      value: 'v',
    });
    await getKeyDetail('dbA', 'shared:key', controller.signal);
    expect(requestClient.get).toHaveBeenCalledWith(
      '/infra/cache/monitor/key-detail',
      {
        params: { dbName: 'dbA', key: 'shared:key' },
        signal: controller.signal,
      },
    );
  });
});
