<script setup lang="ts">
import { ref } from 'vue';

import { useAccess } from '@vben/access';
import { z } from '@vben/common-ui';

import { ElAlert, ElButton, ElCard, ElInput, ElMessage } from 'element-plus';

import { approvalId, entryNumber, submitApproval } from '#/api/bpm';
import { getReceivablePage } from '#/api/crm/receivable';
import { $t } from '#/locales';

import {
  confirmed,
  ledger,
  needsVerification,
  useApprovalSession,
  validReason,
} from '../operation';

const session = useApprovalSession();
const { hasAccessByRoles } = useAccess();
const instanceId = ref('');
const reason = ref('');
const entryNo = ref('');
const busy = ref(false);

async function terminate() {
  const id = instanceId.value;
  const text = reason.value.trim();
  if (busy.value || session.pending.has(id) || !session.isCurrent()) return;
  if (!approvalId.safeParse(id).success || !validReason(text)) {
    ElMessage.warning($t('bpm.invalidTermination'));
    return;
  }
  busy.value = true;
  try {
    if (
      !(await confirmed($t('bpm.confirm.terminate', [id]))) ||
      !session.isCurrent() ||
      session.pending.has(id) ||
      !hasAccessByRoles(['super_admin']) ||
      !session.can(...ledger, 'bpm:rule:query', 'bpm:instance:terminate')
    )
      return;
    try {
      const result = await submitApproval(
        { action: 'terminate', instanceId: id, reason: text },
        session.config,
      );
      if (result.instanceId !== id || result.status !== 'TERMINATED')
        throw new TypeError('terminate');
    } catch (error) {
      if (!session.isCurrent()) return;
      if (!needsVerification(error)) throw error;
      session.pending.set(id, null);
      return;
    }
    if (!session.isCurrent()) return;
    ElMessage.success($t('bpm.result.TERMINATED'));
    instanceId.value = '';
    reason.value = '';
  } finally {
    busy.value = false;
  }
}

async function check() {
  if (busy.value || !session.isCurrent()) return;
  if (!entryNumber.test(entryNo.value)) {
    ElMessage.warning($t('bpm.invalidNumber'));
    return;
  }
  busy.value = true;
  try {
    const { items } = await getReceivablePage(
      { entryNo: entryNo.value, page: 1, pageSize: 1 },
      session.config,
    );
    if (!session.isCurrent()) return;
    // 仅查占用。管理员未必有权读取审批正文，释放也不能证明本次操作成功。
    const row = z
      .object({
        entryNo: z.literal(entryNo.value),
        approving: z.boolean(),
        approvalInstanceId: approvalId.nullable(),
      })
      .safeParse(items[0]);
    if (
      !row.success ||
      (row.data.approving && row.data.approvalInstanceId === null)
    ) {
      ElMessage.warning($t('bpm.unverified'));
      return;
    }
    ElMessage.info(
      $t(
        row.data.approvalInstanceId === instanceId.value
          ? 'bpm.occupied'
          : 'bpm.released',
        [entryNo.value, instanceId.value],
      ),
    );
  } catch {
    if (session.isCurrent()) ElMessage.warning($t('bpm.unverified'));
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <ElCard shadow="never">
    <template #header>
      <h2 class="text-base font-medium">
        {{ $t('bpm.terminate') }}
      </h2>
    </template>
    <div class="mx-auto max-w-4xl flex flex-col gap-3">
      <ElAlert
        type="warning"
        show-icon
        :closable="false"
        :title="$t('bpm.terminationHint')"
      />
      <ElInput
        v-model="instanceId"
        inputmode="numeric"
        :disabled="busy"
        :placeholder="$t('bpm.instanceId')"
      />
      <ElInput
        v-model="reason"
        type="textarea"
        :rows="2"
        :disabled="busy"
        :placeholder="$t('bpm.reason')"
      />
      <div v-if="session.pending.has(instanceId)" class="flex flex-col gap-2">
        <ElAlert
          type="warning"
          :closable="false"
          :title="$t('bpm.unverified')"
        />
        <ElInput
          v-model="entryNo"
          :disabled="busy"
          :placeholder="$t('bpm.entryHint')"
        />
        <ElButton class="self-start" :disabled="busy" @click="check">
          {{ $t('bpm.check') }}
        </ElButton>
      </div>
      <ElButton
        class="self-start"
        v-else
        type="danger"
        plain
        :loading="busy"
        @click="terminate"
      >
        {{ $t('bpm.terminate') }}
      </ElButton>
    </div>
  </ElCard>
</template>
