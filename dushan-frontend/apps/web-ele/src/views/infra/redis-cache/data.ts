import type { InfraRedisCacheApi } from '#/api/infra/redis-cache';

import { $t } from '#/locales';

export const CACHE_QUERY_PERMISSION = 'infra:cache:get-names';
export const CACHE_DELETE_PERMISSION = 'infra:cache:delete';
export const DEFAULT_SCAN_PATTERN = '*';
export const REDIS_CACHE_PAGE_SIZE = 200;

export type RedisKeyTagType =
  | 'danger'
  | 'info'
  | 'primary'
  | 'success'
  | 'warning';

export interface RedisCacheTreeNode {
  children?: RedisCacheTreeNode[];
  count: number;
  dbName: string;
  fullKey?: string;
  id: string;
  isLeaf: boolean;
  label: string;
}

export interface RedisCacheKeyRow {
  cacheName: string;
  dbName: string;
  key: string;
}

export interface RedisKeyTarget {
  dbName: string;
  key: string;
}

export interface RedisCacheKeyTarget {
  cacheKey: string;
  cacheName: string;
  dbName: string;
}

export interface RedisValueView {
  isJson: boolean;
  jsonValue: unknown;
  serializationFailed?: boolean;
  textValue: string;
}

interface TrieDirectory {
  directories: Map<string, TrieDirectory>;
  leaves: Array<{ fullKey: string; segment: string }>;
}

function createTrieDirectory(): TrieDirectory {
  return {
    directories: new Map<string, TrieDirectory>(),
    leaves: [],
  };
}

function formatSegmentLabel(segment: string): string {
  return segment === '' ? $t('page.infra.redisCache.emptySegment') : segment;
}

function countDirectoryLeaves(dir: TrieDirectory): number {
  let count = dir.leaves.length;
  for (const child of dir.directories.values()) {
    count += countDirectoryLeaves(child);
  }
  return count;
}

function buildNodesFromDirectory(
  dir: TrieDirectory,
  dbName: string,
  pathSegments: string[] = [],
): RedisCacheTreeNode[] {
  const folderNodes: RedisCacheTreeNode[] = [...dir.directories.entries()].map(
    ([segment, childDir]) => {
      const nextPath = [...pathSegments, segment];
      const children = buildNodesFromDirectory(childDir, dbName, nextPath);
      return {
        children,
        count: countDirectoryLeaves(childDir),
        dbName,
        id: `dir:${JSON.stringify(nextPath)}`,
        isLeaf: false,
        label: formatSegmentLabel(segment),
      };
    },
  );

  const leafNodes: Array<RedisCacheTreeNode & { fullKey: string }> =
    dir.leaves.map(({ fullKey, segment }) => ({
      count: 1,
      dbName,
      fullKey,
      id: `key:${fullKey}`,
      isLeaf: true,
      label: formatSegmentLabel(segment),
    }));

  folderNodes.sort((left, right) => left.label.localeCompare(right.label));
  leafNodes.sort((left, right) => left.fullKey.localeCompare(right.fullKey));

  return [...folderNodes, ...leafNodes];
}

/** 构建保留空段与原始键值的 Redis key 树，目录节点与叶子键节点严格分离 */
export function buildRedisKeyTree(
  keys: string[],
  dbName: string,
): RedisCacheTreeNode[] {
  const root = createTrieDirectory();
  const seen = new Set<string>();

  for (const key of keys) {
    if (seen.has(key)) {
      continue;
    }
    seen.add(key);

    const segments = key.split(':');
    let current = root;
    for (let index = 0; index < segments.length - 1; index += 1) {
      const segment = segments[index]!;
      let nextDir = current.directories.get(segment);
      if (nextDir === undefined) {
        nextDir = createTrieDirectory();
        current.directories.set(segment, nextDir);
      }
      current = nextDir;
    }
    current.leaves.push({
      fullKey: key,
      segment: segments[segments.length - 1]!,
    });
  }

  return buildNodesFromDirectory(root, dbName);
}

/** 格式化 TTL */
export function formatTtl(ttl?: number) {
  if (ttl === undefined) {
    return '-';
  }
  if (ttl === -1) {
    return $t('page.infra.redisCache.persistent');
  }
  if (ttl === -2) {
    return $t('page.infra.redisCache.expired');
  }
  if (ttl >= 86_400) {
    return `${Math.floor(ttl / 86_400)}d ${Math.floor((ttl % 86_400) / 3600)}h`;
  }
  if (ttl >= 3600) {
    return `${Math.floor(ttl / 3600)}h ${Math.floor((ttl % 3600) / 60)}m`;
  }
  if (ttl >= 60) {
    return `${Math.floor(ttl / 60)}m ${ttl % 60}s`;
  }
  return `${ttl}s`;
}

/** Redis 类型标签 */
export function getKeyTypeTagType(keyType?: string): RedisKeyTagType {
  const typeMap: Record<string, RedisKeyTagType> = {
    hash: 'success',
    list: 'warning',
    set: 'danger',
    string: 'primary',
    zset: 'info',
  };

  return typeMap[keyType ?? ''] ?? 'info';
}

function serializeValue(
  value: unknown,
): { ok: false } | { ok: true; text: string } {
  if (value === null || value === undefined) {
    return { ok: true, text: '' };
  }
  if (typeof value === 'string') {
    return { ok: true, text: value };
  }
  try {
    const serialized = JSON.stringify(value, null, 2);
    if (serialized === undefined) {
      return { ok: false };
    }
    return { ok: true, text: serialized };
  } catch {
    return { ok: false };
  }
}

/** 归一化缓存值展示 */
export function normalizeRedisValue(value: unknown): RedisValueView {
  const serialized = serializeValue(value);
  if (!serialized.ok) {
    return {
      isJson: false,
      jsonValue: undefined,
      serializationFailed: true,
      textValue: $t('page.infra.redisCache.serializationFailed'),
    };
  }

  const textValue = serialized.text;
  const trimmed = textValue.trim();

  if (
    (trimmed.startsWith('{') && trimmed.endsWith('}')) ||
    (trimmed.startsWith('[') && trimmed.endsWith(']'))
  ) {
    try {
      return {
        isJson: true,
        jsonValue: JSON.parse(trimmed),
        textValue,
      };
    } catch {
      // 按普通文本展示。
    }
  }

  return {
    isJson: false,
    jsonValue: undefined,
    textValue,
  };
}

/** 缓存 key 表格行 */
export function toCacheKeyRows(
  keys: string[],
  cacheName: string,
  dbName: string,
): RedisCacheKeyRow[] {
  return keys.map((key) => ({ cacheName, dbName, key }));
}

/** 缓存分组说明 */
export function getCacheGroupRemark(
  group?: InfraRedisCacheApi.CacheInfoRespVO | null,
) {
  const value = group?.cacheValue;
  if (value === null || value === undefined || value === '') {
    return '-';
  }
  return String(value);
}
