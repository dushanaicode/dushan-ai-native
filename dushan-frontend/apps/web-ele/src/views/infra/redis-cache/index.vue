<script lang="ts" setup>
import type {
  RedisCacheKeyRow,
  RedisCacheKeyTarget,
  RedisKeyTarget,
} from './data';

import type { InfraRedisCacheApi } from '#/api/infra/redis-cache';

import { computed, onUnmounted, ref, watch } from 'vue';

import { useAccess } from '@vben/access';
import { confirm, Page, prompt } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';

import {
  ElAlert,
  ElButton,
  ElDropdown,
  ElDropdownItem,
  ElDropdownMenu,
  ElLoading,
  ElMessage,
  ElTabPane,
  ElTabs,
} from 'element-plus';

import { notifyError } from '#/api/error-feedback';
import { cleanupPreset, getCleanupPresets } from '#/api/infra/redis-cache';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import CacheGroupPanel from './components/cache-group-panel.vue';
import CacheValuePanel from './components/cache-value-panel.vue';
import KeyDetailPanel from './components/key-detail-panel.vue';
import KeyTreePanel from './components/key-tree-panel.vue';
import { useRedisCache } from './composables/use-redis-cache';
import { CACHE_DELETE_PERMISSION } from './data';

defineOptions({ name: 'InfraRedisCache' });

const operation = useSessionOperation();

const activeTab = ref('db');
const refreshing = ref(false);

const { hasAccessByCodes } = useAccess();
const canDelete = computed(() => hasAccessByCodes([CACHE_DELETE_PERMISSION]));
const presets = ref<InfraRedisCacheApi.CleanupPreset[]>([]);
const presetsDbName = ref('');
let presetsRequestSeq = 0;
let presetsAbortController: AbortController | null = null;

const {
  cacheGroups,
  cacheKeyRows,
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
} = useRedisCache();

watch(
  selectedDb,
  async (dbName) => {
    const seq = ++presetsRequestSeq;
    if (presetsAbortController !== null) {
      presetsAbortController.abort();
      presetsAbortController = null;
    }
    presets.value = [];
    presetsDbName.value = '';
    if (!dbName) return;
    const controller = new AbortController();
    presetsAbortController = controller;
    try {
      const loaded = await getCleanupPresets(dbName, controller.signal);
      if (seq !== presetsRequestSeq || dbName !== selectedDb.value) {
        return;
      }
      presets.value = loaded;
      presetsDbName.value = dbName;
    } catch (error) {
      if (
        seq !== presetsRequestSeq ||
        dbName !== selectedDb.value ||
        controller.signal.aborted
      ) {
        return;
      }
      notifyError(error);
    } finally {
      if (seq === presetsRequestSeq) {
        presetsAbortController = null;
      }
    }
  },
  { immediate: true },
);

onUnmounted(() => {
  if (presetsAbortController !== null) {
    presetsAbortController.abort();
    presetsAbortController = null;
  }
});

async function confirmCacheAction(
  content: string,
  title: string,
  confirmText: string,
  icon: 'info' | 'warning' = 'warning',
) {
  return confirm({
    cancelText: $t('page.infra.redisCache.cancel'),
    confirmText,
    content,
    icon,
    title,
  }).then(
    () => true,
    () => false,
  );
}

async function confirmClearKeyword(
  content: string,
  title: string,
  confirmText: string,
) {
  return prompt<string>({
    beforeClose({ isConfirm, value }) {
      if (!isConfirm) {
        return true;
      }
      if (value !== 'CLEAR') {
        ElMessage.warning($t('page.infra.redisCache.enterClear'));
        return false;
      }
      return true;
    },
    cancelText: $t('page.infra.redisCache.cancel'),
    componentProps: {
      placeholder: $t('page.infra.redisCache.enterClear'),
    },
    confirmText,
    content,
    defaultValue: '',
    icon: 'warning',
    title,
  }).then(
    () => true,
    () => false,
  );
}

