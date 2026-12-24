<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberTagApi } from '#/api/member/tag';

import { Page, useVbenModal } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import { deleteMemberTag, getMemberTagPage } from '#/api/member/tag';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import MemberTagForm from './modules/form.vue';

defineOptions({ name: 'MemberTag' });

const operation = useSessionOperation();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: MemberTagForm,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  formModalApi.setData(null).open();
}

function onEdit(row: MemberTagApi.TagRespVO) {
  formModalApi.setData(row).open();
}

async function onDelete(row: MemberTagApi.TagRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });
  try {
    await deleteMemberTag(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

const [Grid, gridApi] = useVbenVxeGrid<MemberTagApi.TagRespVO>({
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
          formValues: MemberTagApi.TagPageReqVO,
        ) =>
          getMemberTagPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          }),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberTagApi.TagRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />

    <Grid :table-title="$t('page.member.tag.listTitle')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [$t('page.member.tag.label')]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['member:tag:create'],
              onClick: onCreate,
            },
          ]"
        />
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['member:tag:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['member:tag:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
