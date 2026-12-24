import type { InfraRedisMonitorApi } from '#/api/infra/redis-monitor';

import {
  computed,
  onActivated,
  onDeactivated,
  onMounted,
  onUnmounted,
  ref,
} from 'vue';

import { formatDateTime } from '@vben/utils';

import { takeErrorMessage } from '#/api/error-feedback';
import { getCacheMonitorInfo } from '#/api/infra/redis-monitor';
import { $t } from '#/locales';

import {
  assertRedisMonitorPayload,
  normalizeRedisMonitor,
  REDIS_MONITOR_REFRESH_INTERVAL,
  useCommandChartData,
  useCommandRows,
  useInfoItems,
  useMemoryChartData,
  useMemoryMetrics,
} from '../data';

export function useRedisMonitor() {
  const rawData = ref<InfraRedisMonitorApi.MonitorRespVO>();
  const errorMessage = ref('');
  const loading = ref(false);
  const refreshing = ref(false);
  const lastUpdatedAt = ref<Date>();
  let refreshTimer: null | number = null;
  let activeRequest: AbortController | null = null;
  let deactivated = false;

  const isDataLoaded = computed(() => Boolean(lastUpdatedAt.value));
  const redisData = computed(() => normalizeRedisMonitor(rawData.value));
  const infoItems = computed(() =>
    redisData.value === null ? [] : useInfoItems(redisData.value),
  );
  const memoryMetrics = computed(() =>
    redisData.value === null ? [] : useMemoryMetrics(redisData.value),
  );
  const memoryChartData = computed(() =>
    redisData.value === null ? [] : useMemoryChartData(redisData.value),
  );
  const commandRows = computed(() =>
    redisData.value === null ? [] : useCommandRows(redisData.value),
  );
  const commandChartData = computed(() =>
    redisData.value === null ? [] : useCommandChartData(redisData.value),
  );
  const lastUpdatedText = computed(() => {
    if (!lastUpdatedAt.value) {
      return '';
    }
    return formatDateTime(lastUpdatedAt.value);
  });

  function cancelInFlightRequest() {
    if (!activeRequest) {
      return;
    }
    activeRequest.abort();
    activeRequest = null;
    loading.value = false;
    refreshing.value = false;
  }

  async function refreshRedisMonitor(silent = false) {
    if (loading.value || refreshing.value) {
      return;
    }

    const controller = new AbortController();
    activeRequest = controller;

    if (silent) {
      refreshing.value = true;
    } else {
      loading.value = true;
    }

    try {
      const data = await getCacheMonitorInfo(controller.signal);
      if (controller.signal.aborted || activeRequest !== controller) {
        return;
      }
      assertRedisMonitorPayload(data);
      rawData.value = data;
      lastUpdatedAt.value = new Date();
      errorMessage.value = '';
    } catch (error) {
      if (controller.signal.aborted || activeRequest !== controller) {
        return;
      }
      errorMessage.value = takeErrorMessage(
        error,
        $t('page.infra.redisMonitor.loadFailed'),
      );
    } finally {
      if (activeRequest === controller) {
        activeRequest = null;
        loading.value = false;
        refreshing.value = false;
      }
    }
  }

  function startRefreshTimer() {
    stopRefreshTimer();
    refreshTimer = window.setInterval(() => {
      void refreshRedisMonitor(true);
    }, REDIS_MONITOR_REFRESH_INTERVAL);
  }

  function stopRefreshTimer() {
    if (refreshTimer === null) {
      return;
    }
    window.clearInterval(refreshTimer);
    refreshTimer = null;
  }

  onMounted(() => {
    deactivated = false;
    void refreshRedisMonitor();
    startRefreshTimer();
  });

  onActivated(() => {
    if (!deactivated) {
      return;
    }
    deactivated = false;
    startRefreshTimer();
  });

  onDeactivated(() => {
    deactivated = true;
    stopRefreshTimer();
    cancelInFlightRequest();
  });

  onUnmounted(() => {
    stopRefreshTimer();
    cancelInFlightRequest();
  });

  return {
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
  };
}