async function handlePreset(code: InfraRedisCacheApi.CleanupPreset['code']) {
  if (!operation.isCurrent()) return;
  if (!ensureDeleteAccess()) return;
  const targetDb = selectedDb.value;
  if (!targetDb || presetsDbName.value !== targetDb) {
    ElMessage.warning($t('page.infra.redisCache.presetNotReady'));
    return;
  }
  const preset = presets.value.find((item) => item.code === code);
  if (!preset || !preset.available) return;
  const targetDbLabel = getDbLabel(targetDb);
  const description = $t('page.infra.redisCache.connectionDescription', [
    targetDbLabel,
    preset.description,
  ]);
  const confirmed = await (preset.highRisk
    ? confirmClearKeyword(
        $t('page.infra.redisCache.confirmClear', [description]),
        preset.title,
        $t('page.infra.redisCache.clear'),
      )
    : confirmCacheAction(
        description,
        preset.title,
        $t('page.infra.redisCache.clear'),
        'info',
      ));
  if (!confirmed || !operation.isCurrent()) {
    return;
  }
  if (selectedDb.value !== targetDb || presetsDbName.value !== targetDb) {
    ElMessage.warning($t('page.infra.redisCache.clearCancelled'));
    return;
  }
  try {
    await runDangerAction(
      $t('page.infra.redisCache.clearingSelection'),
      async () => {
        await cleanupPreset(
          preset.code,
          targetDb,
          preset.highRisk ? 'CLEAR' : undefined,
          operation.config,
        );
        if (!operation.isCurrent()) return;
        await refreshAll();
      },
      $t('page.infra.redisCache.presetCleared'),
    );
  } catch (error) {
    if (!operation.isCurrent()) return;
    notifyError(error);
  }
}

async function handleRefreshAll() {
  refreshing.value = true;
  try {
    await refreshAll();
  } finally {
    refreshing.value = false;
  }
}

async function runDangerAction(
  loadingText: string,
  action: () => Promise<unknown>,
  successText: string,
) {
  if (!operation.isCurrent()) return;
  const loading = ElLoading.service({
    fullscreen: true,
    text: loadingText,
  });

  try {
    const result = await action();
    if (!operation.isCurrent()) return;
    if (result === false) {
      throw new Error('danger action returned false');
    }
    ElMessage.success(successText);
  } finally {
    loading.close();
  }
}

function ensureDeleteAccess() {
  if (canDelete.value) {
    return true;
  }
  ElMessage.warning($t('page.infra.redisCache.noPermission'));
  return false;
}

function isCurrentKeyDetailTarget(target: RedisKeyTarget) {
  return (
    selectedDb.value === target.dbName &&
    keyDetail.value !== null &&
    keyDetail.value.dbName === target.dbName &&
    keyDetail.value.key === target.key
  );
}

async function handleDeleteDbKey(target: RedisKeyTarget) {
  if (!operation.isCurrent()) return;
  if (!ensureDeleteAccess()) {
    return;
  }
  if (!target.dbName.trim() || !target.key) {
    ElMessage.error($t('page.infra.redisCache.missingDeleteTarget'));
    return;
  }
  if (!isCurrentKeyDetailTarget(target)) {
    ElMessage.warning($t('page.infra.redisCache.targetChanged'));
    return;
  }

  const targetDbLabel = getDbLabel(target.dbName);
  const confirmed = await confirmCacheAction(
    $t('page.infra.redisCache.confirmDeleteKey', [targetDbLabel, target.key]),
    $t('page.infra.redisCache.deleteKey'),
    $t('page.infra.redisCache.delete'),
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }
  if (!isCurrentKeyDetailTarget(target)) {
    ElMessage.warning($t('page.infra.redisCache.deleteCancelled'));
    return;
  }

  try {
    await runDangerAction(
      $t('page.infra.redisCache.deleting', [target.key]),
      () => deleteDbKey(target),
      $t('page.infra.redisCache.keyDeleted'),
    );
  } catch (error) {
    if (!operation.isCurrent()) return;
    notifyError(error, $t('page.infra.redisCache.deleteFailed'));
  }
}

