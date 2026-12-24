<script lang="ts" setup>
import { Loading, Page } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';

import { ElAlert, ElButton } from 'element-plus';

import { $t } from '#/locales';

import Commands from './components/commands.vue';
import Info from './components/info.vue';
import Memory from './components/memory.vue';
import { useRedisMonitor } from './composables/use-redis-monitor';

defineOptions({ name: 'InfraRedisMonitor' });

const {
  commandChartData,
  commandRows,
  errorMessage,
  infoItems,
  isDataLoaded,
  lastUpdatedText,
  loading,
  memoryChartData,
  memoryMetrics,
  refreshRedisMonitor,
  refreshing,
} = useRedisMonitor();
</script>

<template>
  <Page auto-content-height>
    <div class="space-y-4 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <h2 class="text-lg font-semibold text-foreground">
            {{ $t('page.infra.redisMonitor.title') }}
          </h2>
          <div v-if="lastUpdatedText" class="text-sm text-muted-foreground">
            {{ $t('page.infra.common.lastUpdated', [lastUpdatedText]) }}
          </div>
        </div>

        <ElButton
          :loading="loading || refreshing"
          type="primary"
          @click="refreshRedisMonitor()"
        >
          <IconifyIcon icon="lucide:refresh-cw" class="mr-1 size-4" />
          {{ $t('infraTools.refresh') }}
        </ElButton>
      </div>

      <ElAlert
        v-if="errorMessage"
        :closable="false"
        :title="errorMessage"
        show-icon
        type="error"
      />

      <Loading
        :spinning="loading"
        :aria-busy="loading"
        class="min-h-80 space-y-4"
      >
        <template v-if="isDataLoaded">
          <Info :items="infoItems" />

          <div class="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <Memory :chart-data="memoryChartData" :metrics="memoryMetrics" />
            <Commands :chart-data="commandChartData" :rows="commandRows" />
          </div>
        </template>
      </Loading>
    </div>
  </Page>
</template>
