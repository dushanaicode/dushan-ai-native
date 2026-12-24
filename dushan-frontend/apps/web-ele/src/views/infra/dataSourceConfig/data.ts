import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraDataSourceConfigApi } from '#/api/infra/data-source-config';

import { markRaw } from 'vue';

import { z } from '#/adapter/form';
import { DataSourceUrl } from '#/components/data-source-url';
import { isDatabaseUrlForType } from '#/components/data-source-url/url';
import { DICT_TYPE } from '#/constants/dict-types';
import { InfraDbTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

const dbTypeOptions = Object.values(InfraDbTypeEnum).map((item) => ({
  label: item.label,
  value: item.value,
}));

const dbTypeLabelMap = Object.fromEntries(
  dbTypeOptions.map((item) => [item.value, item.label]),
);

/** 新增/编辑表单 */
export function useFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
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
      defaultValue: InfraDbTypeEnum.MYSQL.value,
      dependencies: {
        triggerFields: ['dbType'],
        resolve: () => ({ show: false }),
      },
      fieldName: 'dbType',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.dataSourceConfig.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.dataSourceConfig.name'),
      rules: 'required',
    },
    {
      component: markRaw(DataSourceUrl),
      componentProps: {
        placeholder: $t('page.infra.dataSourceConfig.configureConnection'),
      },
      fieldName: 'url',
      formItemClass: 'col-span-2',
      label: $t('page.infra.dataSourceConfig.url'),
      help: $t('page.infra.dataSourceConfig.urlHelp'),
      dependencies: {
        triggerFields: ['id', 'dbType'],
        resolve: ({ values, actions }) => {
          const rule = z
            .string()
            .refine(
              (value) =>
                (!value && !!values.id) ||
                isDatabaseUrlForType(value, String(values.dbType)),
              $t('page.infra.dataSourceConfig.invalidUrl'),
            );
          return {
            componentProps: {
              dbType: values.dbType,
              'onUpdate:dbType': (type: string) =>
                actions.setFieldValue('dbType', type),
            },
            rules: values.id ? rule.optional() : rule,
          };
        },
      },
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_DATA_SOURCE_TYPE,
          'number',
        ),
      }),
      defaultValue: 1,
      fieldName: 'sourceType',
      label: $t('page.infra.dataSourceConfig.role'),
      rules: 'required',
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
      }),
      fieldName: 'status',
      label: $t('page.infra.common.status'),
      rules: z.number().default(SwitchStatus.ENABLED),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_BOOLEAN_STRING,
          'boolean',
        ),
      }),
      defaultValue: false,
      fieldName: 'isDefault',
      label: $t('page.infra.dataSourceConfig.defaultSource'),
    },
    {
      component: 'RadioGroup',
      componentProps: () => ({
        isButton: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_BOOLEAN_STRING,
          'boolean',
        ),
      }),
      defaultValue: false,
      fieldName: 'echo',
      label: $t('page.infra.dataSourceConfig.sqlLogging'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('page.infra.dataSourceConfig.enterPoolSize'),
      },
      defaultValue: 10,
      fieldName: 'poolSize',
      label: $t('page.infra.dataSourceConfig.poolSize'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('page.infra.dataSourceConfig.enterMaxOverflow'),
      },
      defaultValue: 20,
      fieldName: 'maxOverflow',
      label: $t('page.infra.dataSourceConfig.maxOverflow'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: -1,
        placeholder: $t('page.infra.dataSourceConfig.enterRecycleTime'),
      },
      defaultValue: 3600,
      fieldName: 'poolRecycle',
      label: $t('page.infra.dataSourceConfig.recycleTime'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 1,
        placeholder: $t('page.infra.dataSourceConfig.enterTimeout'),
      },
      defaultValue: 30,
      fieldName: 'poolTimeout',
      label: $t('page.infra.dataSourceConfig.timeout'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.common.enterRemark'),
        rows: 3,
      },
      fieldName: 'remark',
      formItemClass: 'col-span-2',
      label: $t('page.infra.common.remark'),
    },
  ];
}

/** 搜索表单 */
export function useGridFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  return [
    {
      component: 'Input',
      componentProps: {
        clearable: true,
        placeholder: $t('page.infra.dataSourceConfig.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.dataSourceConfig.name'),
    },
    {
      component: 'Select',
      componentProps: {
        clearable: true,
        options: dbTypeOptions,
        placeholder: $t('page.infra.dataSourceConfig.selectDatabase'),
      },
      fieldName: 'dbType',
      label: $t('page.infra.dataSourceConfig.databaseType'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_DATA_SOURCE_TYPE,
          'number',
        ),
        placeholder: $t('page.infra.dataSourceConfig.selectRole'),
      }),
      fieldName: 'sourceType',
      label: $t('page.infra.dataSourceConfig.role'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
        placeholder: $t('page.infra.common.selectStatus'),
      }),
      fieldName: 'status',
      label: $t('page.infra.common.status'),
    },
    {
      component: 'RangePicker',
      componentProps: {
        ...getRangePickerDefaultProps(),
        clearable: true,
      },
      fieldName: 'createTime',
      label: $t('page.infra.common.createdAt'),
    },
  ];
}

/** 列表字段 */
export function useGridColumns(
  onStatusChange?: (
    newStatus: number,
    row: InfraDataSourceConfigApi.DataSourceConfigRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<InfraDataSourceConfigApi.DataSourceConfigRespVO>['columns'] {
  return [
    {
      field: 'id',
      minWidth: 90,
      title: $t('page.infra.common.id'),
    },
    {
      field: 'name',
      minWidth: 150,
      showOverflow: 'tooltip',
      title: $t('page.infra.dataSourceConfig.name'),
    },
    {
      field: 'dbType',
      formatter: ({ cellValue }) => dbTypeLabelMap[cellValue] || cellValue,
      minWidth: 150,
      title: $t('page.infra.dataSourceConfig.databaseType'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_DATA_SOURCE_TYPE },
      },
      field: 'sourceType',
      minWidth: 100,
      title: $t('page.infra.dataSourceConfig.role'),
    },
    {
      cellRender: {
        name: 'CellSwitch',
        props: { auth: ['infra:data-source:update'], change: onStatusChange },
      },
      field: 'status',
      minWidth: 100,
      title: $t('page.infra.common.status'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'isDefault',
      minWidth: 100,
      title: $t('page.infra.dataSourceConfig.isDefault'),
    },
    {
      field: 'poolSize',
      minWidth: 110,
      title: $t('page.infra.dataSourceConfig.pool'),
    },
    {
      field: 'maxOverflow',
      minWidth: 110,
      title: $t('page.infra.dataSourceConfig.maxOverflow'),
    },
    {
      field: 'createTime',
      formatter: 'formatDateTime',
      minWidth: 180,
      title: $t('page.infra.common.createdAt'),
    },
    {
      align: 'center',
      field: 'operation',
      fixed: 'right',
      slots: { default: 'actions' },
      title: $t('page.infra.common.actions'),
      width: 200,
    },
  ];
}