async function handleClearCacheName(row: InfraRedisCacheApi.CacheInfoRespVO) {
  if (!operation.isCurrent()) return;
  if (!ensureDeleteAccess()) {
    return;
  }

  if (typeof row.cacheName !== 'string' || !row.cacheName.trim()) {
    ElMessage.error($t('page.infra.redisCache.missingGroupName'));
    return;
  }
  if (typeof row.dbName !== 'string' || !row.dbName.trim()) {
    ElMessage.error($t('page.infra.redisCache.missingClearDb'));
    return;
  }

  const targetCacheName = row.cacheName;
  const targetDbLabel = getDbLabel(row.dbName);
  const initialSelectedName = selectedCacheName.value;

  const confirmed = await confirmCacheAction(
    $t('page.infra.redisCache.confirmClearGroup', [
      targetDbLabel,
      targetCacheName,
    ]),
    $t('page.infra.redisCache.clearGroup'),
    $t('page.infra.redisCache.clear'),
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }
  if (selectedCacheName.value !== initialSelectedName) {
    ElMessage.warning($t('page.infra.redisCache.groupClearCancelled'));
    return;
  }

  try {
    const loading = ElLoading.service({
      fullscreen: true,
      text: $t('page.infra.redisCache.clearingGroup', [targetCacheName]),
    });
    try {
      const deletedCount = await clearCacheGroup(targetCacheName);
      if (!operation.isCurrent()) return;
      if (deletedCount === 0) {
        ElMessage.warning($t('page.infra.redisCache.groupEmpty'));
      } else {
        ElMessage.success(
          $t('page.infra.redisCache.groupCleared', [deletedCount]),
        );
      }
    } finally {
      loading.close();
    }
  } catch (error) {
    if (!operation.isCurrent()) return;
    notifyError(error, $t('page.infra.redisCache.clearGroupFailed'));
  }
}

async function confirmAndClearCacheKey(
  target: RedisCacheKeyTarget,
  verifySelectedKey: boolean,
) {
  if (!operation.isCurrent()) return;
  const targetDbLabel = getDbLabel(target.dbName);
  const confirmed = await confirmCacheAction(
    $t('page.infra.redisCache.confirmDeleteCacheKey', [
      targetDbLabel,
      target.cacheName,
      target.cacheKey,
    ]),
    $t('page.infra.redisCache.deleteCacheKey'),
    $t('page.infra.redisCache.delete'),
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }

  const currentGroup = selectedCacheGroup.value;
  const groupChanged =
    selectedCacheName.value !== target.cacheName ||
    currentGroup === null ||
    currentGroup.dbName !== target.dbName;
  const detailChanged =
    verifySelectedKey &&
    (selectedCacheKey.value !== target.cacheKey ||
      cacheValue.value === null ||
      cacheValue.value.cacheName !== target.cacheName ||
      cacheValue.value.cacheKey !== target.cacheKey ||
      cacheValue.value.dbName !== target.dbName);
  if (groupChanged || detailChanged) {
    ElMessage.warning($t('page.infra.redisCache.deleteCancelled'));
    return;
  }

  try {
    const loading = ElLoading.service({
      fullscreen: true,
      text: $t('page.infra.redisCache.deleting', [target.cacheKey]),
    });
    try {
      const deletedCount = await clearCacheKeyTarget(target);
      if (!operation.isCurrent()) return;
      if (deletedCount === 0) {
        ElMessage.warning($t('page.infra.redisCache.keyNotFound'));
      } else {
        ElMessage.success($t('page.infra.redisCache.cacheKeyDeleted'));
      }
    } finally {
      loading.close();
    }
  } catch (error) {
    if (!operation.isCurrent()) return;
    notifyError(error, $t('page.infra.redisCache.cacheDeleteFailed'));
  }
}

