import type {
  RedisCacheKeyRow,
  RedisCacheKeyTarget,
  RedisKeyTarget,
} from '../data';

import type { InfraRedisCacheApi } from '#/api/infra/redis-cache';
import type { PageParam, PageResult } from '#/api/types';

import { computed, onMounted, onUnmounted, ref, watch } from 'vue';

import { takeErrorMessage } from '#/api/error-feedback';
import {
  clearAllCaches,
  clearCacheByKey,
  clearCacheByName,
  deleteKey,
  getCacheKeys,
  getCacheNames,
  getCacheValue,
  getDbList,
  getKeyDetail,
  scanDbKeys,
} from '#/api/infra/redis-cache';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  buildRedisKeyTree,
  DEFAULT_SCAN_PATTERN,
  formatTtl,
  getCacheGroupRemark,
  getKeyTypeTagType,
  normalizeRedisValue,
  REDIS_CACHE_PAGE_SIZE,
  toCacheKeyRows,
} from '../data';

async function loadCachePages<T>(
  fetchPage: (params: PageParam) => Promise<PageResult<T>>,
  signal: AbortSignal,
): Promise<null | T[]> {
  const items: T[] = [];
  let page = 1;
  let total: number;
  do {
    if (signal.aborted) {
      return null;
    }
    const result = await fetchPage({ page, pageSize: REDIS_CACHE_PAGE_SIZE });
    if (signal.aborted) {
      return null;
    }
    if (result.items.length === 0) {
      break;
    }
    items.push(...result.items);
    total = result.total;
    page += 1;
  } while (items.length < total);
  return items;
}

async function loadCacheKeyScanWindow(
  fetchPage: (
    params: PageParam,
  ) => Promise<InfraRedisCacheApi.CacheKeyPageRespVO>,
  signal: AbortSignal,
): Promise<null | {
  cursor: string;
  items: string[];
  limit: number;
  truncated: boolean;
}> {
  const items: string[] = [];
  let page = 1;
  let total: number;
  let cursor: string;
  let truncated: boolean;
  let limit: number;
  do {
    if (signal.aborted) {
      return null;
    }
    const result = await fetchPage({ page, pageSize: REDIS_CACHE_PAGE_SIZE });
    if (signal.aborted) {
      return null;
    }
    cursor = result.cursor;
    truncated = result.truncated;
    limit = result.limit;
    if (result.items.length === 0) {
      break;
    }
    items.push(...result.items);
    total = result.total;
    page += 1;
  } while (items.length < total);
  return { cursor, items, limit, truncated };
}

function mergeUniqueStrings(existing: string[], incoming: string[]): string[] {
  const seen = new Set(existing);
  const merged = [...existing];
  for (const item of incoming) {
    if (!seen.has(item)) {
      seen.add(item);
      merged.push(item);
    }
  }
  return merged;
}

function abortIfPresent(controller: AbortController | null) {
  if (controller !== null) {
    controller.abort();
  }
}

