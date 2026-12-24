<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { Loading, Page } from '@vben/common-ui';
import { IconifyIcon } from '@vben/icons';
import { usePreferences } from '@vben/preferences';

import {
  ElAlert,
  ElButton,
  ElEmpty,
  ElMessage,
  ElRadioButton,
  ElRadioGroup,
} from 'element-plus';

import { getErrorMessage, takeErrorMessage } from '#/api/error-feedback';
import { getConfigValueByKey } from '#/api/infra/config/data';
import { IFrame } from '#/components';
import { $t } from '#/locales';

defineOptions({ name: 'InfraMonitor' });

type MonitorType = 'jaeger' | 'tempo';

interface MonitorOption {
  label: string;
  value: MonitorType;
}

const MONITOR_CONFIG_KEYS: Record<MonitorType, string> = {
  jaeger: 'url.jaeger',
  tempo: 'url.tempo',
};

const MONITOR_LABELS: Record<MonitorType, string> = {
  jaeger: $t('page.infra.monitor.jaeger'),
  tempo: $t('page.infra.monitor.tempo'),
};

const monitorOptions: MonitorOption[] = [
  { label: MONITOR_LABELS.jaeger, value: 'jaeger' },
  { label: MONITOR_LABELS.tempo, value: 'tempo' },
];

function isMonitorType(value: unknown): value is MonitorType {
  return value === 'jaeger' || value === 'tempo';
}

const errorMessage = ref('');
const loading = ref(false);
const initialized = ref(false);
const frame = ref<InstanceType<typeof IFrame>>();
const monitorType = ref<MonitorType>('jaeger');
const { isDark } = usePreferences();
const monitorUrls = ref<Record<MonitorType, string>>({
  jaeger: '',
  tempo: '',
});

function parseMonitorUrl(rawUrl: string): undefined | URL {
  if (!rawUrl) return undefined;
  try {
    const url = new URL(rawUrl, window.location.origin);
    if (
      !['http:', 'https:'].includes(url.protocol) ||
      url.username ||
      url.password
    ) {
      return undefined;
    }
    return url;
  } catch {
    return undefined;
  }
}

const currentConfigKey = computed(() => MONITOR_CONFIG_KEYS[monitorType.value]);
const currentSrc = computed(() => monitorUrls.value[monitorType.value]);
const currentSubtitle = computed(
  () =>
    currentSrc.value ||
    (initialized.value ? $t('page.infra.monitor.unconfigured') : ''),
);
const parsedCurrentUrl = computed(() => parseMonitorUrl(currentSrc.value));
const openWindowHref = computed(() => parsedCurrentUrl.value?.href);
const frameSrc = computed(() => {
  const parsed = parsedCurrentUrl.value;
  if (!parsed) return '';
  if (monitorType.value !== 'jaeger') return parsed.href;
  // Jaeger的UIConfig读取主题参数；不启用会隐藏搜索栏的uiEmbed布局。
  const url = new URL(parsed.href);
  url.searchParams.set('nativeTheme', isDark.value ? 'dark' : 'light');
  return url.href;
});
const currentTitle = computed(() => {
  if (!isMonitorType(monitorType.value)) {
    throw new Error(
      $t('page.infra.monitor.unsupportedType', [String(monitorType.value)]),
    );
  }
  return MONITOR_LABELS[monitorType.value];
});
const displayErrorMessage = computed(() => {
  if (errorMessage.value) return errorMessage.value;
  if (initialized.value && currentSrc.value && !parsedCurrentUrl.value) {
    return $t('page.infra.monitor.invalidUrl', [currentTitle.value]);
  }
  return '';
});

function handleMonitorTypeChange(nextValue: unknown) {
  if (!isMonitorType(nextValue)) {
    ElMessage.error(
      $t('page.infra.monitor.unsupportedType', [String(nextValue)]),
    );
    return;
  }
  monitorType.value = nextValue;
}

