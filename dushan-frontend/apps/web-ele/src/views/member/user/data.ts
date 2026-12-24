import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { MemberUserApi } from '#/api/member/user';
import type { DescriptionItemSchema } from '#/components';
import type { SwitchStatusValue } from '#/constants/status';

import { h } from 'vue';

import { formatDateTime } from '@vben/utils';

import { ElTag } from 'element-plus';

import { z } from '#/adapter/form';
import { normalizeCalendarDate } from '#/api/member/calendar-date';
import { getSimpleMemberGroupList } from '#/api/member/group';
import { getSimpleMemberLevelList } from '#/api/member/level';
import { getSimpleMemberTagList } from '#/api/member/tag';
import { getAreaTree } from '#/api/system/area';
import { DictTag } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { createFilePorts } from '#/services/file/ports';
import { getRangePickerDefaultProps } from '#/utils/range-picker';
import { isIpNotInitializedError } from '#/views/system/area/data';

export interface MemberUserFormAreaState {
  reason: string;
  unavailable: boolean;
}

export function useFormSchema(
  areaState?: MemberUserFormAreaState,
): VbenFormSchema[] {
  const dictionary = useDictionary();

  async function loadAreaTree() {
    try {
      const tree = await getAreaTree();
      if (areaState) {
        areaState.unavailable = false;
        areaState.reason = '';
      }
      return tree;
    } catch (error) {
      if (isIpNotInitializedError(error)) {
        if (areaState) {
          areaState.unavailable = true;
          areaState.reason = $t('page.member.user.areaDisabledReason');
        }
        return [];
      }
      if (areaState) {
        areaState.unavailable = true;
        areaState.reason = $t('page.member.user.areaLoadFailedReason');
      }
      throw error;
    }
  }
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 30,
        placeholder: $t('page.member.user.nicknamePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'nickname',
      label: $t('page.member.user.nickname'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 30,
        placeholder: $t('page.member.user.namePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.member.user.name'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 11,
        placeholder: $t('page.member.user.mobilePlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'mobile',
      label: $t('page.member.user.mobile'),
      rules: 'mobile',
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        maxlength: 50,
        placeholder: $t('page.member.user.emailPlaceholder'),
        showWordLimit: true,
      },
      fieldName: 'email',
      label: $t('page.member.user.email'),
      rules: z
        .union([
          z.string().email($t('page.member.user.emailInvalid')),
          z.literal(''),
        ])
        .optional(),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.SYSTEM_USER_SEX, 'number'),
      }),
      fieldName: 'sex',
      label: $t('page.member.user.sex'),
    },
    {
      component: 'DatePicker',
      componentProps: {
        clearable: true,
        format: 'YYYY-MM-DD',
        placeholder: $t('page.member.user.birthdayPlaceholder'),
        type: 'date',
        valueFormat: 'YYYY-MM-DD',
      },
      fieldName: 'birthday',
      label: $t('page.member.user.birthday'),
    },
    {
      component: 'ApiTreeSelect',
      componentProps: () => ({
        api: loadAreaTree,
        checkStrictly: true,
        childrenField: 'children',
        clearable: true,
        disabled: areaState ? areaState.unavailable : false,
        labelField: 'name',
        placeholder:
          areaState && areaState.unavailable
            ? $t('page.member.user.areaUnavailablePlaceholder')
            : $t('page.member.user.areaPlaceholder'),
        valueField: 'id',
      }),
      fieldName: 'areaId',
      label: $t('page.member.user.area'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberGroupList,
        clearable: true,
        labelField: 'name',
        placeholder: $t('page.member.user.groupPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'groupId',
      label: $t('page.member.user.group'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberTagList,
        clearable: true,
        collapseTags: true,
        collapseTagsTooltip: true,
        labelField: 'name',
        multiple: true,
        placeholder: $t('page.member.user.tagPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'tagIds',
      label: $t('page.member.user.tag'),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'ImageUpload',
      componentProps: {
        helpText: $t('page.member.user.avatarHelp'),
        maxNumber: 1,
        maxSize: 2,
        ports: createFilePorts('avatar'),
      },
      fieldName: 'avatar',
      formItemClass: 'md:col-span-2',
      label: $t('page.member.user.avatar'),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.member.user.markPlaceholder'),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'mark',
      formItemClass: 'md:col-span-2',
      label: $t('page.member.user.mark'),
    },
  ];
}

export function useBatchTagFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: [
          { label: $t('page.member.user.batchTagAdd'), value: 'add' },
          { label: $t('page.member.user.batchTagRemove'), value: 'remove' },
        ],
      },
      fieldName: 'action',
      label: $t('page.member.user.batchAction'),
      rules: z.enum(['add', 'remove']).default('add'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberTagList,
        clearable: true,
        collapseTags: true,
        collapseTagsTooltip: true,
        labelField: 'name',
        multiple: true,
        placeholder: $t('page.member.user.tagPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'tagIds',
      label: $t('page.member.user.tag'),
      rules: z.array(z.string()).min(1, $t('page.member.user.tagMinOne')),
    },
  ];
}