export function useRedisCache() {
  const operation = useSessionOperation();
  const dbList = ref<InfraRedisCacheApi.CacheDbInfoRespVO[]>([]);
  const selectedDb = ref('');
  const searchPattern = ref(DEFAULT_SCAN_PATTERN);
  const rawKeys = ref<string[]>([]);
  const keysCursor = ref('0');
  const keysTruncated = ref(false);
  const keysLimit = ref(0);
  const loadingMoreKeys = ref(false);
  const treeData = ref<ReturnType<typeof buildRedisKeyTree>>([]);
  const keyDetail = ref<InfraRedisCacheApi.CacheKeyDetailRespVO | null>(null);
  const loadingDb = ref(false);
  const loadingKeys = ref(false);
  const loadingDetail = ref(false);

  const cacheGroups = ref<InfraRedisCacheApi.CacheInfoRespVO[]>([]);
  const selectedCacheName = ref('');
  const cacheKeyRows = ref<ReturnType<typeof toCacheKeyRows>>([]);
  const cacheKeysCursor = ref('0');
  const cacheKeysTruncated = ref(false);
  const cacheKeysLimit = ref(0);
  const loadingMoreCacheKeys = ref(false);
  const selectedCacheKey = ref('');
  const cacheValue = ref<InfraRedisCacheApi.CacheInfoRespVO | null>(null);
  const loadingCacheGroups = ref(false);
  const loadingCacheKeys = ref(false);
  const loadingCacheValue = ref(false);

  const errorMessage = ref('');

  let dbListRequestSeq = 0;
  let keysRequestSeq = 0;
  let detailRequestSeq = 0;
  let cacheGroupsRequestSeq = 0;
  let cacheKeysRequestSeq = 0;
  let cacheValueRequestSeq = 0;

  let dbListAbortController: AbortController | null = null;
  let keysAbortController: AbortController | null = null;
  let detailAbortController: AbortController | null = null;
  let cacheGroupsAbortController: AbortController | null = null;
  let cacheKeysAbortController: AbortController | null = null;
  let cacheValueAbortController: AbortController | null = null;

  function invalidateKeyDetailRequest() {
    detailRequestSeq += 1;
    abortIfPresent(detailAbortController);
    detailAbortController = null;
    keyDetail.value = null;
    loadingDetail.value = false;
  }

  function invalidateDbKeyRequests() {
    keysRequestSeq += 1;
    abortIfPresent(keysAbortController);
    keysAbortController = null;
    loadingKeys.value = false;
    loadingMoreKeys.value = false;
    rawKeys.value = [];
    keysCursor.value = '0';
    keysTruncated.value = false;
    keysLimit.value = 0;
    treeData.value = [];
    invalidateKeyDetailRequest();
  }

  function invalidateCacheValueRequest() {
    cacheValueRequestSeq += 1;
    abortIfPresent(cacheValueAbortController);
    cacheValueAbortController = null;
    cacheValue.value = null;
    loadingCacheValue.value = false;
  }

  function invalidateCacheGroupRequests() {
    cacheKeysRequestSeq += 1;
    abortIfPresent(cacheKeysAbortController);
    cacheKeysAbortController = null;
    loadingCacheKeys.value = false;
    loadingMoreCacheKeys.value = false;
    cacheKeyRows.value = [];
    cacheKeysCursor.value = '0';
    cacheKeysTruncated.value = false;
    cacheKeysLimit.value = 0;
    selectedCacheKey.value = '';
    invalidateCacheValueRequest();
  }

  watch(
    selectedDb,
    (nextDb, prevDb) => {
      if (nextDb !== prevDb) {
        invalidateDbKeyRequests();
      }
    },
    { flush: 'sync' },
  );

  watch(
    selectedCacheName,
    (nextName, prevName) => {
      if (nextName !== prevName) {
        invalidateCacheGroupRequests();
      }
    },
    { flush: 'sync' },
  );

  watch(
    selectedCacheKey,
    (nextKey, prevKey) => {
      if (nextKey !== prevKey) {
        invalidateCacheValueRequest();
      }
    },
    { flush: 'sync' },
  );

  function getDbLabel(dbName: string): string {
    const matched = dbList.value.find(
      (db: InfraRedisCacheApi.CacheDbInfoRespVO) => db.name === dbName,
    );
    return matched ? matched.label : dbName;
  }

  const currentDbLabel = computed(() => getDbLabel(selectedDb.value));

  const ttlDisplay = computed(() => formatTtl(keyDetail.value?.ttl));
  const typeTagType = computed(() =>
    getKeyTypeTagType(keyDetail.value?.keyType),
  );
  const keyValueView = computed(() =>
    normalizeRedisValue(keyDetail.value?.value),
  );

  const selectedCacheGroup = computed(() => {
    const matched = cacheGroups.value.find(
      (group) => group.cacheName === selectedCacheName.value,
    );
    return matched === undefined ? null : matched;
  });
  const selectedCacheRemark = computed(() =>
    getCacheGroupRemark(selectedCacheGroup.value),
  );
  const cacheValueView = computed(() =>
    normalizeRedisValue(cacheValue.value?.cacheValue),
  );

  function setError(error: unknown, message: string) {
    errorMessage.value = takeErrorMessage(error, message);
  }

  async function loadDbList() {
    const seq = ++dbListRequestSeq;
    abortIfPresent(dbListAbortController);
    const controller = new AbortController();
    dbListAbortController = controller;

    loadingDb.value = true;
    errorMessage.value = '';
    try {
      const list = await getDbList(controller.signal);
      if (seq !== dbListRequestSeq) {
        return;
      }
      dbList.value = list;

      const currentDbValid =
        selectedDb.value !== '' &&
        list.some(
          (db: InfraRedisCacheApi.CacheDbInfoRespVO) =>
            db.name === selectedDb.value,
        );
      if (!currentDbValid) {
        invalidateDbKeyRequests();
        const firstValidDb = list.find((db) => db.name.trim() !== '');
        selectedDb.value = firstValidDb ? firstValidDb.name : '';
      }
    } catch (error) {
      if (seq !== dbListRequestSeq || controller.signal.aborted) {
        return;
      }
      setError(error, $t('page.infra.redisCache.dbLoadFailed'));
    } finally {
      if (seq === dbListRequestSeq) {
        dbListAbortController = null;
        loadingDb.value = false;
      }
    }
  }

  async function loadKeys() {
    const targetDb = selectedDb.value;
    invalidateDbKeyRequests();
    if (!targetDb) {
      rawKeys.value = [];
      treeData.value = [];
      return;
    }

    const seq = ++keysRequestSeq;
    const controller = new AbortController();
    keysAbortController = controller;

    loadingKeys.value = true;
    errorMessage.value = '';
    try {
      const trimmedPattern = searchPattern.value.trim();
      const pattern =
        trimmedPattern === '' ? DEFAULT_SCAN_PATTERN : trimmedPattern;
      const result = await scanDbKeys(targetDb, pattern, {
        cursor: '0',
        signal: controller.signal,
      });
      if (seq !== keysRequestSeq || targetDb !== selectedDb.value) {
        return;
      }
      rawKeys.value = result.keys;
      keysCursor.value = result.cursor;
      keysTruncated.value = result.truncated;
      keysLimit.value = result.limit;
      treeData.value = buildRedisKeyTree(result.keys, targetDb);
    } catch (error) {
      if (
        seq !== keysRequestSeq ||
        targetDb !== selectedDb.value ||
        controller.signal.aborted
      ) {
        return;
      }
      rawKeys.value = [];
      keysCursor.value = '0';
      keysTruncated.value = false;
      keysLimit.value = 0;
      treeData.value = [];
      setError(error, $t('page.infra.redisCache.scanFailed'));
    } finally {
      if (seq === keysRequestSeq) {
        keysAbortController = null;
        loadingKeys.value = false;
      }
    }
  }

  async function loadMoreKeys() {
    const targetDb = selectedDb.value;
    if (
      !targetDb ||
      loadingKeys.value ||
      loadingMoreKeys.value ||
      !keysTruncated.value ||
      keysCursor.value === '0'
    ) {
      return;
    }

    const seq = ++keysRequestSeq;
    abortIfPresent(keysAbortController);
    const controller = new AbortController();
    keysAbortController = controller;

    loadingMoreKeys.value = true;
    errorMessage.value = '';
    try {
      const trimmedPattern = searchPattern.value.trim();
      const pattern =
        trimmedPattern === '' ? DEFAULT_SCAN_PATTERN : trimmedPattern;
      const result = await scanDbKeys(targetDb, pattern, {
        cursor: keysCursor.value,
        signal: controller.signal,
      });
      if (seq !== keysRequestSeq || targetDb !== selectedDb.value) {
        return;
      }
      const mergedKeys = mergeUniqueStrings(rawKeys.value, result.keys);
      rawKeys.value = mergedKeys;
      keysCursor.value = result.cursor;
      keysTruncated.value = result.truncated;
      keysLimit.value = result.limit;
      treeData.value = buildRedisKeyTree(mergedKeys, targetDb);
    } catch (error) {
      if (
        seq !== keysRequestSeq ||
        targetDb !== selectedDb.value ||
        controller.signal.aborted
      ) {
        return;
      }
      setError(error, $t('page.infra.redisCache.scanMoreFailed'));
    } finally {
      if (seq === keysRequestSeq) {
        keysAbortController = null;
        loadingMoreKeys.value = false;
      }
    }
  }

  async function handleDbChange() {
    invalidateDbKeyRequests();
    await loadKeys();
  }

  async function loadKeyDetail(dbName: string, key: string) {
    if (!dbName.trim() || !key) {
      invalidateKeyDetailRequest();
      errorMessage.value = $t('page.infra.redisCache.missingKeyTarget');
      return;
    }
    if (dbName !== selectedDb.value) {
      invalidateKeyDetailRequest();
      errorMessage.value = $t('page.infra.redisCache.connectionChanged');
      return;
    }

    const seq = ++detailRequestSeq;
    abortIfPresent(detailAbortController);
    const controller = new AbortController();
    detailAbortController = controller;

    loadingDetail.value = true;
    errorMessage.value = '';
    try {
      const detail = await getKeyDetail(dbName, key, controller.signal);
      if (seq !== detailRequestSeq || dbName !== selectedDb.value) {
        return;
      }
      if (
        !detail ||
        typeof detail.dbName !== 'string' ||
        typeof detail.key !== 'string' ||
        detail.dbName !== dbName ||
        detail.key !== key
      ) {
        keyDetail.value = null;
        errorMessage.value = $t('page.infra.redisCache.keyMismatch');
        return;
      }
      keyDetail.value = detail;
    } catch (error) {
      if (
        seq !== detailRequestSeq ||
        dbName !== selectedDb.value ||
        controller.signal.aborted
      ) {
        return;
      }
      keyDetail.value = null;
      setError(error, $t('page.infra.redisCache.detailFailed'));
    } finally {
      if (seq === detailRequestSeq) {
        detailAbortController = null;
        loadingDetail.value = false;
      }
    }
  }

  async function handleNodeClick(node: { dbName?: string; fullKey?: string }) {
    if (!node.fullKey) {
      return;
    }
    if (!node.dbName) {
      invalidateKeyDetailRequest();
      errorMessage.value = $t('page.infra.redisCache.nodeMissingDb');
      return;
    }
    await loadKeyDetail(node.dbName, node.fullKey);
  }

  async function refreshKeyDetail(target: RedisKeyTarget) {
    await loadKeyDetail(target.dbName, target.key);
  }

  async function deleteDbKey(target: RedisKeyTarget) {
    const deleted = await deleteKey(
      target.dbName,
      target.key,
      operation.config,
    );
    if (!operation.isCurrent()) return false;
    if (!deleted) {
      return false;
    }

    if (
      keyDetail.value !== null &&
      keyDetail.value.dbName === target.dbName &&
      keyDetail.value.key === target.key
    ) {
      invalidateKeyDetailRequest();
    }
    if (selectedDb.value === target.dbName) {
      await loadKeys();
    }
    return true;
  }

  async function loadCacheGroups() {
    const seq = ++cacheGroupsRequestSeq;
    abortIfPresent(cacheGroupsAbortController);
    const controller = new AbortController();
    cacheGroupsAbortController = controller;

    loadingCacheGroups.value = true;
    errorMessage.value = '';
    try {
      const loaded = await loadCachePages(
        (params) => getCacheNames(params, controller.signal),
        controller.signal,
      );
      if (loaded === null || seq !== cacheGroupsRequestSeq) {
        return;
      }
      cacheGroups.value = loaded;

      const currentGroupValid =
        selectedCacheName.value !== '' &&
        cacheGroups.value.some(
          (group) =>
            group.cacheName === selectedCacheName.value &&
            typeof group.dbName === 'string' &&
            group.dbName.trim().length > 0,
        );
      if (!currentGroupValid) {
        invalidateCacheGroupRequests();
        const firstValidGroup = cacheGroups.value.find(
          (group) =>
            typeof group.cacheName === 'string' &&
            group.cacheName.trim().length > 0 &&
            typeof group.dbName === 'string' &&
            group.dbName.trim().length > 0,
        );
        selectedCacheName.value =
          firstValidGroup && typeof firstValidGroup.cacheName === 'string'
            ? firstValidGroup.cacheName
            : '';
      }
    } catch (error) {
      if (seq !== cacheGroupsRequestSeq || controller.signal.aborted) {
        return;
      }
      setError(error, $t('page.infra.redisCache.groupsFailed'));
    } finally {
      if (seq === cacheGroupsRequestSeq) {
        cacheGroupsAbortController = null;
        loadingCacheGroups.value = false;
      }
    }
  }

  async function loadCacheKeys() {
    const targetGroup = selectedCacheName.value;
    invalidateCacheGroupRequests();
    if (!targetGroup) {
      return;
    }

    const group = cacheGroups.value.find(
      (item) => item.cacheName === targetGroup,
    );
    const targetDbName =
      group !== undefined &&
      typeof group.dbName === 'string' &&
      group.dbName.trim().length > 0
        ? group.dbName
        : '';
    if (!targetDbName) {
      errorMessage.value = $t('page.infra.redisCache.missingKeyListDb');
      return;
    }

    const seq = ++cacheKeysRequestSeq;
    const controller = new AbortController();
    cacheKeysAbortController = controller;

    loadingCacheKeys.value = true;
    errorMessage.value = '';
    try {
      const scanWindow = await loadCacheKeyScanWindow(
        (params) =>
          getCacheKeys(
            {
              ...params,
              cursor: '0',
              keyPrefix: targetGroup,
            },
            controller.signal,
          ),
        controller.signal,
      );
      if (
        scanWindow === null ||
        seq !== cacheKeysRequestSeq ||
        targetGroup !== selectedCacheName.value
      ) {
        return;
      }
      const latestGroup = cacheGroups.value.find(
        (item) => item.cacheName === targetGroup,
      );
      if (
        latestGroup === undefined ||
        typeof latestGroup.dbName !== 'string' ||
        latestGroup.dbName !== targetDbName
      ) {
        cacheKeyRows.value = [];
        cacheKeysCursor.value = '0';
        cacheKeysTruncated.value = false;
        cacheKeysLimit.value = 0;
        errorMessage.value = $t('page.infra.redisCache.groupDbChanged');
        return;
      }
      cacheKeyRows.value = toCacheKeyRows(
        scanWindow.items,
        targetGroup,
        targetDbName,
      );
      cacheKeysCursor.value = scanWindow.cursor;
      cacheKeysTruncated.value = scanWindow.truncated;
      cacheKeysLimit.value = scanWindow.limit;
    } catch (error) {
      if (
        seq !== cacheKeysRequestSeq ||
        targetGroup !== selectedCacheName.value ||
        controller.signal.aborted
      ) {
        return;
      }
      cacheKeyRows.value = [];
      cacheKeysCursor.value = '0';
      cacheKeysTruncated.value = false;
      cacheKeysLimit.value = 0;
      setError(error, $t('page.infra.redisCache.keysFailed'));
    } finally {
      if (seq === cacheKeysRequestSeq) {
        cacheKeysAbortController = null;
        loadingCacheKeys.value = false;
      }
    }
  }

  async function loadMoreCacheKeys() {
    const targetGroup = selectedCacheName.value;
    if (
      !targetGroup ||
      loadingCacheKeys.value ||
      loadingMoreCacheKeys.value ||
      !cacheKeysTruncated.value ||
      cacheKeysCursor.value === '0'
    ) {
      return;
    }
    const group = cacheGroups.value.find(
      (item) => item.cacheName === targetGroup,
    );
    const targetDbName =
      group !== undefined &&
      typeof group.dbName === 'string' &&
      group.dbName.trim().length > 0
        ? group.dbName
        : '';
    if (!targetDbName) {
      errorMessage.value = $t('page.infra.redisCache.missingNextDb');
      return;
    }

    const seq = ++cacheKeysRequestSeq;
    abortIfPresent(cacheKeysAbortController);
    const controller = new AbortController();
    cacheKeysAbortController = controller;

    loadingMoreCacheKeys.value = true;
    errorMessage.value = '';
    try {
      const scanWindow = await loadCacheKeyScanWindow(
        (params) =>
          getCacheKeys(
            {
              ...params,
              cursor: cacheKeysCursor.value,
              keyPrefix: targetGroup,
            },
            controller.signal,
          ),
        controller.signal,
      );
      if (
        scanWindow === null ||
        seq !== cacheKeysRequestSeq ||
        targetGroup !== selectedCacheName.value
      ) {
        return;
      }
      const mergedKeys = mergeUniqueStrings(
        cacheKeyRows.value.map((row) => row.key),
        scanWindow.items,
      );
      cacheKeyRows.value = toCacheKeyRows(
        mergedKeys,
        targetGroup,
        targetDbName,
      );
      cacheKeysCursor.value = scanWindow.cursor;
      cacheKeysTruncated.value = scanWindow.truncated;
      cacheKeysLimit.value = scanWindow.limit;
    } catch (error) {
      if (
        seq !== cacheKeysRequestSeq ||
        targetGroup !== selectedCacheName.value ||
        controller.signal.aborted
      ) {
        return;
      }
      setError(error, $t('page.infra.redisCache.moreKeysFailed'));
    } finally {
      if (seq === cacheKeysRequestSeq) {
        cacheKeysAbortController = null;
        loadingMoreCacheKeys.value = false;
      }
    }
  }

  async function handleCacheNameClick(
    group: InfraRedisCacheApi.CacheInfoRespVO,
  ) {
    if (typeof group.cacheName !== 'string' || !group.cacheName.trim()) {
      errorMessage.value = $t('page.infra.redisCache.missingGroupId');
      return;
    }
    if (typeof group.dbName !== 'string' || !group.dbName.trim()) {
      errorMessage.value = $t('page.infra.redisCache.missingGroupDb');
      return;
    }
    selectedCacheName.value = group.cacheName;
    await loadCacheKeys();
  }

  async function loadSelectedCacheValue() {
    const targetGroup = selectedCacheName.value;
    const targetKey = selectedCacheKey.value;
    if (!targetGroup || !targetKey) {
      invalidateCacheValueRequest();
      return;
    }
    const group = selectedCacheGroup.value;
    const targetDbName =
      group !== null &&
      typeof group.dbName === 'string' &&
      group.dbName.trim().length > 0
        ? group.dbName
        : '';
    if (!targetDbName) {
      invalidateCacheValueRequest();
      errorMessage.value = $t('page.infra.redisCache.missingValueDb');
      return;
    }

    const seq = ++cacheValueRequestSeq;
    abortIfPresent(cacheValueAbortController);
    const controller = new AbortController();
    cacheValueAbortController = controller;

    loadingCacheValue.value = true;
    errorMessage.value = '';
    try {
      const loaded = await getCacheValue(
        targetGroup,
        targetKey,
        controller.signal,
      );
      if (
        seq !== cacheValueRequestSeq ||
        targetGroup !== selectedCacheName.value ||
        targetKey !== selectedCacheKey.value
      ) {
        return;
      }
      if (
        !loaded ||
        loaded.cacheName !== targetGroup ||
        loaded.cacheKey !== targetKey ||
        typeof loaded.dbName !== 'string' ||
        loaded.dbName !== targetDbName
      ) {
        cacheValue.value = null;
        errorMessage.value = $t('page.infra.redisCache.valueTargetMismatch');
        return;
      }
      cacheValue.value = loaded;
    } catch (error) {
      if (
        seq !== cacheValueRequestSeq ||
        targetGroup !== selectedCacheName.value ||
        targetKey !== selectedCacheKey.value ||
        controller.signal.aborted
      ) {
        return;
      }
      cacheValue.value = null;
      setError(error, $t('page.infra.redisCache.valueFailed'));
    } finally {
      if (seq === cacheValueRequestSeq) {
        cacheValueAbortController = null;
        loadingCacheValue.value = false;
      }
    }
  }

  async function handleCacheKeyClick(row: RedisCacheKeyRow) {
    if (!row.key) {
      errorMessage.value = $t('page.infra.redisCache.missingValueKey');
      return;
    }
    if (
      typeof row.cacheName !== 'string' ||
      !row.cacheName.trim() ||
      typeof row.dbName !== 'string' ||
      !row.dbName.trim()
    ) {
      invalidateCacheValueRequest();
      errorMessage.value = $t('page.infra.redisCache.missingValueTarget');
      return;
    }
    const group = selectedCacheGroup.value;
    if (
      row.cacheName !== selectedCacheName.value ||
      group === null ||
      group.dbName !== row.dbName
    ) {
      invalidateCacheValueRequest();
      errorMessage.value = $t('page.infra.redisCache.groupChanged');
      return;
    }
    selectedCacheKey.value = row.key;
    await loadSelectedCacheValue();
  }

  async function refreshCacheValue() {
    await loadSelectedCacheValue();
  }

  async function clearCacheGroup(cacheName: string): Promise<number> {
    const deletedCount = await clearCacheByName(cacheName, operation.config);
    if (!operation.isCurrent()) return deletedCount;
    if (selectedCacheName.value === cacheName) {
      await loadCacheKeys();
    }
    return deletedCount;
  }

  async function clearCacheKeyTarget(
    target: RedisCacheKeyTarget,
  ): Promise<number> {
    const deletedCount = await clearCacheByKey(
      target.dbName,
      target.cacheKey,
      operation.config,
    );
    if (!operation.isCurrent()) return deletedCount;
    if (
      selectedCacheName.value === target.cacheName &&
      selectedCacheKey.value === target.cacheKey
    ) {
      invalidateCacheValueRequest();
    }
    if (selectedCacheName.value === target.cacheName) {
      await loadCacheKeys();
    }
    return deletedCount;
  }

  async function clearCurrentDbCaches(dbName: string) {
    await clearAllCaches(dbName, 'CLEAR', operation.config);
    if (!operation.isCurrent()) return;
    if (selectedDb.value === dbName) {
      invalidateKeyDetailRequest();
    }
    if (cacheValue.value !== null && cacheValue.value.dbName === dbName) {
      invalidateCacheValueRequest();
    }
    await Promise.all([
      selectedDb.value === dbName ? loadKeys() : Promise.resolve(),
      loadCacheKeys(),
    ]);
  }

  async function refreshAll() {
    await Promise.all([loadDbList(), loadCacheGroups()]);
    await Promise.all([loadKeys(), loadCacheKeys()]);
  }

  onMounted(() => {
    void refreshAll();
  });

  onUnmounted(() => {
    abortIfPresent(dbListAbortController);
    abortIfPresent(keysAbortController);
    abortIfPresent(detailAbortController);
    abortIfPresent(cacheGroupsAbortController);
    abortIfPresent(cacheKeysAbortController);
    abortIfPresent(cacheValueAbortController);
  });

  return {
    cacheGroups,
    cacheKeyRows,
    cacheKeysCursor,
    cacheKeysLimit,
    cacheKeysTruncated,
    cacheValue,
    cacheValueView,
    clearCacheGroup,
    clearCacheKeyTarget,
    clearCurrentDbCaches,
    currentDbLabel,
    dbList,
    deleteDbKey,
    errorMessage,
    getDbLabel,
    handleCacheKeyClick,
    handleCacheNameClick,
    handleDbChange,
    handleNodeClick,
    keyDetail,
    keyValueView,
    keysCursor,
    keysLimit,
    keysTruncated,
    loadCacheGroups,
    loadCacheKeys,
    loadKeys,
    loadMoreCacheKeys,
    loadMoreKeys,
    loadingCacheGroups,
    loadingCacheKeys,
    loadingCacheValue,
    loadingDb,
    loadingDetail,
    loadingKeys,
    loadingMoreCacheKeys,
    loadingMoreKeys,
    rawKeys,
    refreshAll,
    refreshCacheValue,
    refreshKeyDetail,
    searchPattern,
    selectedCacheGroup,
    selectedCacheKey,
    selectedCacheName,
    selectedCacheRemark,
    selectedDb,
    ttlDisplay,
    treeData,
    typeTagType,
  };
}
