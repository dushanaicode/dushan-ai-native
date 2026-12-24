<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { Loading, Page } from '@vben/common-ui';

import {
  ElAlert,
  ElButton,
  ElEmpty,
  ElMessage,
  ElRadioButton,
  ElRadioGroup,
} from 'element-plus';

import { getErrorMessage } from '#/api/error-feedback';
import { IFrame } from '#/components';
import { $t } from '#/locales';

import { checkApiDocsAvailable } from './availability';

defineOptions({ name: 'InfraDocs' });

const documentType = ref<'docs' | 'redoc'>('docs');
const frame = ref<InstanceType<typeof IFrame>>();
const checking = ref(true);
const checked = ref(false);
const available = ref(false);
const errorReason = ref('');
const source = computed(() => `/${documentType.value}`);
const openWindowHref = computed(() =>
  available.value ? source.value : undefined,
);

let probeController: AbortController | undefined;

async function probeAvailability(): Promise<boolean> {
  if (probeController) {
    probeController.abort();
  }
  const controller = new AbortController();
  probeController = controller;
  checking.value = true;
  errorReason.value = '';

  try {
    const nextAvailable = await checkApiDocsAvailable(controller.signal);
    if (controller.signal.aborted) {
      return false;
    }
    available.value = nextAvailable;
    checked.value = true;
    return nextAvailable;
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      return false;
    }
    available.value = false;
    checked.value = true;
    errorReason.value = getErrorMessage(
      error,
      $t('page.infra.docs.probeFailed'),
    );
    return false;
  } finally {
    if (probeController === controller) {
      probeController = undefined;
      checking.value = false;
    }
  }
}

async function refreshDocs() {
  const wasAvailable = available.value;
  const isAvailable = await probeAvailability();
  if (wasAvailable && isAvailable) {
    if (!frame.value) {
      ElMessage.warning($t('page.infra.docs.notReady'));
      return;
    }
    frame.value.reload();
  }
}

onMounted(() => {
  void probeAvailability();
});

onBeforeUnmount(() => {
  if (probeController) {
    probeController.abort();
  }
});
</script>

<template>
  <Page auto-content-height>
    <div class="flex h-full min-h-0 flex-col gap-4 p-4">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <h2 class="text-lg font-semibold">{{ $t('infraTools.docsTitle') }}</h2>
        <div class="flex flex-wrap items-center gap-2">
          <ElRadioGroup v-model="documentType">
            <ElRadioButton value="docs">Swagger UI</ElRadioButton>
            <ElRadioButton value="redoc">ReDoc</ElRadioButton>
          </ElRadioGroup>
          <ElButton :loading="checking" @click="refreshDocs">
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
        v-if="errorReason"
        :closable="false"
        :title="errorReason"
        show-icon
        type="error"
      />
      <Loading
        :spinning="checking"
        :aria-busy="checking"
        class="min-h-0 flex-1"
      >
        <IFrame
          v-if="available"
          ref="frame"
          :src="source"
          :title="$t('infraTools.docsTitle')"
          class="h-full"
        />
        <div
          v-else-if="checked"
          class="flex h-full min-h-0 items-center justify-center rounded-md border"
        >
          <ElEmpty
            :description="errorReason || $t('infraTools.docsUnavailable')"
          />
        </div>
      </Loading>
    </div>
  </Page>
</template>
