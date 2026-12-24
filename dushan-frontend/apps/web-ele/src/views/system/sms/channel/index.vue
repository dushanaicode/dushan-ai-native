<script lang="ts" setup>
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSmsChannelApi } from '#/api/system/sms/channel';

import { ref } from 'vue';

import { confirm, Page, useVbenModal } from '@vben/common-ui';
import { isEmpty } from '@vben/utils';

import { ElLoading, ElMessage, ElMessageBox } from 'element-plus';

import { ACTION_ICON, TableAction, useVbenVxeGrid } from '#/adapter/vxe-table';
import {
  deleteSmsChannel,
  deleteSmsChannelList,
  getSmsChannelCallbackUrl,
  getSmsChannelPage,
  updateSmsChannelStatus,
} from '#/api/system/sms/channel';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { useSessionOperation } from '#/services/session/operation';

import { useGridColumns, useGridFormSchema } from './data';
import SmsChannelForm from './modules/form.vue';

defineOptions({ name: 'SystemSmsChannel' });

const operation = useSessionOperation();

const dictionary = useDictionary();

const [SmsChannelFormModal, smsChannelFormModalApi] = useVbenModal({
  connectedComponent: SmsChannelForm,
  destroyOnClose: true,
});

const checkedIds = ref<string[]>([]);

function handleRefresh() {
  gridApi.query();
}

function onCreate() {
  smsChannelFormModalApi.setData(null).open();
}

function onEdit(row: SystemSmsChannelApi.SmsChannelRespVO) {
  smsChannelFormModalApi.setData(row).open();
}

async function onCallbackUrl(row: SystemSmsChannelApi.SmsChannelRespVO) {
  const url = await getSmsChannelCallbackUrl(row.id);
  await ElMessageBox.alert(url, $t('page.system.smsChannel.receiptTitle'), {
    confirmButtonText: $t('ui.widgets.search.close'),
    customClass: 'break-all',
    showClose: false,
    closeOnPressEscape: false,
  });
}

async function onDelete(row: SystemSmsChannelApi.SmsChannelRespVO) {
  if (!operation.isCurrent()) return;
  const loadingInstance = ElLoading.service({
    fullscreen: true,
    text: $t('ui.actionMessage.deleting', [row.signature]),
  });

  try {
    await deleteSmsChannel(row.id, operation.config);
    if (!operation.isCurrent()) return;
    ElMessage.success($t('ui.actionMessage.deleteSuccess', [row.signature]));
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
    await deleteSmsChannelList(checkedIds.value, operation.config);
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
  row: SystemSmsChannelApi.SmsChannelRespVO,
): Promise<boolean> {
  if (!operation.isCurrent()) return false;
  const targetId = row.id;
  const statusLabel = dictionary.getDictLabel(
    DICT_TYPE.COMMON_STATUS,
    newStatus,
  );
  const confirmed = await confirm({
    content: $t('page.system.common.confirmStatus', [
      row.signature,
      statusLabel,
    ]),
  }).then(
    () => true,
    () => false,
  );
  if (!confirmed || !operation.isCurrent()) return false;
  await updateSmsChannelStatus(targetId, newStatus, operation.config);
  if (!operation.isCurrent()) return false;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  return true;
}

function handleRowCheckboxChange({
  records,
}: {
  records: SystemSmsChannelApi.SmsChannelRespVO[];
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
          return await getSmsChannelPage({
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
  } as VxeTableGridOptions<SystemSmsChannelApi.SmsChannelRespVO>,
});
</script>

<template>
  <Page auto-content-height>
    <SmsChannelFormModal @success="handleRefresh" />

    <Grid :table-title="$t('page.system.smsChannel.entity')">
      <template #toolbar-tools>
        <TableAction
          :actions="[
            {
              label: $t('ui.actionTitle.create', [
                $t('page.system.smsChannel.entity'),
              ]),
              type: 'primary',
              icon: ACTION_ICON.ADD,
              auth: ['system:sms:channel:create'],
              onClick: onCreate,
            },
            {
              label: $t('ui.actionTitle.deleteBatch'),
              type: 'danger',
              icon: ACTION_ICON.DELETE,
              disabled: isEmpty(checkedIds),
              auth: ['system:sms:channel:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [
                  $t('page.system.smsChannel.batchCount', [checkedIds.length]),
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
              auth: ['system:sms:channel:update'],
              onClick: onEdit.bind(null, row),
            },
            {
              label: $t('page.system.smsChannel.receipt'),
              type: 'text',
              auth: ['system:sms:channel:update'],
              onClick: onCallbackUrl.bind(null, row),
            },
            {
              label: $t('common.delete'),
              type: 'text',
              danger: true,
              icon: ACTION_ICON.DELETE,
              auth: ['system:sms:channel:delete'],
              popConfirm: {
                title: $t('ui.actionMessage.deleteConfirm', [row.signature]),
                confirm: onDelete.bind(null, row),
              },
            },
          ]"
        />
      </template>
    </Grid>
  </Page>
</template>