async function handleClearCacheKeyRow(row: RedisCacheKeyRow) {
  if (!ensureDeleteAccess()) {
    return;
  }
  if (!row.key) {
    ElMessage.warning($t('page.infra.redisCache.selectKey'));
    return;
  }
  if (
    typeof row.cacheName !== 'string' ||
    !row.cacheName.trim() ||
    typeof row.dbName !== 'string' ||
    !row.dbName.trim()
  ) {
    ElMessage.error($t('page.infra.redisCache.missingCacheTarget'));
    return;
  }
  const group = selectedCacheGroup.value;
  if (
    row.cacheName !== selectedCacheName.value ||
    group === null ||
    group.dbName !== row.dbName
  ) {
    ElMessage.warning($t('page.infra.redisCache.groupChanged'));
    return;
  }

  await confirmAndClearCacheKey(
    {
      cacheKey: row.key,
      cacheName: row.cacheName,
      dbName: row.dbName,
    },
    false,
  );
}

async function handleClearCacheKeyDetail(target: RedisCacheKeyTarget) {
  if (!ensureDeleteAccess()) {
    return;
  }
  if (!target.dbName.trim() || !target.cacheName.trim() || !target.cacheKey) {
    ElMessage.error($t('page.infra.redisCache.incompleteTarget'));
    return;
  }
  if (
    selectedCacheName.value !== target.cacheName ||
    selectedCacheKey.value !== target.cacheKey ||
    cacheValue.value === null ||
    cacheValue.value.cacheName !== target.cacheName ||
    cacheValue.value.cacheKey !== target.cacheKey ||
    cacheValue.value.dbName !== target.dbName
  ) {
    ElMessage.warning($t('page.infra.redisCache.cacheTargetChanged'));
    return;
  }

  await confirmAndClearCacheKey(target, true);
}

async function handleClearAll() {
  if (!operation.isCurrent()) return;
  if (!ensureDeleteAccess()) {
    return;
  }
  const targetDb = selectedDb.value;
  if (!targetDb.trim()) {
    ElMessage.warning($t('page.infra.redisCache.selectTargetDb'));
    return;
  }
  const targetDbLabel = getDbLabel(targetDb);

  const confirmed = await confirmClearKeyword(
    $t('page.infra.redisCache.confirmFlush', [targetDbLabel]),
    $t('page.infra.redisCache.flushTitle'),
    $t('page.infra.redisCache.flush'),
  );
  if (!confirmed || !operation.isCurrent()) {
    return;
  }
  if (selectedDb.value !== targetDb) {
    ElMessage.warning($t('page.infra.redisCache.flushCancelled'));
    return;
  }

  try {
    await runDangerAction(
      $t('page.infra.redisCache.flushing', [targetDbLabel]),
      () => clearCurrentDbCaches(targetDb),
      $t('page.infra.redisCache.flushed'),
    );
  } catch (error) {
    if (!operation.isCurrent()) return;
    notifyError(error, $t('page.infra.redisCache.flushFailed'));
  }
}
</script>

