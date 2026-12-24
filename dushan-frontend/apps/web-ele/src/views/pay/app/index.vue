<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { PayAppApi } from '#/api/pay/app';

import { ref } from 'vue';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElAlert } from 'element-plus';

import { TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getApp, getAppPage, updateAppStatus } from '#/api/pay/app';
import { useDescription } from '#/components';
import { $t } from '#/locales';

import { descriptionProps, label } from '../order/fields';
import { confirmed, usePayOperation } from '../order/operation';
import { useDetailSchema, useGridColumns, useGridFormSchema } from './data';
import FormModal from './modules/form.vue';

defineOptions({ name: 'PayApp' });
const { can, config, isCurrent, onQueryError, run } = usePayOperation(
  'pay:app:query',
  refresh,
);

const [Editor, editor] = useVbenModal({
  connectedComponent: FormModal,
  destroyOnClose: true,
});
const detail = ref<PayAppApi.RespVO>();

const [Modal, modal] = useVbenModal();
const [Descriptions] = useDescription({
  componentProps: descriptionProps(),
  schema: useDetailSchema(),
});

function show(id: string) {
  return run([], async () => {
    const result = await getApp(id, config);
    if (!isCurrent() || !can()) return;
    detail.value = result;
    modal.open();
  });
}

function refresh() {
  if (isCurrent() && can()) void grid.query();
}

function toggle(row: PayAppApi.RespVO) {
  const { id, version } = row;
  const status = row.status === 1 ? 0 : 1;
  return run(['pay:app:update-status'], async () => {
    if (!(await confirmed($t('pay.toggle', [row.name, label(status)])))) return;
    if (!can('pay:app:update-status') || !isCurrent()) return;
    await updateAppStatus({ id, status, version }, config);
    refresh();
  });
}

const [Grid, grid] = useVbenVxeGrid<PayAppApi.RespVO>({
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
          getAppPage(
            { ...filters, page: page.currentPage, pageSize: page.pageSize },
            config,
          ).catch(onQueryError),
      },
    },
  } as VxeTableGridOptions<PayAppApi.RespVO>,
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
      <Editor @refresh="refresh" />

      <Grid :table-title="$t('pay.app')">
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
                label: $t('pay.edit'),
                onClick: () => editor.setData(row).open(),
                ifShow: can('pay:app:update'),
              },
              {
                type: 'text',
                label: row.status === 1 ? $t('pay.disable') : $t('pay.enable'),
                onClick: () => toggle(row),
                ifShow: can('pay:app:update-status'),
                danger: row.status === 1,
              },
            ]"
          />
        </template>
      </Grid>
      <Modal
        class="w-[min(860px,calc(100vw-2rem))]"
        :title="$t('pay.appDetail')"
        :show-confirm-button="false"
        :show-cancel-button="false"
      >
        <div v-if="detail" class="space-y-3">
          <Descriptions :data="detail" />
        </div>
      </Modal>
    </template>
  </Page>
</template>
