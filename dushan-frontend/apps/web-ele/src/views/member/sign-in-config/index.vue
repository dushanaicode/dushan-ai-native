<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberSignInConfigApi } from '#/api/member/sign-in-config';
import type { SwitchStatusValue } from '#/constants/status';

import { confirm, Page, useVbenModal } from '@vben/common-ui';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteMemberSignInConfig,
  getMemberSignInConfigList,
  updateMemberSignInConfigStatus,
} from '#/api/member/sign-in-config';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns } from './data';
import MemberSignInConfigForm from './modules/form.vue';

defineOptions({ name: 'MemberSignInConfig' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [FormModal, formModalApi] = useVbenModal({
  connectedComponent: MemberSignInConfigForm,
  destroyOnClose: true,
});

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  formModalApi.setData(null).open();
}

function onEdit(row: MemberSignInConfigApi.SignInConfigRespVO) {
  formModalApi.setData(row).open();
}

async function onDelete(row: MemberSignInConfigApi.SignInConfigRespVO) {
  if (!operation.isCurrent()) return;
  const label = $t('page.member.signIn.rule', [row.day]);
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [label]),
  });
  try {
    await deleteMemberSignInConfig(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [label]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onStatusChange(
  status: SwitchStatusValue,
  row: MemberSignInConfigApi.SignInConfigRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(DICT_TYPE.COMMON_STATUS, status);
  const confirmed = await confirm({
    content: $t('page.member.signIn.confirmStatus', [row.day, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateMemberSignInConfigStatus(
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
  useVbenVxeGrid<MemberSignInConfigApi.SignInConfigRespVO>({
    gridOptions: {
      columns: useGridColumns(onStatusChange),
      height: 'auto',
      keepSource: true,
      pagerConfig: { enabled: false },
      proxyConfig: {
        ajax: {
          query: () => getMemberSignInConfigList(),
        },
      },
      rowConfig: { keyField: 'id' },
      toolbarConfig: { refresh: true },
    } as VxeTableGridOptions<MemberSignInConfigApi.SignInConfigRespVO>,
  });
</script>

<template>
  <Page auto-content-height>
    <FormModal @success="handleRefresh" />

    <Grid :table-title="$t('page.member.signIn.configTitle')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.member.signIn.ruleLabel'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['member:sign-in-config:create'],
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
              auth: ['member:sign-in-config:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['member:sign-in-config:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.member.signIn.rule', [row.day]),
                ]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
