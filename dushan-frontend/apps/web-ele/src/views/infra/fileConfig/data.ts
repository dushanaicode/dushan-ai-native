import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { InfraFileConfigApi } from '#/api/infra/file-config';

import { z } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';
import { getRangePickerDefaultProps } from '#/utils/range-picker';

interface EditTargetSnapshot {
  bucket: string;
  enablePathStyleAccess: boolean;
  endpoint: string;
  host: string;
  id: string;
  knownHosts: string;
  port: null | number;
  region: string;
  storage: number;
  username: string;
}

function isStorage(values: Record<string, unknown>, storages: number[]) {
  return storages.includes(Number(values.storage));
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readConfig(values: Record<string, unknown>): Record<string, unknown> {
  return isRecord(values.config) ? values.config : {};
}

function normalizeTrimmed(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

function normalizeRecordId(value: unknown): string {
  if (typeof value === 'string') {
    return value.trim();
  }
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return String(value);
  }
  return '';
}

function normalizeS3Endpoint(value: unknown): string {
  const stripped = normalizeTrimmed(value);
  if (!stripped) {
    return '';
  }
  const schemeSeparator = stripped.indexOf('://');
  let withScheme: string;
  if (schemeSeparator === -1) {
    withScheme = `https://${stripped}`;
  } else {
    const lowerScheme = stripped.slice(0, schemeSeparator).toLowerCase();
    if (lowerScheme !== 'http' && lowerScheme !== 'https') {
      return stripped;
    }
    withScheme = `${lowerScheme}://${stripped.slice(schemeSeparator + 3)}`;
  }
  try {
    const parsed = new URL(withScheme);
    const scheme = parsed.protocol.toLowerCase();
    const hostname = parsed.hostname.toLowerCase();
    const isDefaultPort =
      (scheme === 'http:' && parsed.port === '80') ||
      (scheme === 'https:' && parsed.port === '443');
    const portSuffix = parsed.port && !isDefaultPort ? `:${parsed.port}` : '';
    const userinfo =
      parsed.username || parsed.password
        ? `${parsed.username}${parsed.password ? `:${parsed.password}` : ''}@`
        : '';
    const path = parsed.pathname.replace(/\/+$/, '');
    return `${scheme}//${userinfo}${hostname}${portSuffix}${path}${parsed.search}${parsed.hash}`;
  } catch {
    return stripped;
  }
}

function snapshotTarget(
  values: Record<string, unknown>,
): EditTargetSnapshot | null {
  const id = normalizeRecordId(values.id);
  const storage = Number(values.storage);
  if (!id || !Number.isFinite(storage) || storage <= 0) {
    return null;
  }
  const config = readConfig(values);
  return {
    bucket: normalizeTrimmed(config.bucket),
    enablePathStyleAccess:
      typeof config.enablePathStyleAccess === 'boolean'
        ? config.enablePathStyleAccess
        : false,
    endpoint: normalizeS3Endpoint(config.endpoint),
    host: normalizeTrimmed(config.host).toLowerCase(),
    id,
    knownHosts: normalizeTrimmed(config.knownHosts),
    port: typeof config.port === 'number' ? config.port : null,
    region: normalizeTrimmed(config.region),
    storage,
    username: normalizeTrimmed(config.username),
  };
}

/** 新增/编辑表单 */
export function useFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  let editBaseline: EditTargetSnapshot | null = null;

  function syncEditTarget(values: Record<string, unknown>) {
    const current = snapshotTarget(values);
    if (!current) {
      editBaseline = null;
      return { baseline: null, current: null };
    }
    if (
      !editBaseline ||
      editBaseline.id !== current.id ||
      editBaseline.storage !== current.storage
    ) {
      editBaseline = current;
    }
    return { baseline: editBaseline, current };
  }

  function isFtpOrSftpTargetChanged(values: Record<string, unknown>): boolean {
    const { baseline, current } = syncEditTarget(values);
    if (!baseline || !current) {
      return true;
    }
    if (
      baseline.host !== current.host ||
      baseline.port !== current.port ||
      baseline.username !== current.username
    ) {
      return true;
    }
    return current.storage === 12 && baseline.knownHosts !== current.knownHosts;
  }

  function isS3ReceiverChanged(values: Record<string, unknown>): boolean {
    const { baseline, current } = syncEditTarget(values);
    if (!baseline || !current) {
      return true;
    }
    return (
      baseline.endpoint !== current.endpoint ||
      baseline.bucket !== current.bucket ||
      baseline.region !== current.region ||
      baseline.enablePathStyleAccess !== current.enablePathStyleAccess
    );
  }

  function hasNewS3AccessKey(values: Record<string, unknown>): boolean {
    const accessKey = readConfig(values).accessKey;
    return typeof accessKey === 'string' && accessKey.length > 0;
  }

  const requiredRegionRule = z
    .string({ message: $t('page.infra.fileConfig.enterRegion') })
    .trim()
    .min(1, $t('page.infra.fileConfig.enterRegion'));
  const requiredAccessKeyRule = z
    .string({ message: $t('page.infra.fileConfig.enterAccessKey') })
    .trim()
    .min(1, $t('page.infra.fileConfig.enterAccessKey'));
  const optionalAccessKeyRule = z
    .string()
    .refine(
      (value) => value === '' || value.trim().length > 0,
      $t('page.infra.fileConfig.enterAccessKey'),
    )
    .optional();
  const requiredAccessSecretRule = z
    .string({ message: $t('page.infra.fileConfig.enterAccessSecret') })
    .trim()
    .min(1, $t('page.infra.fileConfig.enterAccessSecret'));
  const optionalAccessSecretRule = z
    .string()
    .refine(
      (value) => value === '' || value.trim().length > 0,
      $t('page.infra.fileConfig.enterAccessSecret'),
    )
    .optional();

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
        placeholder: $t('page.infra.fileConfig.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.fileConfig.name'),
      rules: 'required',
    },
    {
      component: 'Select',
      componentProps: () => ({
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_FILE_STORAGE,
          'number',
        ),
        placeholder: $t('page.infra.fileConfig.selectStorage'),
      }),
      dependencies: {
        show: (values) => !values.id,
        triggerFields: ['id'],
      },
      fieldName: 'storage',
      label: $t('page.infra.fileConfig.storage'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.enterBasePath'),
      },
      dependencies: {
        show: (values) => isStorage(values, [10, 11, 12]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.basePath',
      label: $t('page.infra.fileConfig.basePath'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.enterHost'),
      },
      dependencies: {
        show: (values) => isStorage(values, [11, 12]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.host',
      label: $t('page.infra.fileConfig.host'),
      rules: 'required',
    },
    {
      component: 'InputNumber',
      componentProps: {
        controls: false,
        max: 65_535,
        min: 1,
        placeholder: $t('page.infra.fileConfig.enterPort'),
      },
      dependencies: {
        show: (values) => isStorage(values, [11, 12]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.port',
      label: $t('page.infra.fileConfig.port'),
      rules: z
        .number({ message: $t('page.infra.fileConfig.enterPort') })
        .int($t('page.infra.fileConfig.portInteger'))
        .min(1, $t('page.infra.fileConfig.minPort'))
        .max(65_535, $t('page.infra.fileConfig.maxPort')),
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.common.enterUsername'),
      },
      dependencies: {
        show: (values) => isStorage(values, [11, 12]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.username',
      label: $t('page.infra.common.username'),
      rules: 'required',
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.passwordHint'),
      },
      dependencies: {
        resolve: ({ values }) => ({
          show: isStorage(values, [11, 12]),
          rules: isFtpOrSftpTargetChanged(values)
            ? 'required'
            : z.string().optional(),
        }),
        triggerFields: [
          'storage',
          'id',
          'config.host',
          'config.port',
          'config.username',
          'config.knownHosts',
        ],
      },
      fieldName: 'config.password',
      label: $t('page.infra.fileConfig.password'),
    },
    {
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: [
          { label: $t('page.infra.fileConfig.passiveMode'), value: 'PASV' },
        ],
      },
      defaultValue: 'PASV',
      dependencies: {
        show: (values) => isStorage(values, [11]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.mode',
      label: $t('page.infra.fileConfig.connectionMode'),
      rules: 'required',
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.knownHosts'),
        rows: 3,
      },
      dependencies: {
        show: (values) => isStorage(values, [12]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.knownHosts',
      label: 'known_hosts',
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.enterEndpoint'),
      },
      dependencies: {
        show: (values) => isStorage(values, [20]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.endpoint',
      label: $t('page.infra.fileConfig.endpoint'),
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.enterBucket'),
      },
      dependencies: {
        show: (values) => isStorage(values, [20]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.bucket',
      label: 'Bucket',
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.keyHint'),
      },
      dependencies: {
        resolve: ({ values }) => ({
          show: isStorage(values, [20]),
          rules: isS3ReceiverChanged(values)
            ? requiredAccessKeyRule
            : optionalAccessKeyRule,
        }),
        triggerFields: [
          'storage',
          'id',
          'config.endpoint',
          'config.bucket',
          'config.region',
          'config.enablePathStyleAccess',
        ],
      },
      fieldName: 'config.accessKey',
      label: 'Access Key',
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.secretHint'),
      },
      dependencies: {
        resolve: ({ values }) => ({
          show: isStorage(values, [20]),
          rules:
            isS3ReceiverChanged(values) || hasNewS3AccessKey(values)
              ? requiredAccessSecretRule
              : optionalAccessSecretRule,
        }),
        triggerFields: [
          'storage',
          'id',
          'config.endpoint',
          'config.bucket',
          'config.region',
          'config.enablePathStyleAccess',
          'config.accessKey',
        ],
      },
      fieldName: 'config.accessSecret',
      label: 'Access Secret',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.enterRegion'),
      },
      dependencies: {
        show: (values) => isStorage(values, [20]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.region',
      label: 'Region',
      rules: requiredRegionRule,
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
      dependencies: {
        show: (values) => isStorage(values, [20]),
        triggerFields: ['storage'],
      },
      fieldName: 'config.enablePathStyleAccess',
      label: 'Path Style',
      rules: 'required',
    },
    {
      component: 'Input',
      componentProps: {
        placeholder: $t('page.infra.fileConfig.enterDomain'),
      },
      dependencies: {
        resolve: ({ values }) => ({
          show: Boolean(values.storage),
          rules: isStorage(values, [20])
            ? z.string().nullable().optional()
            : 'required',
        }),
        triggerFields: ['storage'],
      },
      fieldName: 'config.domain',
      label: $t('page.infra.fileConfig.domain'),
    },
    {
      component: 'Textarea',
      componentProps: {
        placeholder: $t('page.infra.common.enterRemark'),
        rows: 3,
      },
      fieldName: 'remark',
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
        placeholder: $t('page.infra.fileConfig.enterName'),
      },
      fieldName: 'name',
      label: $t('page.infra.fileConfig.name'),
    },
    {
      component: 'Select',
      componentProps: () => ({
        clearable: true,
        options: dictionary.getDictOptions(
          DICT_TYPE.INFRA_FILE_STORAGE,
          'number',
        ),
        placeholder: $t('page.infra.fileConfig.selectStorage'),
      }),
      fieldName: 'storage',
      label: $t('page.infra.fileConfig.storage'),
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
export function useGridColumns(): VxeTableGridOptions<InfraFileConfigApi.FileConfigRespVO>['columns'] {
  return [
    { type: 'checkbox', width: 40 },
    {
      field: 'id',
      minWidth: 100,
      title: $t('page.infra.common.id'),
    },
    {
      field: 'name',
      minWidth: 160,
      title: $t('page.infra.fileConfig.name'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_FILE_STORAGE },
      },
      field: 'storage',
      minWidth: 140,
      title: $t('page.infra.fileConfig.storage'),
    },
    {
      cellRender: {
        name: 'CellDict',
        props: { type: DICT_TYPE.INFRA_BOOLEAN_STRING },
      },
      field: 'master',
      minWidth: 100,
      title: $t('page.infra.fileConfig.primary'),
    },
    {
      field: 'remark',
      minWidth: 180,
      showOverflow: 'tooltip',
      title: $t('page.infra.common.remark'),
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
      width: 180,
    },
  ];
}

const FILE_CONFIG_KEYS_BY_STORAGE: Record<number, string[]> = {
  1: ['domain'],
  10: ['basePath', 'domain'],
  11: ['basePath', 'domain', 'host', 'port', 'username', 'password', 'mode'],
  12: [
    'basePath',
    'domain',
    'host',
    'port',
    'username',
    'password',
    'knownHosts',
  ],
  20: [
    'endpoint',
    'bucket',
    'accessKey',
    'accessSecret',
    'region',
    'domain',
    'enablePathStyleAccess',
  ],
};

function pickConfig(config: Record<string, unknown>, keys: string[]) {
  const result: Record<string, unknown> = {};
  for (const key of keys) {
    const value = config[key];
    if (value !== undefined && value !== null && value !== '') {
      result[key] = value;
    }
  }
  return result;
}

function isPlainRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function toOptionalTrimmedString(value: unknown) {
  if (typeof value !== 'string') {
    return undefined;
  }
  const trimmedValue = value.trim();
  return trimmedValue.length > 0 ? trimmedValue : undefined;
}

/** 规范化并强校验文件配置保存参数，拒绝未知存储类型、无效配置对象或空配置名。 */
export function normalizeFileConfigValues(
  values: Record<string, unknown>,
): InfraFileConfigApi.FileConfigSaveReqVO {
  const storage = values.storage;
  if (
    typeof storage !== 'number' ||
    !Number.isInteger(storage) ||
    !Object.prototype.hasOwnProperty.call(FILE_CONFIG_KEYS_BY_STORAGE, storage)
  ) {
    throw new Error($t('page.infra.fileConfig.unsupportedStorage'));
  }
  if (!isPlainRecord(values.config)) {
    throw new Error($t('page.infra.fileConfig.invalidSettings'));
  }
  if (typeof values.name !== 'string' || values.name.trim().length === 0) {
    throw new Error($t('page.infra.fileConfig.nameRequired'));
  }

  return {
    config: pickConfig(
      values.config,
      FILE_CONFIG_KEYS_BY_STORAGE[storage] as string[],
    ),
    id: toOptionalTrimmedString(values.id),
    name: values.name.trim(),
    remark: toOptionalTrimmedString(values.remark),
    storage,
  };
}
