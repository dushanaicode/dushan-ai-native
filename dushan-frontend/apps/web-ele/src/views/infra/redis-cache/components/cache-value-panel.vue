<script lang="ts" setup>
import type { RedisCacheKeyTarget, RedisValueView } from '../data';

import type { InfraRedisCacheApi } from '#/api/infra/redis-cache';

import { computed } from 'vue';

import { JsonViewer } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';

import {
  ElAlert,
  ElButton,
  ElCard,
  ElDescriptions,
  ElDescriptionsItem,
  ElEmpty,
} from 'element-plus';

import { $t } from '#/locales';

defineOptions({ name: 'InfraRedisCacheValuePanel' });

const props = defineProps<{
  cacheValue: InfraRedisCacheApi.CacheInfoRespVO | null;
  canDelete: boolean;
  loading: boolean;
  selectedCacheKey: string;
  selectedCacheName: string;
  selectedCacheRemark: string;
  valueView: RedisValueView;
}>();

const emit = defineEmits<{
  clearCacheKey: [target: RedisCacheKeyTarget];
  refresh: [];
}>();

const hasTargetMismatch = computed(() => {
  if (!props.cacheValue) {
    return false;
  }
  return (
    !props.selectedCacheName ||
    !props.selectedCacheKey ||
    props.cacheValue.cacheName !== props.selectedCacheName ||
    props.cacheValue.cacheKey !== props.selectedCacheKey ||
    typeof props.cacheValue.dbName !== 'string' ||
    !props.cacheValue.dbName.trim()
  );
});

const activeCacheValue = computed(() => {
  if (!props.cacheValue || hasTargetMismatch.value) {
    return null;
  }
  return props.cacheValue;
});

function emitClearCacheKey() {
  if (
    !activeCacheValue.value ||
    typeof activeCacheValue.value.cacheName !== 'string' ||
    typeof activeCacheValue.value.cacheKey !== 'string' ||
    typeof activeCacheValue.value.dbName !== 'string'
  ) {
    return;
  }
  emit('clearCacheKey', {
    cacheKey: activeCacheValue.value.cacheKey,
    cacheName: activeCacheValue.value.cacheName,
    dbName: activeCacheValue.value.dbName,
  });
}
</script>

<template>
  <ElCard
    class="h-full overflow-hidden"
    :body-style="{ padding: 0, height: '100%' }"
  >
    <div v-loading="loading" class="flex h-full flex-col">
      <div v-if="hasTargetMismatch" class="p-4">
        <ElAlert
          :closable="false"
          show-icon
          :title="$t('page.infra.redisCache.valueMismatch')"
          type="error"
        />
      </div>

      <template v-else-if="activeCacheValue">
        <div
          class="flex items-center justify-between gap-3 border-b border-border bg-muted/40 px-4 py-3"
        >
          <div class="min-w-0">
            <div class="truncate font-mono text-sm font-semibold">
              {{ activeCacheValue.cacheKey }}
            </div>
            <div class="truncate text-xs text-muted-foreground">
              {{ activeCacheValue.cacheName }} / {{ selectedCacheRemark }}
            </div>
          </div>

          <div class="flex flex-shrink-0 items-center gap-2">
            <ElButton size="small" @click="emit('refresh')">
              <IconifyIcon icon="lucide:refresh-cw" class="mr-1 size-4" />
              {{ $t('infraTools.refresh') }}
            </ElButton>
            <ElButton
              v-if="canDelete"
              size="small"
              type="danger"
              @click="emitClearCacheKey"
            >
              <IconifyIcon icon="lucide:trash-2" class="mr-1 size-4" />
              {{ $t('page.infra.redisCache.delete') }}
            </ElButton>
          </div>
        </div>

        <div class="border-b border-border px-4 py-3">
          <ElDescriptions :column="2" border size="small">
            <ElDescriptionsItem :label="$t('page.infra.redisCache.groups')">
              {{ activeCacheValue.cacheName }}
            </ElDescriptionsItem>
            <ElDescriptionsItem :label="$t('page.infra.redisCache.cacheKey')">
              <span class="font-mono">{{ activeCacheValue.cacheKey }}</span>
            </ElDescriptionsItem>
          </ElDescriptions>
        </div>

        <div class="flex min-h-0 flex-1 flex-col">
          <div class="border-b border-border bg-muted/40 px-4 py-2">
            <span class="text-sm font-semibold">Value</span>
          </div>

          <div class="min-h-0 flex-1 overflow-auto p-4">
            <ElAlert
              v-if="valueView.serializationFailed"
              :closable="false"
              :title="valueView.textValue"
              show-icon
              type="warning"
            />
            <JsonViewer
              v-else-if="valueView.isJson"
              :value="valueView.jsonValue"
              boxed
              copyable
              expanded
            />
            <pre
              v-else
              class="m-0 min-h-[240px] whitespace-pre-wrap break-all rounded border border-border bg-muted/40 p-3 font-mono text-sm leading-6"
              v-text="
                valueView.textValue === '' ? '(empty)' : valueView.textValue
              "
            ></pre>
          </div>
        </div>
      </template>

      <div v-else class="flex h-full items-center justify-center">
        <ElEmpty
          :description="
            selectedCacheKey
              ? $t('page.infra.redisCache.emptyValue')
              : $t('page.infra.redisCache.selectValue')
          "
        />
      </div>
    </div>
  </ElCard>
</template>
