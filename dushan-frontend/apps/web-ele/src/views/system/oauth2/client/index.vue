<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemOAuth2ClientApi } from '#/api/system/oauth2/client';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteOAuth2Client,
  deleteOAuth2ClientList,
  getOAuth2ClientPage,
  updateOAuth2ClientStatus,
} from '#/api/system/oauth2/client';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import OAuth2ClientForm from './modules/form.vue';

defineOptions({ name: 'SystemOAuth2Client' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [OAuth2ClientFormModal, oauth2ClientFormModalApi] = useVbenModal({
  connectedComponent: OAuth2ClientForm,
  destroyOnClose: true,
});

const checkedIds = ref<string[]>([]);

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  oauth2ClientFormModalApi.setData(null).open();
}

function onEdit(row: SystemOAuth2ClientApi.OAuth2ClientRespVO) {
  oauth2ClientFormModalApi.setData(row).open();
}

async function onDelete(row: SystemOAuth2ClientApi.OAuth2ClientRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.name]),
  });

  try {
    await deleteOAuth2Client(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.name]));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function onDeleteBatch(selection: string[]) {
  if (!operation.isCurrent() || selection !== checkedIds.value) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting'),
  });

  try {
    await deleteOAuth2ClientList(checkedIds.value, operation.config);
    if (!operation.isCurrent()) return;
    checkedIds.value = [];
    ElMessage.success($t('ui.actionMessage.deleteSuccess'));
    handleRefresh();
  } finally {
    loadingInstance.close();
  }
}

async function handleStatusChange(
  newStatus: number,
  row: SystemOAuth2ClientApi.OAuth2ClientRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.system.common.confirmStatus', [row.name, statusLabel]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateOAuth2ClientStatus(targetId, newStatus, operation.config);
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemOAuth2ClientApi.OAuth2ClientRespVO[];
}) {
  checkedIds.value = records.map((item) => item.id);
}

const [Grid, gridApi] = useVbenVxeGrid({
  formOptions: {
    schema: useGridFormSchema(),
  },
  gridEvents: {
    checkboxAll: handleRowCheckboxChange,
    checkboxChange: handleRowCheckboxChange,
  },
  gridOptions: {
    columns: useGridColumns(handleStatusChange),
    height: 'auto',
    keepSource: true,
    proxyConfig: {
      ajax: {
        query: async ({ page }, formValues) => {
          return await getOAuth2ClientPage({
            ...formValues,
            page: page.currentPage,
            pageSize: page.pageSize,
          });
        },
      },
    },
    rowConfig: {
      keyField: 'id',
    },
    toolbarConfig: {
      refresh: true,
      search: true,
    },
  } as VxeTableGridOptions<SystemOAuth2ClientApi.OAuth2ClientRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <OAuth2ClientFormModal @success="handleRefresh" />

    <Grid :table-title="$t('page.system.oauth2.entity')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.system.oauth2.entity'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['system:oauth2:client:create'],
              onClick: onCreate,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['system:oauth2:client:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.system.oauth2.batchCount', [checkedIds.length]),
                ]),
                confirm: onDeleteBatch.bind(null, checkedIds),
              },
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
              auth: ['system:oauth2:client:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['system:oauth2:client:delete'],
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
