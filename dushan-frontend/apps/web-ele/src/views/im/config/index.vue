<script lang="ts" setup>
import type { ImConfig } from '#/api/im/config';

import { computed, onMounted, onUnmounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import { ElAlert, ElButton, ElCard, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getImConfig, IM_CONFIG_CONFLICT, saveImConfig } from '#/api/im/config';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from './data';

defineOptions({ name: 'ImConfig' });

const operation = useSessionOperation();
const { hasAccessByCodes } = useAccess();
const canQuery = computed(() => hasAccessByCodes(['im:config:query']));
const canSave = computed(
  () => canQuery.value && hasAccessByCodes(['im:config:save']),
);
const loaded = ref<ImConfig>();
const loading = ref(false);
const saving = ref(false);
const warning = ref('');
let controller: AbortController | undefined;

const disabled = computed(
  () => !canSave.value || !loaded.value || loading.value || saving.value,
);
const [Form, formApi] = useVbenForm({
  commonConfig: { labelWidth: 210 },
  layout: 'horizontal',
  // 载入期间隐藏表单。InputNumber 在挂载时记录 aria-disabled，不能用加载态初始化它。
  schema: useFormSchema(() => !canSave.value || saving.value),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1',
});

async function showConfig({ assignmentMode, maxConcurrentPerAgent }: ImConfig) {
  await formApi.setValues({ assignmentMode, maxConcurrentPerAgent });
}

async function loadConfig() {
  if (!canQuery.value || !operation.isCurrent()) return;
  controller?.abort();
  const request = new AbortController();
  controller = request;
  const active = () => !request.signal.aborted && operation.isCurrent();
  loading.value = true;
  loaded.value = undefined;
  warning.value = '';
  try {
    const config = await getImConfig({
      ...operation.config,
      errorMessageMode: 'form',
      signal: request.signal,
    });
    if (!active()) return;
    await showConfig(config);
    if (active()) loaded.value = config;
  } catch {
    if (active()) await formApi.resetForm();
  } finally {
    if (active()) loading.value = false;
  }
}

async function handleReset() {
  if (!disabled.value && loaded.value) await showConfig(loaded.value);
}

async function handleSave() {
  const current = loaded.value;
  if (!current || disabled.value || !operation.isCurrent()) return;
  saving.value = true;
  try {
    const { valid } = await formApi.validate();
    if (!valid || !operation.isCurrent()) return;
    const { assignmentMode, maxConcurrentPerAgent } =
      await formApi.getValues<Omit<ImConfig, 'version'>>();
    if (!operation.isCurrent() || !canSave.value) return;
    let problem = '';
    try {
      await saveImConfig(
        { assignmentMode, maxConcurrentPerAgent, version: current.version },
        { ...operation.config, errorMessageMode: 'form' },
      );
    } catch (error) {
      if (!operation.isCurrent()) return;
      if (error instanceof BusinessError) {
        problem =
          error.code === IM_CONFIG_CONFLICT
            ? $t('page.im.config.conflict')
            : $t('page.im.config.saveFailed');
      } else {
        problem = $t('page.im.config.unknown');
      }
    }
    if (!operation.isCurrent()) return;
    await loadConfig();
    if (!operation.isCurrent()) return;
    warning.value = problem;
    if (!problem && loaded.value)
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
  } finally {
    saving.value = false;
  }
}

onMounted(loadConfig);
onUnmounted(() => controller?.abort());
</script>

<template>
  <Page auto-content-height>
    <div class="h-full overflow-y-auto">
      <ElCard v-loading="loading" shadow="never">
        <template #header>
          <div class="flex items-center justify-between">
            <span class="text-base font-medium">
              {{ $t('page.im.config.title') }}
            </span>
            <ElButton
              v-if="canQuery"
              :disabled="loading || saving"
              size="small"
              @click="loadConfig"
            >
              {{ $t('common.refresh') }}
            </ElButton>
          </div>
        </template>
        <ElAlert
          v-if="!canQuery"
          :closable="false"
          show-icon
          :title="$t('page.im.config.denied')"
          type="error"
        />
        <div v-else class="mx-auto flex max-w-3xl flex-col gap-4 py-4">
          <ElAlert
            v-if="warning"
            :closable="false"
            show-icon
            :title="warning"
            type="warning"
          />
          <ElAlert
            v-if="!loading && !loaded"
            :closable="false"
            show-icon
            :title="$t('page.im.config.loadFailed')"
            type="error"
          >
            <ElButton :disabled="saving" size="small" @click="loadConfig">
              {{ $t('page.im.retry') }}
            </ElButton>
          </ElAlert>
          <ElAlert
            v-else-if="!canSave"
            :closable="false"
            show-icon
            :title="$t('page.im.config.readOnly')"
            type="info"
          />
          <Form v-show="loaded" />
          <div
            v-if="canSave"
            class="border-border flex justify-end gap-3 border-t pt-4"
          >
            <ElButton :disabled="disabled" @click="handleReset">
              {{ $t('common.reset') }}
            </ElButton>
            <ElButton
              :disabled="disabled"
              :loading="saving"
              type="primary"
              @click="handleSave"
            >
              {{ $t('page.im.config.save') }}
            </ElButton>
          </div>
        </div>
      </ElCard>
    </div>
  </Page>
</template>