function normalizeUrl(value: null | string) {
  return typeof value === 'string' ? value.trim() : '';
}

async function loadMonitorUrls() {
  if (loading.value) {
    return;
  }

  loading.value = true;
  errorMessage.value = '';

  try {
    const [jaegerUrl, tempoUrl] = await Promise.all([
      getConfigValueByKey(MONITOR_CONFIG_KEYS.jaeger),
      getConfigValueByKey(MONITOR_CONFIG_KEYS.tempo),
    ]);

    monitorUrls.value = {
      jaeger: normalizeUrl(jaegerUrl),
      tempo: normalizeUrl(tempoUrl),
    };
  } catch (error) {
    console.warn(
      '[InfraMonitor] load monitor urls failed:',
      getErrorMessage(error, $t('page.infra.monitor.loadFailed')),
    );
    errorMessage.value = takeErrorMessage(
      error,
      $t('page.infra.monitor.loadFailed'),
    );
    monitorUrls.value = { jaeger: '', tempo: '' };
  } finally {
    loading.value = false;
    initialized.value = true;
  }
}

onMounted(() => {
  void loadMonitorUrls();
});

async function refreshMonitor() {
  await loadMonitorUrls();
  if (initialized.value && frameSrc.value) {
    if (!frame.value) {
      ElMessage.warning($t('page.infra.monitor.notReady'));
      return;
    }
    frame.value.reload();
  }
}
</script>

<template>
  <Page auto-content-height>
    <div class="flex h-full flex-col gap-4 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <div class="min-w-0">
          <h2 class="text-lg font-semibold text-foreground">
            {{ $t('page.infra.monitor.title') }}
          </h2>
          <div class="truncate text-sm text-muted-foreground">
            {{ currentTitle
            }}<template v-if="currentSubtitle">
              · {{ currentSubtitle }}
            </template>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <ElRadioGroup
            :model-value="monitorType"
            @update:model-value="handleMonitorTypeChange"
          >
            <ElRadioButton
              v-for="item in monitorOptions"
              :key="item.value"
              :value="item.value"
            >
              {{ item.label }}
            </ElRadioButton>
          </ElRadioGroup>

          <ElButton :loading="loading" type="primary" @click="refreshMonitor">
            <IconifyIcon icon="lucide:refresh-cw" class="mr-1 size-4" />
            {{ $t('infraTools.refresh') }}
          </ElButton>
          <ElButton
            tag="a"
            :disabled="!openWindowHref"
            :href="openWindowHref"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ $t('infraTools.openWindow') }}
          </ElButton>
        </div>
      </div>

      <ElAlert
        v-if="displayErrorMessage"
        :closable="false"
        :title="displayErrorMessage"
        show-icon
        type="warning"
      />

      <Loading :spinning="loading" :aria-busy="loading" class="min-h-0 flex-1">
        <IFrame
          v-if="initialized && frameSrc"
          ref="frame"
          class="h-full"
          :src="frameSrc"
          :title="currentTitle"
        />
        <div
          v-else-if="initialized && !currentSrc && !errorMessage"
          class="flex h-full min-h-0 items-center justify-center rounded-md border p-6"
        >
          <ElEmpty
            :description="$t('page.infra.monitor.missingUrl', [currentTitle])"
          >
            <p class="max-w-lg text-center text-sm text-muted-foreground">
              {{ $t('page.infra.monitor.setupIntro') }}
              <code class="rounded bg-muted px-1.5 py-0.5 text-foreground">{{
                currentConfigKey
              }}</code>
              {{ $t('page.infra.monitor.setupEnd') }}
            </p>
          </ElEmpty>
        </div>
        <div
          v-else-if="initialized"
          class="flex h-full min-h-0 items-center justify-center rounded-md border p-6"
        >
          <ElEmpty
            :description="displayErrorMessage || $t('utils.iframe.empty')"
          />
        </div>
      </Loading>
    </div>
  </Page>
</template>
