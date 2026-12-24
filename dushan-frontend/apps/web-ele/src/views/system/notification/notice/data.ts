import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemDeptApi } from '#/api/system/dept';
import type { SystemNoticeApi } from '#/api/system/notification/notice';

import { useAccess } from '@vben/access';
import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getSimpleDeptList } from '#/api/system/dept';
import { getSimpleMailAccountList } from '#/api/system/mail/account';
import { SUPPORTED_NOTICE_CHANNELS } from '#/api/system/notification/notice';
import { getSimpleSmsTemplateList } from '#/api/system/sms/template';
import { DICT_TYPE } from '#/constants/dict-types';
import { UserTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';
import {
  createMemberSelectPorts,
  createUserSelectPorts,
} from '#/services/user-select/ports';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

interface DeptTreeNode extends SystemDeptApi.DeptSimpleRespVO {
  children?: DeptTreeNode[];
}

function buildDeptTree(list: SystemDeptApi.DeptSimpleRespVO[]): DeptTreeNode[] {
  const nodeMap = new Map<string, DeptTreeNode>();
  const roots: DeptTreeNode[] = [];

  for (const item of list) {
    nodeMap.set(item.id, { ...item });
  }

  for (const item of list) {
    const node = nodeMap.get(item.id);
    if (!node) continue;

    if (typeof item.parentId !== 'string' || item.parentId.length === 0) {
      throw new Error($t('page.system.dept.missingParent', [item.id]));
    }
    const parentId = item.parentId;
    const parentNode = nodeMap.get(parentId);
    if (parentId !== '0' && parentNode) {
      parentNode.children ||= [];
      parentNode.children.push(node);
    } else {
      roots.push(node);
    }
  }

  return roots;
}

const NOTICE_SUPPORTED_CHANNELS = new Set<string>(SUPPORTED_NOTICE_CHANNELS);

const NOTICE_SUPPORTED_USER_TYPES = new Set<number>([
  UserTypeEnum.ADMIN,
  UserTypeEnum.MEMBER,
]);

export function isNoticePushSupportedUserType(userType?: number): boolean {
  return userType !== undefined && NOTICE_SUPPORTED_USER_TYPES.has(userType);
}

function hasChannel(values: Record<string, any>, channel: string) {
  return Array.isArray(values.channels) && values.channels.includes(channel);
}

function requiredString(message: string) {
  return z
    .string({ invalid_type_error: message, required_error: message })
    .refine((value) => value.trim().length > 0, message);
}

function channelsRule() {
  return z
    .array(z.string(), {
      invalid_type_error: $t('ui.formRules.selectRequired', [
        $t('page.system.notice.channels'),
      ]),
      required_error: $t('ui.formRules.selectRequired', [
        $t('page.system.notice.channels'),
      ]),
    })
    .min(
      1,
      $t('ui.formRules.selectRequired', [$t('page.system.notice.channels')]),
    )
    .refine(
      (items) => items.every((item) => NOTICE_SUPPORTED_CHANNELS.has(item)),
      $t('page.system.notice.supportedChannels'),
    )
    .refine(
      (items) => new Set(items).size === items.length,
      $t('page.system.notice.duplicateChannels'),
    );
}

export function useFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  const { hasAccessByCodes, hasAccessByRoles } = useAccess();
  const canUseMailChannel =
    hasAccessByRoles(['super_admin']) &&
    hasAccessByCodes(['system:mail:account:query']);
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
        maxlength: 50,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.notice.name'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'title',
      label: $t('page.system.notice.name'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_NOTICE_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.notice.type'),
        ]),
      }),
      fieldName: 'type',
      label: $t('page.system.notice.type'),
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary
          .getDictOptions(DICT_TYPE.USER_TYPE, 'number')
          .filter(
            (option) =>
              typeof option.value === 'number' &&
              NOTICE_SUPPORTED_USER_TYPES.has(option.value),
          ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.userType'),
        ]),
      }),
      fieldName: 'userType',
      label: $t('page.system.common.userType'),
      rules: 'selectRequired',
    },
    {
      component: 'Select',
      componentProps: () => {
        const options = dictionary
          .getDictOptions(DICT_TYPE.SYSTEM_NOTIFICATION_CHANNEL, 'string')
          .filter(
            (option) =>
              typeof option.value === 'string' &&
              NOTICE_SUPPORTED_CHANNELS.has(option.value),
          );
        return {
          clearable: true,
          collapseTags: true,
          multiple: true,
          options: canUseMailChannel
            ? options
            : options.filter((option) => option.value !== 'MAIL'),
          placeholder: $t('ui.formRules.selectRequired', [
            $t('page.system.notice.channels'),
          ]),
        };
      },
      defaultValue: [],
      fieldName: 'channels',
      label: $t('page.system.notice.channels'),
      rules: channelsRule(),
    },
    {
      component: 'ApiSelect',
      componentProps: {
        api: getSimpleSmsTemplateList,
        clearable: true,
        labelField: 'name',
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.smsTemplate.entity'),
        ]),
        valueField: 'code',
      },
      dependencies: {
        rules: (values) =>
          hasChannel(values, 'SMS')
            ? requiredString(
                $t('ui.formRules.selectRequired', [
                  $t('page.system.smsTemplate.entity'),
                ]),
              )
            : z.string().optional(),
        show: (values) => hasChannel(values, 'SMS'),
        triggerFields: ['channels'],
      },
      fieldName: 'smsTemplateCode',
      label: $t('page.system.smsTemplate.entity'),
    },
    ...(canUseMailChannel
      ? [
          {
            component: 'ApiSelect',
            componentProps: {
              api: getSimpleMailAccountList,
              clearable: true,
              labelField: 'mail',
              placeholder: $t('ui.formRules.selectRequired', [
                $t('page.system.mailAccount.entity'),
              ]),
              valueField: 'id',
            },
            dependencies: {
              rules: (values: Record<string, any>) =>
                hasChannel(values, 'MAIL')
                  ? requiredString(
                      $t('ui.formRules.selectRequired', [
                        $t('page.system.mailAccount.entity'),
                      ]),
                    )
                  : z.string().optional(),
              show: (values: Record<string, any>) => hasChannel(values, 'MAIL'),
              triggerFields: ['channels'],
            },
            fieldName: 'mailAccountId',
            label: $t('page.system.mailAccount.entity'),
          },
        ]
      : []),
    {
      component: 'Input',
      componentProps: {
        maxlength: 30,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.publisher'),
        ]),
        showWordLimit: true,
      },
      fieldName: 'publisher',
      label: $t('page.system.common.publisher'),
      rules: requiredString(
        $t('ui.formRules.required', [$t('page.system.common.publisher')]),
      ),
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
      component: 'RichTextarea',
      componentProps: {
        imageDirectory: 'notice',
        minHeight: 260,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.notice.content'),
        ]),
      },
      fieldName: 'content',
      formItemClass: 'col-span-2',
      label: $t('page.system.notice.content'),
      rules: requiredString(
        $t('ui.formRules.required', [$t('page.system.notice.content')]),
      ),
    },
  ];
}

