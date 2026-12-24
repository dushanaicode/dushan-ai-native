<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberExperienceRecordApi } from '#/api/member/experience-record';

import { Page, useVbenModal } from '@vben/common-ui';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { getMemberExperienceRecordPage } from '#/api/member/experience-record';
import { $t } from '#/locales';

import { useGridColumns, useGridFormSchema } from './data';
import MemberExperienceRecordDetail from './modules/detail.vue';

defineOptions({ name: 'MemberExperienceRecord' });

const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: MemberExperienceRecordDetail,
  destroyOnClose: true,
});

function onDetail(row: MemberExperienceRecordApi.ExperienceRecordRespVO) {
  detailModalApi.setData(row).open();
}

const [Grid] = useVbenVxeGrid<MemberExperienceRecordApi.ExperienceRecordRespVO>(
  {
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
            formValues: MemberExperienceRecordApi.ExperienceRecordPageReqVO,
          ) =>
            getMemberExperienceRecordPage({
              ...formValues,
              page: page.currentPage,
              pageSize: page.pageSize,
            }),
        },
      },
      rowConfig: { keyField: 'id' },
      toolbarConfig: { refresh: true, search: true },
    } as VxeTableGridOptions<MemberExperienceRecordApi.ExperienceRecordRespVO>,
  },
);
</script>

<template>
  <Page auto-content-height>
    <DetailModal />

    <Grid :table-title="$t('page.member.experienceRecord.listTitle')">
      <template #experience="{ row }">
        <span
          :class="row.experience >= 0 ? 'text-success' : 'text-destructive'"
        >
          {{ row.experience > 0 ? `+${row.experience}` : row.experience }}
        </span>
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['member:experience-record:query'],
              onClick: onDetail.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
