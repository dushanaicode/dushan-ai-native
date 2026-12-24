<script lang="ts" setup>
import type { RedisKeyTagType, RedisKeyTarget, RedisValueView } from '../data';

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
  ElTag,
} from 'element-plus';

import { $t } from '#/locales';

defineOptions({ name: 'InfraRedisCacheKeyDetailPanel' });

const props = defineProps<{
  canDelete: boolean;
  dbLabel: string;
  detail: InfraRedisCacheApi.CacheKeyDetailRespVO | null;
  loading: boolean;
  selectedDb: string;
  ttlDisplay: string;
  typeTagType: RedisKeyTagType;
  valueView: RedisValueView;
}>();

const emit = defineEmits<{
  delete: [target: RedisKeyTarget];
  refresh: [target: RedisKeyTarget];
}>();

const hasTargetMismatch = computed(() => {
  if (!props.detail) {
    return false;
  }
  return !props.selectedDb || props.detail.dbName !== props.selectedDb;
});

const activeDetail = computed(() => {
  if (!props.detail || hasTargetMismatch.value) {
    return null;
  }
  return props.detail;
});

const mismatchDescription = computed(() => {
  if (!props.detail) {
    return '';
  }
  const currentDbText =
    props.selectedDb === ''
      ? $t('page.infra.redisCache.notSelected')
      : props.selectedDb;
  return $t('page.infra.redisCache.connectionMismatch', [
    currentDbText,
    props.detail.dbName,
  ]);
});

function emitDelete() {
  if (!activeDetail.value) {
    return;
  }
  emit('delete', {
    dbName: activeDetail.value.dbName,
    key: activeDetail.value.key,
  });
}

function emitRefresh() {
  if (!activeDetail.value) {
    return;
  }
  emit('refresh', {
    dbName: activeDetail.value.dbName,
    key: activeDetail.value.key,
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
          :title="mismatchDescription"
          show-icon
          type="error"
        />
      </div>

      <template v-else-if="activeDetail">
        <div
          class="flex items-center justify-between gap-3 border-b border-border bg-muted/40 px-4 py-3"
        >
          <div class="flex min-w-0 flex-1 items-center gap-2">
            <ElTag :type="typeTagType" class="font-semibold uppercase">
              {{ activeDetail.keyType }}
            </ElTag>
            <span
              class="truncate font-mono text-sm font-medium"
              :title="activeDetail.key"
            >
              {{ activeDetail.key }}
            </span>
          </div>

          <div class="flex flex-shrink-0 items-center gap-2">
            <ElButton size="small" @click="emitRefresh">
              <IconifyIcon icon="lucide:refresh-cw" class="mr-1 size-4" />
              {{ $t('infraTools.refresh') }}
            </ElButton>
            <ElButton
              v-if="canDelete"
              size="small"
              type="danger"
              @click="emitDelete"
            >
              <IconifyIcon icon="lucide:trash-2" class="mr-1 size-4" />
              {{ $t('page.infra.redisCache.delete') }}
            </ElButton>
          </div>
        </div>

        <div class="border-b border-border px-4 py-3">
          <ElDescriptions :column="4" border size="small">
            <ElDescriptionsItem label="DB">
              {{ dbLabel }}
            </ElDescriptionsItem>
            <ElDescriptionsItem :label="$t('page.infra.redisCache.type')">
              <ElTag :type="typeTagType" size="small">
                {{ activeDetail.keyType }}
              </ElTag>
            </ElDescriptionsItem>
            <ElDescriptionsItem label="TTL">
              <span
                :class="{
                  'font-semibold text-destructive':
                    activeDetail.ttl > 0 && activeDetail.ttl < 60,
                }"
              >
                {{ ttlDisplay }}
              </span>
            </ElDescriptionsItem>
            <ElDescriptionsItem :label="$t('page.infra.redisCache.elements')">
              {{ activeDetail.size ?? '-' }}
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
          :description="$t('page.infra.redisCache.selectKeyForDetails')"
        />
      </div>
    </div>
  </ElCard>
</template>
