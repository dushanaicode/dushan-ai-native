<script lang="ts" setup>
import { Loading, Page } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';

import { ElAlert, ElButton } from 'element-plus';

import { $t } from '#/locales';

import DiskCard from './components/disk-card.vue';
import InfoCard from './components/info-card.vue';
import MetricCard from './components/metric-card.vue';
import { useServerMonitor } from './composables/use-server-monitor';

defineOptions({ name: 'InfraServer' });

const {
  cpuCard,
  diskRows,
  errorMessage,
  isDataLoaded,
  lastUpdatedText,
  loading,
  memoryCard,
  pythonInfoCard,
  refreshServerMonitor,
  refreshing,
  serverInfoCard,
} = useServerMonitor();
</script>

<template>
  <Page auto-content-height>
    <div class="space-y-4 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <h2 class="text-lg font-semibold text-foreground">
            {{ $t('page.infra.server.title') }}
          </h2>
          <div v-if="lastUpdatedText" class="text-sm text-muted-foreground">
            {{ $t('page.infra.common.lastUpdated', [lastUpdatedText]) }}
          </div>
        </div>

        <ElButton
          :loading="loading || refreshing"
          type="primary"
          @click="refreshServerMonitor()"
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
          <div class="grid grid-cols-1 gap-4 xl:grid-cols-2">
            <MetricCard :card="cpuCard" />
            <MetricCard :card="memoryCard" />
            <InfoCard :card="serverInfoCard" />
            <InfoCard :card="pythonInfoCard" />
          </div>

          <DiskCard :rows="diskRows" />
        </template>
      </Loading>
    </div>
  </Page>
</template>
