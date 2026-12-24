<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberPointRecordApi } from '#/api/member/point-record';

import { Page, useVbenModal } from '@vben/common-ui';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getMemberPointRecordPage } from '#/api/member/point-record';
import { $t } from '#/locales';

import { useGridColumns, useGridFormSchema } from './data';
import MemberPointRecordDetail from './modules/detail.vue';

defineOptions({ name: 'MemberPointRecord' });

const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: MemberPointRecordDetail,
  destroyOnClose: true,
});

function onDetail(row: MemberPointRecordApi.PointRecordRespVO) {
  detailModalApi.setData(row).open();
}

const [Grid] = useVbenVxeGrid<MemberPointRecordApi.PointRecordRespVO>({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: (
          { page }: { page: { currentPage: number; pageSize: number } },
          formValues: MemberPointRecordApi.PointRecordPageReqVO,
        ) =>
          getMemberPointRecordPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          }),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberPointRecordApi.PointRecordRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <DetailModal />

    <Grid :table-title="$t('page.member.pointRecord.listTitle')">
      <template #point="{ row }">
        <span :class="row.point >= 0 ? 'text-success' : 'text-destructive'">
          {{ row.point > 0 ? `+${row.point}` : row.point }}
        </span>
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['member:point-record:query'],
              onClick: onDetail.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
