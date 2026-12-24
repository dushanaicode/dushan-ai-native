<script lang="ts" setup>
import type { MetricCardData, MetricItem } from '../data';

import { computed } from 'vue';

import { IconifyIcon } from '@vben/icons';

import { ElCard, ElProgress } from 'element-plus';

import { $t } from '#/locales';

import { formatCellValue, getPercentStatus } from '../data';

defineOptions({ name: 'InfraServerMetricCard' });

const props = defineProps<{
  card: MetricCardData;
}>();

const usageStatus = computed(() =>
  props.card.usage === null ? undefined : getPercentStatus(props.card.usage),
);
const secondaryStatus = computed(() =>
  props.card.secondary && props.card.secondary.usage !== null
    ? getPercentStatus(props.card.secondary.usage)
    : undefined,
);

function formatUsagePercent(usage: number) {
  return `${Number(usage.toFixed(2))}%`;
}

function formatMetricItem(item: MetricItem) {
  if (item.value === undefined || item.value === null || item.value === '') {
    return formatCellValue(item.value);
  }
  return item.suffix ? `${item.value}${item.suffix}` : String(item.value);
}
</script>

<template>
  <ElCard class="h-full" shadow="never">
    <template #header>
      <div class="flex min-h-8 items-center gap-2">
        <span
          class="flex size-9 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary"
        >
          <IconifyIcon :icon="card.icon" class="size-5" />
        </span>
        <span class="min-w-0 truncate text-base font-semibold">
          {{ card.title }}
        </span>
      </div>
    </template>

    <div class="space-y-4">
      <div class="grid gap-4 sm:grid-cols-2">
        <div class="space-y-2">
          <div class="text-sm text-muted-foreground">
            {{ card.usageLabel }}
          </div>
          <ElProgress
            v-if="card.usage !== null"
            :percentage="card.usage"
            :status="usageStatus"
            :stroke-width="10"
          >
            <template #default="{ percentage }">
              <span>{{ formatUsagePercent(percentage) }}</span>
            </template>
          </ElProgress>
          <div v-else class="text-sm text-muted-foreground">
            {{ $t('page.infra.common.unavailable') }}
          </div>
        </div>

        <div v-if="card.secondary" class="space-y-2">
          <div class="text-sm text-muted-foreground">
            {{ card.secondary.label }}
          </div>
          <ElProgress
            v-if="card.secondary.usage !== null"
            :percentage="card.secondary.usage"
            :status="secondaryStatus"
            :stroke-width="10"
          >
            <template #default="{ percentage }">
              <span>{{ formatUsagePercent(percentage) }}</span>
            </template>
          </ElProgress>
          <div v-else class="text-sm text-muted-foreground">
            {{ $t('page.infra.common.unavailable') }}
          </div>
        </div>
      </div>

      <div class="grid gap-2 sm:grid-cols-2">
        <div
          v-for="item in card.items"
          :key="item.label"
          class="rounded-md border border-border bg-muted/20 px-3 py-2"
        >
          <div class="text-xs text-muted-foreground">{{ item.label }}</div>
          <div
            :class="item.danger ? 'text-destructive' : 'text-foreground'"
            class="mt-1 truncate text-sm font-medium"
          >
            {{ formatMetricItem(item) }}
          </div>
        </div>
      </div>
    </div>
  </ElCard>
</template>
