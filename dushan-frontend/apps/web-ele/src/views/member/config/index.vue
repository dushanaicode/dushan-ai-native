<script lang="ts" setup>
import type { MemberConfigFormValues } from './data';

import type { MemberConfigApi } from '#/api/member/config';

import { computed, onMounted, onUnmounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import { ElAlert, ElButton, ElCard, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getMemberConfig, saveMemberConfig } from '#/api/member/config';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import {
  changedConfig,
  configRespToFormValues,
  formValuesToConfigSaveReq,
  useFormSchema,
} from './data';

type ConfigLoadState = 'error' | 'loading' | 'ready';

defineOptions({ name: 'MemberConfig' });

const operation = useSessionOperation();

const { hasAccessByCodes } = useAccess();
const canSave = computed(() => hasAccessByCodes(['member:config:save']));
const loadState = ref<ConfigLoadState>('loading');
const loadError = ref('');
const saving = ref(false);
const loadedConfig = ref<MemberConfigApi.ConfigRespVO>();
let loadController: AbortController | null = null;

const isLoading = computed(() => loadState.value === 'loading');
const isFormDisabled = computed(
  () => !canSave.value || loadState.value !== 'ready' || saving.value,
);
const isUnconfigured = computed(
  () =>
    loadState.value === 'ready' &&
    loadedConfig.value !== undefined &&
    loadedConfig.value.id === null,
);
const canSubmit = computed(
  () =>
    canSave.value &&
    loadState.value === 'ready' &&
    loadedConfig.value !== undefined &&
    !saving.value,
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 190,
  },
  layout: 'horizontal',
  schema: useFormSchema(() => isFormDisabled.value),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});

async function loadConfig() {
  loadController?.abort();
  const currentController = new AbortController();
  loadController = currentController;
  loadState.value = 'loading';
  loadError.value = '';
  try {
    const config = await getMemberConfig({ signal: currentController.signal });
    if (currentController.signal.aborted) return;
    const formValues = configRespToFormValues(config);
    loadedConfig.value = config;
    await formApi.setValues(formValues);
    if (currentController.signal.aborted) return;
    loadState.value = 'ready';
  } catch (error) {
    if (currentController.signal.aborted) return;
    loadedConfig.value = undefined;
    loadState.value = 'error';
    loadError.value =
      error instanceof BusinessError
        ? $t('page.member.config.businessError', [error.message])
        : $t('page.member.config.loadError');
    await formApi.resetForm();
  } finally {
    if (loadController === currentController) {
      loadController = null;
    }
  }
}

async function handleReset() {
  if (loadState.value !== 'ready' || !loadedConfig.value) return;
  await formApi.setValues(configRespToFormValues(loadedConfig.value));
}

async function handleSave() {
  if (!operation.isCurrent()) return;
  const current = loadedConfig.value;
  if (!canSubmit.value || !current) {
    ElMessage.error($t('page.member.config.notReady'));
    return;
  }
  const { valid } = await formApi.validate();
  if (!operation.isCurrent()) return;
  if (!valid) return;

  saving.value = true;
  try {
    const values = (await formApi.getValues()) as MemberConfigFormValues;
    if (!operation.isCurrent()) return;
    await saveMemberConfig(
      changedConfig(current, formValuesToConfigSaveReq(values)),
      operation.config,
    );
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    await loadConfig();
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void loadConfig();
});

onUnmounted(() => {
  loadController?.abort();
  loadController = null;
});
</script>

<template>
  <Page auto-content-height>
    <div class="h-full overflow-y-auto">
      <ElCard v-loading="isLoading" shadow="never">
        <template #header>
          <div class="flex items-center justify-between">
            <span class="text-base font-medium">{{
              $t('page.member.config.title')
            }}</span>
            <ElButton
              :disabled="isLoading || saving"
              size="small"
              @click="loadConfig"
            >
              {{ $t('common.refresh') }}
            </ElButton>
          </div>
        </template>

        <div class="mx-auto flex max-w-4xl flex-col gap-4">
          <ElAlert
            v-if="loadState === 'error'"
            :closable="false"
            :title="loadError"
            show-icon
            type="error"
          >
            <template #default>
              <div class="mt-2">
                <ElButton
                  :disabled="isLoading || saving"
                  size="small"
                  type="primary"
                  @click="loadConfig"
                >
                  {{ $t('page.member.common.retry') }}
                </ElButton>
              </div>
            </template>
          </ElAlert>

          <ElAlert
            v-else-if="isUnconfigured"
            :closable="false"
            show-icon
            :title="$t('page.member.config.initial')"
            type="info"
          />

          <ElAlert
            v-if="!canSave"
            :closable="false"
            show-icon
            :title="$t('page.member.config.readOnly')"
            type="info"
          />

          <Form />

          <div
            v-if="canSave"
            class="border-border flex justify-end gap-3 border-t pt-4"
          >
            <ElButton :disabled="!canSubmit" @click="handleReset">
              {{ $t('common.reset') }}
            </ElButton>
            <ElButton
              :disabled="!canSubmit"
              :loading="saving"
              type="primary"
              @click="handleSave"
            >
              {{ $t('page.member.config.save') }}
            </ElButton>
          </div>
        </div>
      </ElCard>
    </div>
  </Page>
</template>