export const NOTICE_PUSH_MAX_USER_COUNT = 1000;
export const NOTICE_PUSH_MAX_DEPT_COUNT = 100;

export function usePushTargetFormSchema(userType: number): VbenFormSchema[] {
  if (!isNoticePushSupportedUserType(userType)) {
    throw new Error(
      $t('page.system.notice.unsupportedType', [String(userType)]),
    );
  }
  if (userType === UserTypeEnum.MEMBER) {
    return [
      {
        component: 'UserSelectFormField',
        componentProps: {
          multiple: true,
          placeholder: $t('ui.formRules.selectRequired', [
            $t('page.system.notice.members'),
          ]),
          ports: createMemberSelectPorts(),
          showDeptFilter: false,
        },
        fieldName: 'userIds',
        label: $t('page.system.notice.members'),
      },
    ];
  }

  return [
    {
      component: 'ApiTreeSelect',
      componentProps: {
        api: async () => {
          const data = await getSimpleDeptList();
          return buildDeptTree(data);
        },
        checkStrictly: true,
        childrenField: 'children',
        clearable: true,
        collapseTags: true,
        labelField: 'name',
        multiple: true,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.notice.departments'),
        ]),
        showCheckbox: true,
        defaultExpandAll: true,
        valueField: 'id',
      },
      fieldName: 'deptIds',
      label: $t('page.system.notice.departments'),
    },
    {
      component: 'UserSelectFormField',
      componentProps: {
        multiple: true,
        placeholder: $t('infraTools.websocket.selectUserPlaceholder'),
        ports: createUserSelectPorts(),
        showDeptFilter: true,
      },
      fieldName: 'userIds',
      label: $t('page.system.notice.users'),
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
        placeholder: $t('ui.formRules.required', [
          $t('page.system.notice.name'),
        ]),
      },
      fieldName: 'title',
      label: $t('page.system.notice.name'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_NOTICE_TYPE,
          'number',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.notice.type'),
        ]),
      }),
      fieldName: 'type',
      label: $t('page.system.notice.type'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.USER_TYPE, 'number'),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.common.userType'),
        ]),
      }),
      fieldName: 'userType',
      label: $t('page.system.common.userType'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        collapseTags: true,
        multiple: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.SYSTEM_NOTIFICATION_CHANNEL,
          'string',
        ),
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.notice.channels'),
        ]),
      }),
      fieldName: 'channels',
      label: $t('page.system.notice.channels'),
    },
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.publisher'),
        ]),
      },
      fieldName: 'publisher',
      label: $t('page.system.common.publisher'),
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

export function useGridColumns(
  onStatusChange?: (
    newStatus: number,
    row: SystemNoticeApi.NoticeRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemNoticeApi.NoticeRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.system.notice.id'),
    },
    {
      field: 'title',
      minWidth: 220,
      showOverflow: 'tooltip',
      title: $t('page.system.notice.name'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.COMMON_BUILTIN_TYPE },
      },
      field: 'builtin',
      minWidth: 100,
      title: $t('page.system.common.builtin'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.SYSTEM_NOTICE_TYPE },
      },
      field: 'type',
      minWidth: 100,
      title: $t('page.system.notice.type'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.USER_TYPE },
      },
      field: 'userType',
      minWidth: 100,
      title: $t('page.system.common.userType'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: {
          multiple: true,
          noWrap: true,
          type: DICT_TYPE.SYSTEM_NOTIFICATION_CHANNEL,
        },
      },
      field: 'channels',
      minWidth: 180,
      title: $t('page.system.notice.channels'),
    },
    {
      field: 'publisher',
      minWidth: 120,
      title: $t('page.system.common.publisher'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['system:notification:update'], change: onStatusChange },
      },
      field: 'status',
      title: $t('page.member.user.status'),
      width: 90,
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.system.common.createTime'),
    },
    {
      align: 'center',
      fixed: 'right',
      minWidth: 250,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
