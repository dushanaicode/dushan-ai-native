<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberProfileIndexApi } from '#/api/member/profile-index';
import type { SwitchStatusValue } from '#/constants/status';

import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteMemberProfileIndex,
  getMemberProfileIndexPage,
  updateMemberProfileIndexStatus,
} from '#/api/member/profile-index';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import MemberProfileIndexDetail from './modules/detail.vue';
import MemberProfileIndexForm from './modules/form.vue';

defineOptions({ name: 'MemberProfileIndex' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: MemberProfileIndexForm,
  destroyOnClose: true,
});
const [DetailModal, detailModalApi] = useVbenModal({
  connectedComponent: MemberProfileIndexDetail,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  formModalApi.setData(null).open();
}

function onEdit(row: MemberProfileIndexApi.ProfileIndexRespVO) {
  formModalApi.setData(row).open();
}

function onDetail(row: MemberProfileIndexApi.ProfileIndexRespVO) {
  detailModalApi.setData(row).open();
}

async function onDelete(row: MemberProfileIndexApi.ProfileIndexRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });
  try {
    await deleteMemberProfileIndex(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onStatusChange(
  status: SwitchStatusValue,
  row: MemberProfileIndexApi.ProfileIndexRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(DICT_TYPE.COMMON_STATUS, status);
  const confirmed = await confirm({
    content: $t('page.member.profileIndex.confirmStatus', [
      row.name,
      statusLabel,
    ]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateMemberProfileIndexStatus(
    {
      id: targetId,
      status,
    },
    operation.config,
  );
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

const [Grid, gridApi] =
  useVbenVxeGrid<MemberProfileIndexApi.ProfileIndexRespVO>({
    formOptions: {
      schema: useGridFormSchema(),
    },
    gridOptions: {
      columns: useGridColumns(onStatusChange),
      height: 'auto',
      keepSource: true,
      proxyConfig: {
        ajax: {
          query: (
            { page }: { page: { currentPage: number; pageSize: number } },
            formValues: MemberProfileIndexApi.ProfileIndexPageReqVO,
          ) =>
            getMemberProfileIndexPage({
              ...formValues,
              page: page.currentPage,
              pageSize: page.pageSize,
            }),
        },
      },
      rowConfig: { keyField: 'id' },
      toolbarConfig: { refresh: true, search: true },
    } as VxeTableGridOptions<MemberProfileIndexApi.ProfileIndexRespVO>,
  });
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />
    <DetailModal />

    <Grid :table-title="$t('page.member.profileIndex.listTitle')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.member.profileIndex.label'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['member:profile-index:create'],
              onClick: onCreate,
            },
          ]"
        />
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.detail'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['member:profile-index:query'],
              onClick: onDetail.bind(null, row),
            },
            {
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['member:profile-index:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['member:profile-index:delete'],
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