<template>
  <Page auto-content-height>
    <div class="space-y-4 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <h2 class="text-lg font-semibold text-foreground">
            {{ $t('page.infra.redisCache.title') }}
          </h2>
          <div class="text-sm text-muted-foreground">
            {{ $t('page.infra.redisCache.warning') }}
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <ElButton
            v-if="canDelete"
            type="success"
            :disabled="
              refreshing ||
              !selectedDb ||
              presetsDbName !== selectedDb ||
              !presets.some(
                (item) => item.code === 'business' && item.available,
              )
            "
            @click="handlePreset('business')"
          >
            {{ $t('page.infra.redisCache.clearRebuildable') }}
          </ElButton>
          <ElDropdown v-if="canDelete" @command="handlePreset">
            <ElButton
              :disabled="
                refreshing || !selectedDb || presetsDbName !== selectedDb
              "
            >
              {{ $t('page.infra.redisCache.highRisk') }}
            </ElButton>
            <template #dropdown>
              <ElDropdownMenu>
                <ElDropdownItem
                  v-for="preset in presets.filter((item) => item.highRisk)"
                  :key="preset.code"
                  :command="preset.code"
                  :disabled="!preset.available"
                >
                  {{ preset.title }}
                </ElDropdownItem>
              </ElDropdownMenu>
            </template>
          </ElDropdown>
          <ElButton
            v-if="canDelete"
            :disabled="refreshing || !selectedDb"
            type="danger"
            @click="handleClearAll"
          >
            <IconifyIcon icon="lucide:database-zap" class="mr-1 size-4" />
            {{ $t('page.infra.redisCache.flushDb') }}
          </ElButton>
          <ElButton
            :loading="refreshing"
            type="primary"
            @click="handleRefreshAll"
          >
            <IconifyIcon icon="lucide:refresh-cw" class="mr-1 size-4" />
            {{ $t('infraTools.refresh') }}
          </ElButton>
        </div>
      </div>

      <ElAlert
        v-if="errorMessage"
        :closable="false"
        :title="errorMessage"
        show-icon
        type="error"
      />

      <ElTabs v-model="activeTab">
        <ElTabPane :label="$t('page.infra.redisCache.browse')" name="db">
          <div
            class="grid h-[calc(100vh-260px)] min-h-[560px] grid-cols-1 gap-4 lg:grid-cols-[380px_1fr]"
          >
            <KeyTreePanel
              v-model:search-pattern="searchPattern"
              v-model:selected-db="selectedDb"
              :db-list="dbList"
              :loading-db="loadingDb"
              :loading-keys="loadingKeys"
              :loading-more="loadingMoreKeys"
              :raw-keys-count="rawKeys.length"
              :tree-data="treeData"
              :truncated="keysTruncated"
              @db-change="handleDbChange"
              @load-more="loadMoreKeys"
              @node-click="handleNodeClick"
              @refresh="handleRefreshAll"
              @search="loadKeys"
            />

            <KeyDetailPanel
              :can-delete="canDelete"
              :db-label="currentDbLabel"
              :detail="keyDetail"
              :loading="loadingDetail"
              :selected-db="selectedDb"
              :ttl-display="ttlDisplay"
              :type-tag-type="typeTagType"
              :value-view="keyValueView"
              @delete="handleDeleteDbKey"
              @refresh="refreshKeyDetail"
            />
          </div>
        </ElTabPane>

        <ElTabPane :label="$t('page.infra.redisCache.groups')" name="group">
          <div
            class="grid h-[calc(100vh-260px)] min-h-[560px] grid-cols-1 gap-4 2xl:grid-cols-[minmax(0,1fr)_520px]"
          >
            <CacheGroupPanel
              :cache-groups="cacheGroups"
              :cache-key-rows="cacheKeyRows"
              :can-delete="canDelete"
              :loading-cache-groups="loadingCacheGroups"
              :loading-cache-keys="loadingCacheKeys"
              :loading-more-cache-keys="loadingMoreCacheKeys"
              :selected-cache-key="selectedCacheKey"
              :selected-cache-name="selectedCacheName"
              :truncated="cacheKeysTruncated"
              @cache-key-click="handleCacheKeyClick"
              @cache-name-click="handleCacheNameClick"
              @clear-cache-key="handleClearCacheKeyRow"
              @clear-cache-name="handleClearCacheName"
              @load-more-cache-keys="loadMoreCacheKeys"
              @refresh-cache-groups="loadCacheGroups"
              @refresh-cache-keys="loadCacheKeys"
            />

            <CacheValuePanel
              :cache-value="cacheValue"
              :can-delete="canDelete"
              :loading="loadingCacheValue"
              :selected-cache-key="selectedCacheKey"
              :selected-cache-name="selectedCacheName"
              :selected-cache-remark="selectedCacheRemark"
              :value-view="cacheValueView"
              @clear-cache-key="handleClearCacheKeyDetail"
              @refresh="refreshCacheValue"
            />
          </div>
        </ElTabPane>
      </ElTabs>
    </div>
  </Page>
</template>
