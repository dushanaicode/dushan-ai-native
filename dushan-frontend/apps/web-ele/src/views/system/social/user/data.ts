import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemSocialUserApi } from '#/api/system/social/user';
import type { DescriptionItemSchema } from '#/components';

import { h } from 'vue';

import { $t } from '@vben/locales';
import { formatDateTime } from '@vben/utils';

import { ElImage, ElTag } from 'element-plus';

import { getSocialProviderTypes } from '#/api/system/social/client';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

export type SocialProviderNameResolver = (type?: number) => string;

/** 列表的搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSocialProviderTypes,
        clearable: true,
        labelField: 'name',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.socialClient.provider'),
        ]),
        valueField: 'type',
      },
      fieldName: 'type',
      label: $t('page.system.socialClient.provider'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.user.nickname'),
        ]),
      },
      fieldName: 'nickname',
      label: $t('page.system.user.nickname'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.socialUser.openId'),
        ]),
      },
      fieldName: 'openid',
      label: $t('page.system.socialUser.openId'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.system.common.createTime'),
    },
  ];
}

/** 列表的字段 */
export function useGridColumns(): VxeTableGridOptions<SystemSocialUserApi.SocialUserRespVO>['columns'] {
  return [
    {
      field: 'type',
      minWidth: 130,
      slots: { default: 'type' },
      title: $t('page.system.socialClient.provider'),
    },
    {
      field: 'openid',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.system.socialUser.openId'),
    },
    {
      field: 'nickname',
      minWidth: 140,
      title: $t('page.system.user.nickname'),
    },
    {
      cellRender: {
        name: 'CellImage',
        props: {
          fit: 'cover',
          style: 'width: 36px; height: 36px; border-radius: 50%;',
        },
      },
      field: 'avatar',
      title: $t('page.system.socialUser.avatar'),
      width: 90,
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      field: 'updateTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.socialUser.updateTime'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 90,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}

/** 详情页的字段 */
export function useDetailSchema(
  resolveProviderName?: SocialProviderNameResolver,
): DescriptionItemSchema[] {
  return [
    {
      content: (data) =>
        data?.type === undefined || data?.type === null
          ? '-'
          : h(ElTag, null, () =>
              resolveProviderName
                ? resolveProviderName(data.type)
                : String(data.type),
            ),
      field: 'type',
      label: $t('page.system.socialClient.provider'),
    },
    {
      field: 'nickname',
      label: $t('page.system.user.nickname'),
    },
    {
      content: (data) =>
        data?.avatar
          ? h(ElImage, {
              fit: 'cover',
              hideOnClickModal: true,
              previewSrcList: [data.avatar],
              previewTeleported: true,
              src: data.avatar,
              style: 'width: 40px; height: 40px; border-radius: 50%;',
            })
          : '-',
      field: 'avatar',
      label: $t('page.system.socialUser.avatar'),
    },
    {
      field: 'openid',
      label: $t('page.system.socialUser.openId'),
    },
    {
      content: (data) =>
        data?.createTime ? formatDateTime(data.createTime) : '-',
      field: 'createTime',
      label: $t('page.system.common.createTime'),
    },
    {
      content: (data) =>
        data?.updateTime ? formatDateTime(data.updateTime) : '-',
      field: 'updateTime',
      label: $t('page.system.socialUser.updateTime'),
    },
  ];
}
