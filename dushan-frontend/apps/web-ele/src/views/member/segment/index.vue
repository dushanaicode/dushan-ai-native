<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberSegmentApi } from '#/api/member/segment';
import type { SwitchStatusValue } from '#/constants/status';

import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  clearMemberSegmentCache,
  deleteMemberSegment,
  getMemberSegmentPage,
  updateMemberSegmentStatus,
} from '#/api/member/segment';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import MemberSegmentForm from './modules/form.vue';
import MemberSegmentMembersModal from './modules/members-modal.vue';

defineOptions({ name: 'MemberSegment' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: MemberSegmentForm,
  destroyOnClose: true,
});
const [MembersModal, membersModalApi] = useVbenModal({
  connectedComponent: MemberSegmentMembersModal,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  formModalApi.setData(null).open();
}

function onEdit(row: MemberSegmentApi.SegmentRespVO) {
  formModalApi.setData(row).open();
}

function onPreviewMembers(row: MemberSegmentApi.SegmentRespVO) {
  membersModalApi.setData(row).open();
}

async function onClearCache(row: MemberSegmentApi.SegmentRespVO) {
  if (!operation.isCurrent()) return;
  const targetId = row.id;
  const confirmed = await confirm({
    content: $t('page.member.segment.confirmRefresh', [row.name]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return;

  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('page.member.segment.refreshing', [row.name]),
  });
  try {
    await clearMemberSegmentCache(targetId, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onDelete(row: MemberSegmentApi.SegmentRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });
  try {
    await deleteMemberSegment(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onStatusChange(
  status: SwitchStatusValue,
  row: MemberSegmentApi.SegmentRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(DICT_TYPE.COMMON_STATUS, status);
  const confirmed = await confirm({
    content: $t('page.member.segment.confirmStatus', [row.name, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateMemberSegmentStatus(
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

const [Grid, gridApi] = useVbenVxeGrid<MemberSegmentApi.SegmentRespVO>({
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
          formValues: MemberSegmentApi.SegmentPageReqVO,
        ) =>
          getMemberSegmentPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          }),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberSegmentApi.SegmentRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />
    <MembersModal />

    <Grid :table-title="$t('page.member.segment.listTitle')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.member.segment.label'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['member:segment:create'],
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
              auth: ['member:segment:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('page.member.segment.preview'),
              type: 'text',
              icon: ACTION_ICON.VIEW,
              auth: ['member:segment:query'],
              onClick: onPreviewMembers.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['member:segment:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.name]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
          :drop-down-actions="[
            {
              label: $t('page.member.segment.refresh'),
              icon: ACTION_ICON.REFRESH,
              auth: ['member:segment:update'],
              onClick: onClearCache.bind(null, row),
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
