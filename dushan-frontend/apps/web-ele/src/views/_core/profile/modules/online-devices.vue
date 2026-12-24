<script setup lang="tsx">
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { ProfileApi } from '#/api/core/profile';

import { confirm } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import { ElBadge, ElButton, ElMessage } from 'element-plus';

import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { getUserOnlineDevices, kickoutOnlineDevice } from '#/api/core/profile';
import { parseListResult } from '#/api/response';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

const operation = useSessionOperation();

type DeviceRow = ProfileApi.ProfileOnlineDeviceVO;

// 登录记录保留当时的地址文本，仅转换 IP 服务生成的固定分类。
function formatLocation(value: DeviceRow['loginLocation']) {
  switch (value) {
    case '内网IP': {
      return $t('page.profile.privateIp');
    }
    case '回环地址': {
      return $t('page.profile.loopback');
    }
    case '链路本地地址': {
      return $t('page.profile.linkLocal');
    }
    case '非公网地址': {
      return $t('page.profile.nonPublic');
    }
    default: {
      return value || '-';
    }
  }
}

function formatDeviceName(deviceName?: null | string) {
  return deviceName?.trim() || $t('page.profile.unknownDevice');
}

async function handleKickout(row: DeviceRow) {
  if (!operation.isCurrent()) return;
  const targetId = row.tokenId;
  if (row.isCurrent || !row.online) {
    return;
  }
  try {
    await confirm({
      content: $t('page.profile.confirmKickout', [formatDeviceName(row.deviceName)]),
    });
  } catch (error) {
    if (error instanceof Error && error.message === 'dialog cancelled') return;
    throw error;
  }
  if (!operation.isCurrent()) return;
  await kickoutOnlineDevice(targetId, operation.config);
  if (!operation.isCurrent()) return;
  ElMessage.success($t('ui.actionMessage.operationSuccess'));
  await gridApi.reload();
}

function useGridColumns(): VxeTableGridOptions<DeviceRow>['columns'] {
  return [
    {
      align: 'left',
      field: 'deviceName',
      minWidth: 180,
      slots: {
        default: ({ row }: { row: DeviceRow }) => {
          const deviceName = formatDeviceName(row.deviceName);
          return (
            <div class="w-full min-w-0 text-left">
              <div class="truncate" title={deviceName}>
                {deviceName}
              </div>
              {row.isCurrent && (
                <span class="mt-1 inline-flex rounded-sm bg-green-500 px-1.5 py-0.5 text-xs text-white">
                  {$t('page.profile.currentDevice')}
                </span>
              )}
            </div>
          );
        },
      },
      title: $t('page.profile.deviceName'),
    },
    {
      field: 'ipAddress',
      minWidth: 150,
      slots: {
        default: ({ row }: { row: DeviceRow }) => (
          <div>
            <div>{row.ipAddress || '-'}</div>
            <div class="text-xs text-muted-foreground">
              {formatLocation(row.loginLocation)}
            </div>
          </div>
        ),
      },
      title: $t('page.profile.ipAddress'),
    },
    {
      field: 'browser',
      minWidth: 180,
      slots: {
        default: ({ row }: { row: DeviceRow }) => (
          <div>
            <div>{row.browser || '-'}</div>
            <div class="text-xs text-muted-foreground">{row.os || '-'}</div>
          </div>
        ),
      },
      title: $t('page.profile.browserOs'),
    },
    {
      field: 'loginTime',
      formatter: ({ cellValue }) => String(formatDateTime(cellValue) || '-'),
      minWidth: 170,
      title: $t('page.profile.loginTime'),
    },
    {
      align: 'center',
      field: 'online',
      slots: {
        default: ({ row }: { row: DeviceRow }) => (
          <ElBadge
            type={row.online ? 'success' : 'info'}
            value={row.online ? $t('page.profile.online') : $t('page.profile.offline')}
          />
        ),
      },
      title: $t('page.profile.status'),
      width: 100,
    },
    {
      align: 'center',
      fixed: 'right',
      slots: {
        default: ({ row }: { row: DeviceRow }) =>
          !row.isCurrent && row.online ? (
            <ElButton link onClick={() => handleKickout(row)} type="danger">
              {$t('page.profile.kickout')}
            </ElButton>
          ) : (
            <span>-</span>
          ),
      },
      title: $t('page.profile.actions'),
      width: 100,
    },
  ];
}

const [Grid, gridApi] = useVbenVxeGrid({
  gridOptions: {
    columns: useGridColumns(),
    height: 'auto',
    keepSource: true,
    pagerConfig: {
      enabled: false,
    },
    proxyConfig: {
      ajax: {
        query: async () => {
          return parseListResult<DeviceRow>(await getUserOnlineDevices());
        },
      },
    },
    rowConfig: {
      height: 64,
      keyField: 'tokenId',
    },
    toolbarConfig: {
      enabled: false,
    },
  } as VxeTableGridOptions<DeviceRow>,
});
</script>

<template>
  <Grid />
</template>
