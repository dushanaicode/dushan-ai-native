import type { InfraServerApi } from '#/api/infra/server';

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
import { getServerInfo } from '#/api/infra/server';
import { $t } from '#/locales';

import {
  assertServerMonitorPayload,
  SERVER_MONITOR_REFRESH_INTERVAL,
  useCpuCard,
  useDiskRows,
  useMemoryCard,
  usePythonInfoCard,
  useServerInfoCard,
} from '../data';

export function useServerMonitor() {
  const server = ref<InfraServerApi.ServerMonitorRespVO>();
  const errorMessage = ref('');
  const loading = ref(false);
  const refreshing = ref(false);
  const lastUpdatedAt = ref<Date>();
  let refreshTimer: null | number = null;
  let activeRequest: AbortController | null = null;
  let deactivated = false;

  const isDataLoaded = computed(() => Boolean(lastUpdatedAt.value));
  const cpuCard = computed(() => useCpuCard(server.value));
  const memoryCard = computed(() => useMemoryCard(server.value));
  const serverInfoCard = computed(() => useServerInfoCard(server.value));
  const pythonInfoCard = computed(() => usePythonInfoCard(server.value));
  const diskRows = computed(() => useDiskRows(server.value));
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

  async function refreshServerMonitor(silent = false) {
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
      const data = await getServerInfo(controller.signal);
      if (controller.signal.aborted || activeRequest !== controller) {
        return;
      }
      assertServerMonitorPayload(data);
      server.value = data;
      lastUpdatedAt.value = new Date();
      errorMessage.value = '';
    } catch (error) {
      if (controller.signal.aborted || activeRequest !== controller) {
        return;
      }
      errorMessage.value = takeErrorMessage(
        error,
        $t('page.infra.server.loadFailed'),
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
      void refreshServerMonitor(true);
    }, SERVER_MONITOR_REFRESH_INTERVAL);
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
    void refreshServerMonitor();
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
  };
}
