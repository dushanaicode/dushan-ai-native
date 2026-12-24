<script setup lang="ts">
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { Receivable, State } from '#/api/crm/receivable';

import { onScopeDispose, ref } from 'vue';

import { useAccess } from '@vben/access';
import { confirm } from '@vben/common-ui';

import { useSessionStorage } from '@vueuse/core';
import {
  ElAlert,
  ElButton,
  ElMessage,
  ElRadioButton,
  ElRadioGroup,
  ElTag,
} from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getMyApprovalPage } from '#/api/bpm';
import { BusinessError } from '#/api/business-error';
import {
  formatFen,
  getReceivablePage,
  settleReceivable,
  voidReceivable,
} from '#/api/crm/receivable';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';
import ApprovalDetail from '#/views/bpm/modules/approval-detail.vue';

import { needsVerification, receivableColumns, useCrmAccess } from '../data';

defineOptions({ name: 'CrmReceivables' });
const emit = defineEmits<{ show: [id: string] }>();
const operation = useSessionOperation();
const state = ref<State>('OPEN');
const can = useCrmAccess();
const busy = ref(false);
const failed = ref(false);
const { hasAccessByCodes } = useAccess();
const detailId = ref<null | string>(null);
const visible = ref(false);
const controller = new AbortController();
const config = { ...operation.config, signal: controller.signal };
const generation = config.__session.generation;
// 写入前保存操作或原请求号，切换页签或刷新仍能核对。只在本次登录内使用。
const unverified = useSessionStorage<Record<string, string>>(
  `crm.receivables.${generation}`,
  {},
  { flush: 'sync' },
);
const stop = getSession().subscribe((next) => {
  if (next.generation !== generation) {
    visible.value = false;
    controller.abort();
  }
});
onScopeDispose(() => {
  stop();
  controller.abort();
});
const [Grid, grid] = useVbenVxeGrid<Receivable>({
  gridOptions: {
    columns: receivableColumns(),
    height: 'auto',
    rowConfig: { keyField: 'id' },
    proxyConfig: {
      ajax: {
        query: async ({ page }) => {
          try {
            const result = await getReceivablePage(
              {
                state: state.value,
                page: page.currentPage,
                pageSize: page.pageSize,
              },
              config,
            );
            if (operation.isCurrent()) failed.value = false;
            return result;
          } catch (error) {
            if (operation.isCurrent()) failed.value = true;
            throw error;
          }
        },
      },
    },
    toolbarConfig: { refresh: true },
  } as VxeTableGridOptions<Receivable>,
});

defineExpose({ refresh: () => grid.query() });

function showApproval(row: Receivable) {
  if (
    !operation.isCurrent() ||
    !row.canViewApproval ||
    row.approvalInstanceId === null
  )
    return;
  detailId.value = row.approvalInstanceId;
  visible.value = true;
}

function isDirect(pending: string | undefined) {
  return pending === 'settle' || pending === 'void';
}

async function verify(row: Receivable) {
  const pending = unverified.value[row.id];
  if (!pending || !operation.isCurrent()) return;
  try {
    if (isDirect(pending)) {
      const { items } = await getReceivablePage(
        { entryNo: row.entryNo, page: 1, pageSize: 1 },
        config,
      );
      if (!operation.isCurrent()) return;
      const [current] = items;
      if (
        !current ||
        current.id !== row.id ||
        current.entryNo !== row.entryNo ||
        (current.state !== 'RECEIVED' && current.state !== 'VOID') ||
        current.approving
      ) {
        ElMessage.warning($t('crm.checkPending'));
        return;
      }
      ElMessage.info($t(`crm.${current.state}`));
    } else {
      const { items, total } = await getMyApprovalPage(
        { requestId: pending, page: 1, pageSize: 1 },
        config,
      );
      if (!operation.isCurrent()) return;
      const [mine] = items;
      if (
        total !== 1 ||
        !mine ||
        mine.receivableId !== row.id ||
        mine.requestId !== pending ||
        (mine.status === 'RUNNING' &&
          row.approvalInstanceId !== null &&
          mine.instanceId !== row.approvalInstanceId)
      ) {
        ElMessage.warning($t('crm.checkPending'));
        return;
      }
      ElMessage.info(
        $t('crm.approvalVerified', [mine.instanceId, $t(`crm.${mine.status}`)]),
      );
    }
  } catch {
    if (operation.isCurrent()) ElMessage.warning($t('crm.checkPending'));
    return;
  }
  await grid.query();
  if (operation.isCurrent() && unverified.value[row.id] === pending) {
    delete unverified.value[row.id];
  }
}

function canSettle(row: Receivable) {
  return (
    can('receivable:settle') &&
    (!row.approvalEnabled || hasAccessByCodes(['bpm:instance:query']))
  );
}