export function useLevelFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'nickname',
      label: $t('page.member.user.nickname'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberLevelList,
        clearable: true,
        labelField: 'name',
        placeholder: $t('page.member.user.levelClearablePlaceholder'),
        valueField: 'id',
      },
      fieldName: 'levelId',
      label: $t('page.member.user.level'),
    },
    {
      component: 'Textarea',
      componentProps: {
        clearable: true,
        maxlength: 255,
        placeholder: $t('page.member.user.changeReasonPlaceholder'),
        rows: 3,
        showWordLimit: true,
      },
      fieldName: 'reason',
      label: $t('page.member.user.changeReason'),
      rules: z
        .string({ message: $t('page.member.user.changeReasonPlaceholder') })
        .trim()
        .min(1, $t('page.member.user.changeReasonRequired'))
        .max(255, $t('page.member.user.changeReasonMax')),
    },
  ];
}

export function usePointFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      dependencies: {
        show: () => false,
        triggerFields: [''],
      },
      fieldName: 'id',
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'nickname',
      label: $t('page.member.user.nickname'),
    },
    {
      component: 'Input',
      componentProps: {
        disabled: true,
      },
      fieldName: 'currentPoint',
      label: $t('page.member.user.currentPoint'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        placeholder: $t('page.member.user.pointDeltaPlaceholder'),
        precision: 0,
        step: 1,
      },
      fieldName: 'changePoint',
      help: $t('page.member.user.pointDeltaHelp'),
      label: $t('page.member.user.pointDelta'),
      rules: z
        .number({ message: $t('page.member.user.pointDeltaRequired') })
        .int($t('page.member.user.pointDeltaInt'))
        .refine((value) => value !== 0, $t('page.member.user.pointDeltaNonZero')),
    },
  ];
}

