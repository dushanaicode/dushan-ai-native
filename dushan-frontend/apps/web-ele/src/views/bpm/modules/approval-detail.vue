<script setup lang="ts">
import type { ApprovalAction, ApprovalDetail } from '#/api/bpm';

import { computed, ref, watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import {
  ElAlert,
  ElButton,
  ElInput,
  ElMessage,
  ElTimeline,
  ElTimelineItem,
} from 'element-plus';

import { getApprovalDetail, submitApproval } from '#/api/bpm';
import { BusinessError } from '#/api/business-error';
import { formatFen } from '#/api/crm/receivable';
import { DictTag, useDescription } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';

import { employeeName, useDetailSchema } from '../data';
import {
  confirmed,
  ledger,
  needsVerification,
  useApprovalSession,
  validReason,
} from '../operation';

defineOptions({ name: 'ApprovalDetail' });
const props = defineProps<{ instanceId: string }>();
const emit = defineEmits<{ changed: [] }>();
const visible = defineModel<boolean>('visible', { required: true });
const session = useApprovalSession();
const detail = ref<ApprovalDetail>();
const opinion = ref('');
const loading = ref(false);
const failed = ref(false);
const busy = ref(false);
const revision = ref(0);
const checking = computed(() => session.pending.has(props.instanceId));

const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  onBeforeClose: () => !busy.value,
  onOpenChange(open) {
    if (!open) visible.value = false;
  },
});
const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: window.matchMedia('(min-width: 640px)').matches ? 2 : 1,
    labelStyle: { width: '120px' },
  },
  data: detail,
  schema: useDetailSchema(),
});

const mayHandle = computed(() => {
  const item = detail.value;
  return (
    item &&
    item.myTaskId !== null &&
    session.can(...ledger, 'bpm:task:todo', 'bpm:task:handle')
  );
});
const mayWithdraw = computed(
  () =>
    detail.value &&
    detail.value.canWithdraw &&
    session.can(...ledger, 'bpm:instance:query', 'bpm:instance:withdraw'),
);

watch(
  [visible, () => props.instanceId, revision],
  async ([open, id], _, cleanup) => {
    session.changeTarget();
    detail.value = undefined;
    failed.value = false;
    busy.value = false;
    opinion.value = '';
    if (!open) {
      await modal.close();
      return;
    }
    if (!session.isCurrent()) return;
    modal.open();
    const controller = new AbortController();
    cleanup(() => controller.abort());
    const signal = AbortSignal.any([session.config.signal, controller.signal]);
    loading.value = true;
    try {
      const item = await getApprovalDetail(id, { ...session.config, signal });
      if (signal.aborted || !session.isCurrent()) return;
      detail.value = item;
      const previousStep = session.pending.get(id);
      if (
        previousStep !== undefined &&
        (item.status !== 'RUNNING' ||
          (previousStep === 1 && item.currentStep === 2))
      ) {
        session.pending.delete(id);
        emit('changed');
      }
    } catch {
      if (!signal.aborted && session.isCurrent()) failed.value = true;
    } finally {
      if (!signal.aborted) loading.value = false;
    }
  },
  { immediate: true },
);