async function close(row: Receivable, action: 'settle' | 'void') {
  if (
    busy.value ||
    row.state !== 'OPEN' ||
    row.approving ||
    unverified.value[row.id] ||
    !operation.isCurrent() ||
    !(action === 'settle' ? canSettle(row) : can('receivable:void'))
  )
    return;
  busy.value = true;
  try {
    const submit = action === 'settle' && row.approvalEnabled;
    const confirmed = await confirm({
      content: $t(`crm.${submit ? 'submit' : action}Prompt`, [
        row.customerName,
        row.title,
        formatFen(row.amountFen),
      ]),
    }).then(
      () => true,
      () => false,
    );
    if (!confirmed || !operation.isCurrent()) return;
    const pending = submit ? crypto.randomUUID() : action;
    unverified.value[row.id] = pending;
    let result;
    try {
      result =
        action === 'void'
          ? await voidReceivable(row.id, config)
          : await settleReceivable(
              submit
                ? {
                    id: row.id,
                    requestId: pending,
                    ruleVersion: row.approvalRuleVersion,
                  }
                : { id: row.id },
              config,
            );
    } catch (error) {
      if (!operation.isCurrent()) return;
      if (
        needsVerification(error) ||
        (error instanceof BusinessError && error.code === 1_004_002_006)
      ) {
        await verify(row);
        return;
      }
      delete unverified.value[row.id];
      if (
        error instanceof BusinessError &&
        [1_004_001_007, 1_004_002_001, 1_004_002_004].includes(error.code)
      ) {
        await grid.query();
        return;
      }
      throw error;
    }
    if (!operation.isCurrent()) return;
    delete unverified.value[row.id];
    if (result === true) {
      ElMessage.success($t('crm.success'));
    } else if (result.result === 'SUBMITTED') {
      ElMessage.success($t('crm.submitted', [result.instanceId]));
    }
    await grid.query();
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <div class="min-h-0 flex-1">
    <ElAlert
      v-if="failed"
      type="error"
      :closable="false"
      :title="$t('crm.failure')"
    />
    <ElButton v-if="failed" class="mt-3" @click="grid.reload()">
      {{ $t('crm.retry') }}
    </ElButton>
    <div v-show="!failed" :inert="visible" class="h-full">
      <Grid :table-title="$t('crm.money')">
        <template #toolbar-tools>
          <ElRadioGroup v-model="state" @change="grid.reload()">
            <ElRadioButton
              v-for="key in ['OPEN', 'RECEIVED', 'VOID']"
              :key="key"
              :value="key"
            >
              {{ $t(`crm.${key}`) }}
            </ElRadioButton>
          </ElRadioGroup>
        </template>
        <template #name="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                auth: ['crm:customer:query'],
                label: row.customerName,
                onClick: () => emit('show', row.customerId),
              },
            ]"
          />
        </template>
        <template #amount="{ row }">
          <span class="tabular-nums">¥{{ formatFen(row.amountFen) }}</span>
        </template>
        <template #due="{ row }">
          <span :class="{ 'text-destructive': row.overdue }">{{
            row.dueDate
          }}</span>
          <ElTag v-if="row.overdue" type="danger" class="ml-2" size="small">
            {{ $t('crm.overdue') }}
          </ElTag>
        </template>
        <template #approval="{ row }">
          <template v-if="row.approving">
            <ElTag type="warning" size="small">{{ $t('crm.approving') }}</ElTag>
            <span
              v-if="row.approvalInstanceId !== null"
              class="ml-2 select-text tabular-nums"
            >
              {{ row.approvalInstanceId }}
            </span>
          </template>
          <span v-else>—</span>
        </template>
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('crm.viewApproval'),
                ifShow: row.canViewApproval,
                onClick: () => showApproval(row),
              },
              {
                type: 'text',
                label: $t(
                  isDirect(unverified[row.id])
                    ? 'crm.check'
                    : 'crm.checkApproval',
                ),
                ifShow: !!unverified[row.id],
                disabled: busy,
                onClick: () => verify(row),
              },
            ]"
          />
          <TableAction
            v-if="!unverified[row.id] && row.state === 'OPEN' && !row.approving"
            :actions="[
              {
                label: $t(row.approvalEnabled ? 'crm.submit' : 'crm.settle'),
                type: 'text',
                ifShow: canSettle(row),
                onClick: () => close(row, 'settle'),
              },
              {
                label: $t('crm.void'),
                type: 'text',
                danger: true,
                ifShow: can('receivable:void'),
                onClick: () => close(row, 'void'),
              },
            ]"
          />
        </template>
      </Grid>
    </div>
    <ApprovalDetail
      v-if="detailId !== null"
      v-model:visible="visible"
      :instance-id="detailId"
      @changed="grid.query()"
    />
  </div>
</template>
