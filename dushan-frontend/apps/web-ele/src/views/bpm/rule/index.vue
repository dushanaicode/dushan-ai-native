<script lang="ts" setup>
import type { RuleFields } from './data';

import type { ApprovalRule } from '#/api/bpm';

import { computed, onMounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { Page } from '@vben/common-ui';

import { ElAlert, ElButton, ElCard, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getApprovalRule, saveApprovalRule } from '#/api/bpm';
import { BusinessError } from '#/api/business-error';
import { formatFen, parseFen } from '#/api/crm/receivable';
import { $t } from '#/locales';

import {
  confirmed,
  ledger,
  needsVerification,
  useApprovalSession,
} from '../operation';
import { buildRule, formValues, matchesSave, useFormSchema } from './data';
import Terminate from './terminate.vue';

defineOptions({ name: 'BpmRule' });
const session = useApprovalSession();
const { hasAccessByRoles } = useAccess();
const canView = computed(() => session.can('bpm:rule:query'));
const canEdit = computed(() => canView.value && session.can('bpm:rule:update'));
const canTerminate = computed(
  () =>
    canView.value &&
    hasAccessByRoles(['super_admin']) &&
    session.can(...ledger, 'bpm:instance:terminate'),
);
const loaded = ref<ApprovalRule>();
const pending = ref<ApprovalRule>();
const failed = ref(false);
const conflict = ref(false);
const loading = ref(false);
const saving = ref(false);
const disabled = computed(
  () =>
    !canEdit.value ||
    !loaded.value ||
    saving.value ||
    loading.value ||
    failed.value ||
    conflict.value ||
    !!pending.value,
);
const threshold = ref('');
const boundary = computed(() => parseFen(threshold.value));

const [Form, form] = useVbenForm<RuleFields>({
  commonConfig: { labelWidth: 170 },
  wrapperClass: 'grid-cols-1',
  layout: 'horizontal',
  schema: useFormSchema(() => disabled.value),
  showDefaultActions: false,
  handleValuesChange(values) {
    threshold.value = values.threshold;
  },
});

async function display(rule: ApprovalRule) {
  const values = formValues(rule);
  await form.setValues(values);
  threshold.value = values.threshold;
  loaded.value = rule;
}

async function reload() {
  if (!canView.value || !session.isCurrent() || loading.value) return;
  loading.value = true;
  try {
    const rule = await getApprovalRule(session.config);
    if (!session.isCurrent()) return;
    failed.value = false;
    conflict.value = false;
    if (pending.value) {
      const sent = pending.value;
      if (rule.version <= sent.version) return;
      pending.value = undefined;
      if (matchesSave(sent, rule)) ElMessage.success($t('bpm.verifiedRule'));
      else ElMessage.warning($t('bpm.differentRule'));
    }
    await display(rule);
  } catch {
    if (session.isCurrent()) failed.value = true;
  } finally {
    loading.value = false;
  }
}

async function clearSecond() {
  if (disabled.value || !session.isCurrent()) return;
  await form.setValues({ threshold: '', secondUserIds: [] });
}

async function save() {
  const rule = loaded.value;
  if (!rule || disabled.value || !session.isCurrent()) return;
  saving.value = true;
  try {
    const data = buildRule(rule, await form.getValues());
    if (typeof data === 'string') {
      ElMessage.warning($t(`bpm.${data}`));
      return;
    }
    if (
      rule.thresholdFen !== null &&
      data.thresholdFen === null &&
      !(await confirmed($t('bpm.clearConfirm')))
    )
      return;
    if (!session.isCurrent() || !canEdit.value) return;
    let saved;
    try {
      saved = await saveApprovalRule(data, session.config);
    } catch (error) {
      if (!session.isCurrent()) return;
      if (error instanceof BusinessError && error.code === 1_004_002_001) {
        conflict.value = true;
      } else if (needsVerification(error)) {
        pending.value = data;
        ElMessage.warning($t('bpm.unverified'));
        await reload();
      } else {
        throw error;
      }
      return;
    }
    if (!session.isCurrent()) return;
    await display(saved);
    ElMessage.success($t('bpm.saved'));
  } finally {
    saving.value = false;
  }
}

onMounted(reload);
</script>

<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!canView"
      type="warning"
      :title="$t('bpm.denied')"
      :closable="false"
    />
    <div v-else class="h-full space-y-4 overflow-y-auto">
      <ElCard v-loading="loading" shadow="never">
        <template #header>
          <div class="flex flex-wrap items-center gap-3">
            <h2 class="text-base font-medium">{{ $t('bpm.ruleTitle') }}</h2>
            <span v-if="loaded" class="text-muted-foreground">{{
              $t('bpm.version', [loaded.version])
            }}</span>
            <ElButton
              class="ml-auto"
              :disabled="loading || saving"
              @click="reload"
            >
              {{ $t('bpm.reload') }}
            </ElButton>
          </div>
        </template>
        <div class="mx-auto max-w-4xl flex flex-col gap-4">
          <ElAlert
            v-if="failed"
            type="error"
            :closable="false"
            :title="$t('bpm.failure')"
          />
          <ElAlert
            v-if="conflict"
            type="warning"
            :closable="false"
            :title="$t('bpm.conflict')"
          />
          <ElAlert
            v-if="pending"
            type="warning"
            :closable="false"
            :title="$t('bpm.unverified')"
          />
          <ElAlert
            v-if="!canEdit"
            type="info"
            :closable="false"
            :title="$t('bpm.readonly')"
          />
          <div v-show="loaded && !failed" class="flex flex-col gap-4">
            <ElAlert
              :title="$t('bpm.policy')"
              :description="$t('bpm.permissions')"
              :closable="false"
              show-icon
              type="info"
            />
            <Form />
            <div class="rounded-lg bg-muted p-4 text-sm">
              <h3 class="mb-2 text-base font-medium">
                {{ $t('bpm.preview') }}
              </h3>
              <p v-if="threshold === ''">{{ $t('bpm.single') }}</p>
              <p v-else-if="boundary === null" class="text-destructive">
                {{ $t('bpm.invalidAmount') }}
              </p>
              <template v-else>
                <p>{{ $t('bpm.below', [formatFen(boundary)]) }}</p>
                <p>{{ $t('bpm.above', [formatFen(boundary)]) }}</p>
              </template>
            </div>
            <div v-if="canEdit" class="flex flex-wrap justify-end gap-2">
              <ElButton :disabled="disabled" @click="clearSecond">
                {{ $t('bpm.clearSecond') }}
              </ElButton>
              <ElButton
                type="primary"
                :disabled="disabled"
                :loading="saving"
                @click="save"
              >
                {{ $t('bpm.save') }}
              </ElButton>
            </div>
          </div>
        </div>
      </ElCard>
      <Terminate v-if="canTerminate" />
    </div>
  </Page>
</template>
