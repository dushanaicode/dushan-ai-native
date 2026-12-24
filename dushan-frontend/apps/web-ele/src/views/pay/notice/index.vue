<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayNoticeApi } from '#/api/pay/notice';

import { ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getNotice, getNoticePage, retryNotice } from '#/api/pay/notice';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps, label } from '../order/fields';
import { confirmed, usePayOperation } from '../order/operation';
import {
  useDetailSchema,
  useGridColumns,
  useGridFormSchema,
  useLogSchema,
} from './data';

defineOptions({ name: 'PayNotice' });
const { can, config, isCurrent, onQueryError, run } = usePayOperation(
  'pay:notice:query',
  refresh,
);

const detail = ref<PayNoticeApi.Detail>();

const [Modal, modal] = useVbenModal();
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  schema: useDetailSchema(),
});
const [LogInfo] = useDescription({
  componentProps: descriptionProps(),
  schema: useLogSchema(),
});

function show(id: string) {
  return run([], async () => {
    const result = await getNotice(id, config);
    if (!isCurrent() || !can()) return;
    detail.value = result;
    modal.open();
  });
}

function refresh() {
  if (isCurrent() && can()) void grid.query();
}

function reschedule(row: PayNoticeApi.RespVO) {
  const { id, version } = row;
  return run(['pay:notice:retry'], async () => {
    if (!(await confirmed($t('pay.confirmNotice', [row.eventNo])))) return;
    if (!can('pay:notice:retry') || !isCurrent()) return;
    const result = await retryNotice({ id, version }, config);
    if (!isCurrent()) return;
    ElMessage.info($t('pay.statusResult', [label(result.state)]));
    refresh();
  });
}

const [Grid, grid] = useVbenVxeGrid<PayNoticeApi.RespVO>({
  formOptions: {
    schema: useGridFormSchema(),
    commonConfig: { labelWidth: 124 },
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
    proxyConfig: {
      ajax: {
        query: ({ page }, filters) =>
          getNoticePage(
            { ...filters, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onQueryError),
      },
    },
  } as VxeTableGridOptions<PayNoticeApi.RespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <ElAlert
      v-if="!can()"
      type="warning"
      :title="$t('pay.denied')"
      :closable="false"
    />
    <template v-else>
      <Grid :table-title="$t('pay.notice')">
        <template #actions="{ row }">
          <TableAction
            :actions="[
              {
                type: 'text',
                label: $t('pay.detail'),
                onClick: () => show(row.id),
              },
              {
                type: 'text',
                label: $t('pay.retryNotice'),
                onClick: () => reschedule(row),
                ifShow:
                  can('pay:notice:retry') &&
                  ['DEAD', 'RETRY'].includes(row.state),
                danger: true,
              },
            ]"
          />
        </template>
      </Grid>
      <Modal
        class="w-[min(860px,calc(100vw-2rem))]"
        :title="$t('pay.noticeDetail')"
        :show-confirm-button="false"
        :show-cancel-button="false"
      >
        <div v-if="detail" class="space-y-3">
          <Descriptions :data="detail" />
          <h3 class="text-base font-medium">{{ $t('pay.logs') }}</h3>
          <LogInfo v-for="item in detail.logs" :key="item.id" :data="item" />
          <p v-if="detail.logs.length === 0" class="text-muted-foreground">
            {{ $t('pay.empty') }}
          </p>
        </div>
      </Modal>
    </template>
  </Page>
</template>