async function submit(action: ApprovalAction) {
  const item = detail.value;
  if (!item || checking.value || busy.value || !session.isCurrent()) return;
  const text = opinion.value.trim();
  if (
    action !== 'withdraw' &&
    !(action === 'approve' && text === '') &&
    !validReason(text)
  ) {
    ElMessage.warning($t('bpm.opinionError'));
    return;
  }
  const current = session.bindTarget();
  busy.value = true;
  try {
    if (
      !(await confirmed(
        $t(`bpm.confirm.${action}`, [item.entryNo, formatFen(item.amountFen)]),
      )) ||
      !current() ||
      checking.value
    )
      return;
    modal.lock();
    let result;
    try {
      if (action === 'withdraw') {
        if (!mayWithdraw.value) return;
        result = await submitApproval(
          { action, instanceId: item.instanceId },
          session.config,
        );
      } else {
        if (!mayHandle.value || item.myTaskId === null) return;
        if (action === 'approve' ? !item.canApprove : !item.canReject) return;
        result = await submitApproval(
          action === 'approve'
            ? {
                action,
                taskId: item.myTaskId,
                opinion: text === '' ? null : text,
              }
            : { action, taskId: item.myTaskId, opinion: text },
          session.config,
        );
      }
      if (result.instanceId !== item.instanceId)
        throw new TypeError('instanceId');
    } catch (error) {
      if (!session.isCurrent()) return;
      if (needsVerification(error)) {
        session.pending.set(item.instanceId, item.currentStep);
        ElMessage.warning($t('bpm.unverified'));
      } else if (
        !(
          error instanceof BusinessError &&
          [1_004_002_007, 1_004_002_008, 1_004_002_009, 1_004_002_011].includes(
            error.code,
          )
        )
      ) {
        throw error;
      }
      if (current()) revision.value++;
      emit('changed');
      return;
    }
    if (!session.isCurrent()) return;
    ElMessage.success($t(`bpm.result.${result.status}`));
    if (current()) revision.value++;
    emit('changed');
  } finally {
    if (current()) {
      modal.unlock();
      busy.value = false;
    }
  }
}
</script>
<template>
  <Modal
    :loading="loading"
    :title="$t('bpm.detail')"
    class="w-[min(760px,calc(100vw-2rem))]"
    :show-confirm-button="false"
    :show-cancel-button="false"
  >
    <div v-if="session.can(...ledger)" class="min-h-32 flex flex-col gap-4">
      <ElAlert
        v-if="checking"
        type="warning"
        :closable="false"
        :title="$t('bpm.unverified')"
      />
      <ElAlert
        v-if="failed"
        type="error"
        :closable="false"
        :title="$t('bpm.failure')"
      />
      <ElButton
        class="self-start"
        v-if="(failed || checking) && !loading"
        @click="revision++"
      >
        {{ $t('bpm.reload') }}
      </ElButton>
      <template v-if="detail">
        <Descriptions />
        <ElTimeline class="pl-1">
          <ElTimelineItem
            v-for="step in detail.steps"
            :key="step.stepNo"
            :type="step.stepNo === detail.currentStep ? 'primary' : 'info'"
          >
            <h3 class="text-base font-medium">
              {{ $t(`bpm.step${step.stepNo}`) }}
            </h3>
            <div
              v-for="person in step.assignees"
              :key="person.userId"
              class="mt-2 space-y-1"
            >
              <div class="flex flex-wrap items-center gap-2">
                <span>
                  {{ employeeName(person.displayName, person.userId) }}
                </span>
                <span
                  v-if="person.taskStatus === null"
                  class="text-muted-foreground"
                >
                  {{ $t('bpm.upcoming') }}
                </span>
                <DictTag
                  v-else
                  :type="DICT_TYPE.BPM_TASK_STATUS"
                  :value="person.taskStatus"
                />
              </div>
              <p
                v-if="person.assignedAt !== null"
                class="text-xs text-muted-foreground"
              >
                {{ $t('bpm.assignedAt') }}
                {{ formatDateTime(person.assignedAt) }}
                <span v-if="person.finishedAt !== null">
                  · {{ $t('bpm.finishedAt') }}
                  {{ formatDateTime(person.finishedAt) }}
                </span>
              </p>
              <p
                v-if="person.opinion !== null"
                class="whitespace-pre-wrap break-words"
              >
                {{ person.opinion }}
              </p>
            </div>
          </ElTimelineItem>
          <ElTimelineItem
            v-if="detail.finishedAt !== null"
            :timestamp="formatDateTime(detail.finishedAt)"
          >
            {{ $t(`bpm.result.${detail.status}`) }} · {{ $t('bpm.endBy') }}
            {{ detail.endBy }}
            <p
              v-if="detail.endReason !== null"
              class="whitespace-pre-wrap break-words"
            >
              {{ detail.endReason }}
            </p>
          </ElTimelineItem>
        </ElTimeline>
        <ElInput
          v-if="mayHandle && (detail.canApprove || detail.canReject)"
          v-model="opinion"
          type="textarea"
          :rows="3"
          :disabled="busy || checking"
          :placeholder="$t('bpm.opinionHint')"
        />
      </template>
    </div>
    <template #footer>
      <template v-if="detail && !checking">
        <ElButton
          v-if="mayWithdraw"
          :disabled="busy"
          @click="submit('withdraw')"
        >
          {{ $t('bpm.withdraw') }}
        </ElButton>
        <ElButton
          v-if="mayHandle && detail.canReject"
          type="danger"
          plain
          :disabled="busy"
          @click="submit('reject')"
        >
          {{ $t('bpm.reject') }}
        </ElButton>
        <ElButton
          v-if="mayHandle && detail.canApprove"
          type="primary"
          :disabled="busy"
          @click="submit('approve')"
        >
          {{ $t('bpm.approve') }}
        </ElButton>
      </template>
    </template>
  </Modal>
</template>
