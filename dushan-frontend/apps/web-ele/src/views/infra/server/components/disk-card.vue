<script lang="ts" setup>
import type { DiskRow } from '../data';

import { IconifyIcon } from '@vben/icons';

import { ElCard, ElProgress, ElTable, ElTableColumn } from 'element-plus';

import { $t } from '#/locales';

import { formatCellValue, getPercentStatus } from '../data';

defineOptions({ name: 'InfraServerDiskCard' });

defineProps<{
  rows: DiskRow[];
}>();
</script>

<template>
  <ElCard shadow="never">
    <template #header>
      <div class="flex min-h-8 items-center gap-2">
        <span
          class="flex size-9 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary"
        >
          <IconifyIcon icon="lucide:hard-drive" class="size-5" />
        </span>
        <span class="min-w-0 truncate text-base font-semibold">{{
          $t('page.infra.server.diskStatus')
        }}</span>
      </div>
    </template>

    <ElTable :data="rows" border stripe>
      <ElTableColumn
        :label="$t('page.infra.server.mountPath')"
        min-width="140"
        prop="dirName"
      />
      <ElTableColumn
        :label="$t('page.infra.server.fileSystem')"
        min-width="120"
        prop="sysTypeName"
      />
      <ElTableColumn
        :label="$t('page.infra.server.volume')"
        min-width="180"
        prop="typeName"
      />
      <ElTableColumn
        :label="$t('page.infra.server.total')"
        min-width="100"
        prop="total"
      />
      <ElTableColumn
        :label="$t('page.infra.server.available')"
        min-width="100"
        prop="free"
      />
      <ElTableColumn
        :label="$t('page.infra.server.used')"
        min-width="100"
        prop="used"
      />
      <ElTableColumn :label="$t('page.infra.server.usage')" min-width="180">
        <template #default="{ row }">
          <div
            v-if="row.usagePercent !== null"
            class="flex min-w-0 items-center gap-2"
          >
            <ElProgress
              :percentage="row.usagePercent"
              :show-text="false"
              :status="getPercentStatus(row.usagePercent)"
              :stroke-width="8"
              class="min-w-24 flex-1"
            />
            <span
              :class="row.danger ? 'text-destructive' : 'text-foreground'"
              class="w-12 shrink-0 text-right text-sm"
            >
              {{ formatCellValue(row.usage) }}
            </span>
          </div>
          <span v-else class="text-sm text-muted-foreground">{{
            $t('page.infra.common.unavailable')
          }}</span>
        </template>
      </ElTableColumn>
    </ElTable>
  </ElCard>
</template>
