<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberLevelRecordApi } from '#/api/member/level-record';

import { Page, useVbenModal } from '@vben/common-ui';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getMemberLevelRecordPage } from '#/api/member/level-record';
import { $t } from '#/locales';

import { useGridColumns, useGridFormSchema } from './data';
import MemberLevelRecordDetail from './modules/detail.vue';

defineOptions({ name: 'MemberLevelRecord' });

const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: MemberLevelRecordDetail,
  destroyOnClose: true,
});

function onDetail(row: MemberLevelRecordApi.LevelRecordRespVO) {
  detailModalApi.setData(row).open();
}

const [Grid] = useVbenVxeGrid<MemberLevelRecordApi.LevelRecordRespVO>({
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
          formValues: MemberLevelRecordApi.LevelRecordPageReqVO,
        ) =>
          getMemberLevelRecordPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          }),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberLevelRecordApi.LevelRecordRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <DetailModal />

    <Grid :table-title="$t('page.member.levelRecord.listTitle')">
      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['member:level-record:query'],
              onClick: onDetail.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
