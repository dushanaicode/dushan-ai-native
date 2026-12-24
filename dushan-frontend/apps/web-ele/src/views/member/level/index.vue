<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberLevelApi } from '#/api/member/level';
import type { SwitchStatusValue } from '#/constants/status';

import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElImage, ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteMemberLevel,
  getMemberLevelList,
  updateMemberLevelStatus,
} from '#/api/member/level';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import MemberLevelForm from './modules/form.vue';

defineOptions({ name: 'MemberLevel' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: MemberLevelForm,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  formModalApi.setData(null).open();
}

function onEdit(row: MemberLevelApi.LevelRespVO) {
  formModalApi.setData(row).open();
}

async function onDelete(row: MemberLevelApi.LevelRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });
  try {
    await deleteMemberLevel(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onStatusChange(
  status: SwitchStatusValue,
  row: MemberLevelApi.LevelRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(DICT_TYPE.COMMON_STATUS, status);
  const confirmed = await confirm({
    content: $t('page.member.level.confirmStatus', [row.name, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateMemberLevelStatus(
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

const [Grid, gridApi] = useVbenVxeGrid<MemberLevelApi.LevelRespVO>({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridOptions: {
    columns: useGridColumns(onStatusChange),
    height: 'auto',
    keepSource: true,
    pagerConfig: { enabled: false },
    proxyConfig: {
      ajax: {
        query: (_params, formValues: MemberLevelApi.LevelListReqVO) =>
          getMemberLevelList(formValues),
      },
    },
    rowConfig: { keyField: 'id' },
    toolbarConfig: { refresh: true, search: true },
  } as VxeTableGridOptions<MemberLevelApi.LevelRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />

    <Grid :table-title="$t('page.member.level.listTitle')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.member.level.label'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['member:level:create'],
              onClick: onCreate,
            },
          ]"
        />
      </template>

      <template #icon="{ row }">
        <ElImage
          v-if="row.icon"
          :preview-src-list="[row.icon]"
          :src="row.icon"
          class="h-8 w-8 rounded"
          fit="cover"
          preview-teleported
        />
        <span v-else>-</span>
      </template>

      <template #actions="{ row }">
        <TableAction
          :actions="[
            {
              label: $t('common.edit'),
              type: 'text',
              icon: ACTION_ICON.EDIT,
              auth: ['member:level:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['member:level:delete'],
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