export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.nicknamePlaceholder'),
      },
      fieldName: 'nickname',
      label: $t('page.member.user.nickname'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.mobilePlaceholder'),
      },
      fieldName: 'mobile',
      label: $t('page.member.user.mobile'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.member.user.emailPlaceholder'),
      },
      fieldName: 'email',
      label: $t('page.member.user.email'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.member.user.statusPlaceholder'),
      }),
      fieldName: 'status',
      label: $t('page.member.user.status'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberLevelList,
        clearable: true,
        labelField: 'name',
        placeholder: $t('page.member.user.levelPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'levelId',
      label: $t('page.member.user.level'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberGroupList,
        clearable: true,
        labelField: 'name',
        placeholder: $t('page.member.user.groupPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'groupId',
      label: $t('page.member.user.group'),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleMemberTagList,
        clearable: true,
        collapseTags: true,
        collapseTagsTooltip: true,
        labelField: 'name',
        multiple: true,
        placeholder: $t('page.member.user.tagPlaceholder'),
        valueField: 'id',
      },
      fieldName: 'tagIds',
      label: $t('page.member.user.tag'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'loginDate',
      label: $t('page.member.user.loginDate'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.member.user.registerDate'),
    },
  ];
}

export function useGridColumns(
  onStatusChange: (
    status: SwitchStatusValue,
    row: MemberUserApi.UserRespVO,
  ) => Promise<boolean>,
): VxeTableGridOptions<MemberUserApi.UserRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    { field: 'id', minWidth: 160, title: $t('page.member.user.id') },
    {
      align: 'left',
      field: 'nickname',
      minWidth: 180,
      slots: { default: 'user' },
      title: $t('page.member.user.info'),
    },
    { field: 'mobile', minWidth: 130, title: $t('page.member.user.mobile') },
    {
      field: 'levelName',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 110,
      title: $t('page.member.user.level'),
    },
    {
      field: 'groupName',
      formatter: ({ cellValue }) => cellValue ?? '-',
      minWidth: 110,
      title: $t('page.member.user.group'),
    },
    {
      field: 'tagNames',
      minWidth: 180,
      showOverflow: false,
      slots: { default: 'tags' },
      title: $t('page.member.user.tag'),
    },
    { field: 'point', minWidth: 90, title: $t('page.member.user.point') },
    {
      field: 'experience',
      minWidth: 90,
      title: $t('page.member.user.experience'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['member:user:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'loginDate',
      formatter: 'formatDateTime',
      minWidth: 170,
      title: $t('page.member.user.lastLoginDate'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 170,
      title: $t('page.member.user.registerDate'),
    },
    {
      field: 'operation',
      fixed: 'right',
      minWidth: 200,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}

export function useDetailSchema(): DescriptionItemSchema[] {
  return [
    { field: 'id', label: $t('page.member.user.id') },
    {
      content: (data) => data.username ?? '-',
      field: 'username',
      label: $t('page.member.user.username'),
    },
    {
      content: (data) => data.nickname ?? '-',
      field: 'nickname',
      label: $t('page.member.user.nickname'),
    },
    {
      content: (data) => data.name ?? '-',
      field: 'name',
      label: $t('page.member.user.name'),
    },
    {
      content: (data) =>
        data.mobile === null
          ? '-'
          : data.mobile.replace(/^(\d{3})\d{4}(\d{4})$/, '$1****$2'),
      field: 'mobile',
      label: $t('page.member.user.mobile'),
    },
    {
      content: (data) => data.email ?? '-',
      field: 'email',
      label: $t('page.member.user.email'),
    },
    {
      content: (data) =>
        data.sex === null || data.sex === undefined
          ? '-'
          : h(DictTag, { type: DICT_TYPE.SYSTEM_USER_SEX, value: data.sex }),
      field: 'sex',
      label: $t('page.member.user.sex'),
    },
    {
      content: (data) => normalizeCalendarDate(data.birthday) ?? '-',
      field: 'birthday',
      label: $t('page.member.user.birthday'),
    },
    {
      content: (data) => data.areaName ?? '-',
      field: 'areaName',
      label: $t('page.member.user.area'),
    },
    {
      content: (data) =>
        h(DictTag, { type: DICT_TYPE.COMMON_STATUS, value: data.status }),
      field: 'status',
      label: $t('page.member.user.status'),
    },
    {
      content: (data) => data.levelName ?? '-',
      field: 'levelName',
      label: $t('page.member.user.level'),
    },
    {
      content: (data) => data.groupName ?? '-',
      field: 'groupName',
      label: $t('page.member.user.group'),
    },
    { field: 'point', label: $t('page.member.user.pointBalance') },
    { field: 'experience', label: $t('page.member.user.memberExperience') },
    {
      content: (data) => {
        const tagNames = (data as MemberUserApi.UserRespVO).tagNames;
        if (tagNames.length === 0) {
          return '-';
        }
        return h(
          'div',
          { class: 'flex flex-wrap gap-1' },
          tagNames.map((name) =>
            h(ElTag, { key: name, size: 'small', type: 'info' }, () => name),
          ),
        );
      },
      field: 'tagNames',
      label: $t('page.member.user.tag'),
      span: 2,
    },
    {
      content: (data) =>
        data.registerTerminal === null || data.registerTerminal === undefined
          ? '-'
          : h(DictTag, {
              type: DICT_TYPE.TERMINAL,
              value: data.registerTerminal,
            }),
      field: 'registerTerminal',
      label: $t('page.member.user.registerTerminal'),
    },
    {
      content: (data) => data.registerIp ?? '-',
      field: 'registerIp',
      label: $t('page.member.user.registerIp'),
    },
    {
      content: (data) => data.loginIp ?? '-',
      field: 'loginIp',
      label: $t('page.member.user.lastLoginIp'),
    },
    {
      content: (data) =>
        data.loginDate ? formatDateTime(data.loginDate) : '-',
      field: 'loginDate',
      label: $t('page.member.user.lastLoginDate'),
    },
    {
      content: (data) =>
        data.createTime ? formatDateTime(data.createTime) : '-',
      field: 'createTime',
      label: $t('page.member.user.registerDate'),
    },
    {
      content: (data) => data.mark ?? '-',
      field: 'mark',
      label: $t('page.member.user.mark'),
      span: 2,
    },
  ];
}
