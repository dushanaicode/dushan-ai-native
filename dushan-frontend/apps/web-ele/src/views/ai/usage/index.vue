<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiUsageApi } from '#/api/ai/usage';

import { onScopeDispose, shallowRef } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { getUsagePage, getUsageSummary } from '#/api/ai/usage';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';

defineOptions({ name: 'AiUsage' });
const { hasAccessByCodes } = useAccess();
const operation = useSessionOperation();
const summary = shallowRef<AiUsageApi.UsageSummary>();
let controller = new AbortController();
onScopeDispose(() => controller.abort());
const [Grid] = useVbenVxeGrid<AiUsageApi.Usage>({
  formOptions: {
    schema: useGridFormSchema(),
    commonConfig: { labelWidth: 102 },
    wrapperClass: 'grid-cols-1 lg:grid-cols-2 xl:grid-cols-[2fr_1fr_1fr_auto]',
    showCollapseButton: false,
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      ajax: {
        query: async ({ page }, { period, userId, modelId }) => {
          controller.abort();
          controller = new AbortController();
          const config = { ...operation.config, signal: controller.signal };
          const [startTime, endTime] = period;
          const filters = {
            startTime,
            endTime,
            userId: userId === '' ? undefined : userId,
            modelId: modelId === '' ? undefined : modelId,
          };
          summary.value = undefined;
          const [result, totals] = await Promise.all([
            getUsagePage(
              { ...filters, page: page.currentPage, pageSize: page.pageSize },
              config,
            ),
            getUsageSummary(filters, config),
          ]);
          if (!config.signal.aborted && operation.isCurrent())
            summary.value = totals;
          return result;
        },
      },
    },
  } as VxeTableGridOptions<AiUsageApi.Usage>,
});
</script>
<template>
  <Page auto-content-height>
    <div
      v-if="hasAccessByCodes(['ai:usage:query'])"
      class="grid h-full min-w-0 grid-cols-1 grid-rows-[auto_minmax(0,1fr)] gap-3"
    >
      <div class="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <div
          v-for="key in [
            'calls',
            'actualCalls',
            'estimatedCalls',
            'unknownCalls',
            'failed',
          ] as const"
          :key="key"
          class="bg-card min-h-32 space-y-2 rounded-lg p-4"
        >
          <span class="text-muted-foreground text-sm">{{
            $t(`ai.${key}`)
          }}</span>
          <div
            class="text-2xl font-medium tabular-nums"
            :class="{
              'text-destructive': key === 'failed' && summary?.failed,
            }"
          >
            {{ summary ? summary[key].toLocaleString() : '—' }}
          </div>
          <p
            v-if="summary && key === 'actualCalls'"
            class="text-muted-foreground text-xs"
          >
            {{ $t('ai.tokens', [summary.actualInput, summary.actualOutput]) }}
          </p>
          <p
            v-if="summary && key === 'estimatedCalls'"
            class="text-muted-foreground text-xs"
          >
            {{
              $t('ai.tokens', [summary.estimatedInput, summary.estimatedOutput])
            }}
          </p>
        </div>
      </div>
      <div class="min-h-0 min-w-0">
        <Grid :table-title="$t('ai.periodHint')" />
      </div>
    </div>
  </Page>
</template>
