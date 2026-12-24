import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { SystemMenuApi } from '#/api/system/menu';
import type { SwitchStatusValue } from '#/constants/status';

import { $t } from '@vben/locales';

import { z } from '#/adapter/form';
import { getMenuList } from '#/api/system/menu';
import { DICT_TYPE } from '#/constants/dict-types';
import { SwitchStatus } from '#/constants/status';
import { useDictionary } from '#/services/dictionary/context';

interface MenuTreeNode extends SystemMenuApi.MenuRespVO {
  children?: MenuTreeNode[];
  disabled?: boolean;
}

const menuKindLabels: Record<SystemMenuApi.MenuKind, string> = {
  action: 'page.system.menu.action',
  group: 'page.system.menu.group',
  iframe: 'page.system.menu.iframe',
  link: 'ui.tiptap.toolbar.link',
  page: 'page.system.menu.entity',
};

export function menuKindLabel(kind: SystemMenuApi.MenuKind) {
  if (!Object.prototype.hasOwnProperty.call(menuKindLabels, kind)) {
    throw new Error($t('page.system.menu.unknownKind', [String(kind)]));
  }
  return $t(menuKindLabels[kind]);
}

const viewModules = import.meta.glob([
  '../../**/*.vue',
  '!../../**/modules/**/*.vue',
]);
const routeComponentOptions = Object.keys(viewModules)
  .map((path) => {
    const value = path.replace(/^..\/..\//, '').replace(/\.vue$/, '');
    return { label: value, value };
  })
  .toSorted((a, b) => a.value.localeCompare(b.value));

export function buildMenuTree(
  list: SystemMenuApi.MenuRespVO[],
  excludeId?: string,
): MenuTreeNode[] {
  const nodeMap = new Map<string, MenuTreeNode>();
  const roots: MenuTreeNode[] = [];

  // 保留被排除节点的挂载点，子节点随整棵子树一起隐藏。
  for (const item of list) {
    if (nodeMap.has(item.id)) {
      throw new Error($t('page.system.menu.duplicateId', [item.id]));
    }
    nodeMap.set(item.id, {
      ...item,
      // 按钮/链接/内嵌不能作为父级
      disabled: item.kind !== 'group' && item.kind !== 'page',
    });
  }

  for (const item of list) {
    const visited = new Set<string>();
    let currentId: string = item.id;
    while (currentId !== '0') {
      if (visited.has(currentId)) {
        throw new Error($t('page.system.menu.cycle', [currentId]));
      }
      visited.add(currentId);
      const currentNode = nodeMap.get(currentId);
      if (currentNode === undefined) {
        break;
      }
      if (
        typeof currentNode.parentId !== 'string' ||
        currentNode.parentId.length === 0
      ) {
        throw new TypeError(
          $t('page.system.menu.missingParentId', [currentNode.id]),
        );
      }
      currentId = currentNode.parentId;
    }
  }

  for (const item of list) {
    if (item.id === excludeId) continue;

    const node = nodeMap.get(item.id);
    if (!node) continue;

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

function isDirOrMenu(kind?: string) {
  return kind === 'group' || kind === 'page';
}

function isMenu(kind?: string) {
  return kind === 'page';
}

function isButton(kind?: string) {
  return kind === 'action';
}

function isExternal(kind?: string) {
  return kind === 'link' || kind === 'iframe';
}

function hasRoute(kind?: string) {
  return isDirOrMenu(kind) || isExternal(kind);
}

function isValidMenuPath(value: string) {
  return (
    value.trim().length > 0 &&
    !value.includes('?') &&
    !value.includes('#') &&
    !value.includes('\\') &&
    !value.startsWith('//')
  );
}

function isValidMenuUrl(value: string) {
  try {
    const parsed = new URL(value);
    return (
      (parsed.protocol === 'http:' || parsed.protocol === 'https:') &&
      !parsed.username &&
      !parsed.password
    );
  } catch {
    return false;
  }
}

function requiredString(message: string) {
  return z.string().min(1, message);
}

export function useFormSchema(): VbenFormSchema[] {
  const dictionary = useDictionary();
  const booleanOptions = [
    { label: $t('common.yes'), value: true },
    { label: $t('common.no'), value: false },
  ];

  const visibleOptions = [
    { label: $t('page.system.menu.show'), value: true },
    { label: $t('page.system.menu.hide'), value: false },
  ];

  /** 菜单类型选项：与后端 MenuVO.kind 一致（非 system_menu_type 字典）。 */
  const menuKindOptions = [
    { label: menuKindLabel('group'), value: 'group' },
    { label: menuKindLabel('page'), value: 'page' },
    { label: menuKindLabel('action'), value: 'action' },
    { label: menuKindLabel('link'), value: 'link' },
    { label: menuKindLabel('iframe'), value: 'iframe' },
  ] as const;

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
      component: 'ApiTreeSelect',
      dependencies: {
        triggerFields: ['id'],
        resolve: ({ values }) => ({
          componentProps: {
            api: async () => {
              const data = await getMenuList();
              return [
                {
                  children: buildMenuTree(data, values.id),
                  id: '0',
                  kind: 'group',
                  name: $t('page.system.menu.root'),
                  parentId: '-1',
                },
              ];
            },
            checkStrictly: true,
            childrenField: 'children',
            clearable: true,
            labelField: 'name',
            placeholder: $t('ui.formRules.selectRequired', [
              $t('page.system.menu.parent'),
            ]),
            defaultExpandAll: true,
            valueField: 'id',
          },
        }),
      },
      fieldName: 'parentId',
      label: $t('page.system.menu.parent'),
      rules: 'selectRequired',
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 50,
        placeholder: $t('ui.formRules.required', [$t('page.system.menu.name')]),
        showWordLimit: true,
      },
      fieldName: 'name',
      label: $t('page.system.menu.name'),
      rules: 'required',
    },
    {
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: menuKindOptions,
      },
      fieldName: 'kind',
      label: $t('page.system.menu.kind'),
      rules: z.string().default('group'),
    },
    {
      component: 'IconPicker',
      componentProps: {
        clearable: true,
        placeholder: $t('ui.formRules.selectRequired', [
          $t('page.system.menu.icon'),
        ]),
      },
      dependencies: {
        rules: (values) =>
          isDirOrMenu(values.kind)
            ? requiredString(
                $t('ui.formRules.selectRequired', [
                  $t('page.system.menu.icon'),
                ]),
              )
            : z.string().nullable().optional(),
        show: (values) => hasRoute(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'icon',
      label: $t('page.system.menu.icon'),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 200,
        placeholder: $t('ui.formRules.required', [$t('page.system.menu.path')]),
        showWordLimit: true,
      },
      dependencies: {
        rules: (values) => {
          if (!hasRoute(values.kind)) return z.string().nullable().optional();

          return requiredString(
            $t('ui.formRules.required', [$t('page.system.menu.path')]),
          )
            .refine(isValidMenuPath, $t('page.system.menu.invalidPath'))
            .refine(
              (value) =>
                values.parentId === '0'
                  ? value.startsWith('/')
                  : !value.startsWith('/'),
              $t('page.system.menu.pathPrefix'),
            );
        },
        show: (values) => hasRoute(values.kind),
        triggerFields: ['kind', 'parentId'],
      },
      fieldName: 'path',
      label: $t('page.system.menu.path'),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 200,
        placeholder: $t('page.system.menu.urlPlaceholder'),
        showWordLimit: true,
      },
      dependencies: {
        rules: (values) =>
          isExternal(values.kind)
            ? requiredString(
                $t('ui.formRules.required', [$t('page.system.menu.url')]),
              ).refine(isValidMenuUrl, $t('page.system.menu.invalidUrl'))
            : z.string().nullable().optional(),
        show: (values) => isExternal(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'url',
      label: $t('page.system.menu.url'),
    },
    {
      component: 'Select',
      componentProps: {
        allowCreate: true,
        clearable: true,
        filterable: true,
        options: routeComponentOptions,
        placeholder: $t('page.system.menu.componentPlaceholder'),
      },
      dependencies: {
        rules: (values) =>
          isMenu(values.kind)
            ? requiredString($t('page.system.menu.componentPlaceholder'))
            : z.string().nullable().optional(),
        show: (values) => isMenu(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'component',
      label: $t('page.system.menu.component'),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 100,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.menu.componentName'),
        ]),
        showWordLimit: true,
      },
      dependencies: {
        rules: (values) =>
          isMenu(values.kind) && values.keepAlive
            ? requiredString(
                $t('ui.formRules.required', [
                  $t('page.system.menu.componentName'),
                ]),
              )
            : z.string().nullable().optional(),
        show: (values) => isMenu(values.kind),
        triggerFields: ['kind', 'keepAlive'],
      },
      fieldName: 'componentName',
      label: $t('page.system.menu.componentName'),
    },
    {
      component: 'Input',
      componentProps: {
        maxlength: 100,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.permissionCode'),
        ]),
        showWordLimit: true,
      },
      dependencies: {
        rules: (values) =>
          isButton(values.kind)
            ? requiredString(
                $t('ui.formRules.required', [
                  $t('page.system.common.permissionCode'),
                ]),
              )
            : z.string().nullable().optional(),
        show: (values) => isMenu(values.kind) || isButton(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'permission',
      label: $t('page.system.common.permissionCode'),
    },
    {
      component: 'InputNumber',
      componentProps: {
        min: 0,
        placeholder: $t('ui.formRules.required', [
          $t('page.system.common.displayOrder'),
        ]),
      },
      fieldName: 'sort',
      label: $t('page.system.common.displayOrder'),
      rules: 'required',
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
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: visibleOptions,
      },
      dependencies: {
        show: (values) => hasRoute(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'visible',
      label: $t('page.system.menu.visibility'),
      rules: z.boolean().default(true),
    },
    {
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: booleanOptions,
      },
      dependencies: {
        show: (values) => isMenu(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'alwaysShow',
      label: $t('page.system.menu.alwaysShow'),
      rules: z.boolean().default(true),
    },
    {
      component: 'RadioGroup',
      componentProps: {
        isButton: true,
        options: [
          { label: $t('page.system.menu.cache'), value: true },
          { label: $t('page.system.menu.noCache'), value: false },
        ],
      },
      dependencies: {
        show: (values) => isMenu(values.kind),
        triggerFields: ['kind'],
      },
      fieldName: 'keepAlive',
      label: $t('page.system.menu.cacheStatus'),
      rules: z.boolean().default(true),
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
        placeholder: $t('ui.formRules.required', [$t('page.system.menu.name')]),
      },
      fieldName: 'name',
      label: $t('page.system.menu.name'),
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
  ];
}

export function useGridColumns(
  onStatusChange?: (
    newStatus: SwitchStatusValue,
    row: SystemMenuApi.MenuRespVO,
  ) => Promise<boolean | undefined>,
): VxeTableGridOptions<SystemMenuApi.MenuRespVO>['columns'] {
  return [
    { fixed: 'left', type: 'checkbox', width: 40 },
    {
      align: 'left',
      field: 'name',
      fixed: 'left',
      minWidth: 240,
      slots: { default: 'name' },
      title: $t('page.system.menu.name'),
      treeNode: true,
    },
    {
      field: 'kind',
      formatter: ({ cellValue }) => menuKindLabel(cellValue),
      minWidth: 100,
      title: $t('page.system.menu.kind'),
    },
    {
      field: 'sort',
      minWidth: 100,
      title: $t('page.system.common.displayOrder'),
    },
    {
      field: 'permission',
      minWidth: 180,
      title: $t('page.system.common.permissionCode'),
    },
    {
      field: 'path',
      minWidth: 180,
      title: $t('page.system.menu.path'),
    },
    {
      field: 'component',
      minWidth: 220,
      title: $t('page.system.menu.component'),
    },
    {
      field: 'componentName',
      minWidth: 160,
      title: $t('page.system.menu.componentName'),
    },
    {
      align: 'center',
      cellRender: {
        name: 'CellSwitch',
        props: {
          auth: ['system:permission:menu:update'],
          change: onStatusChange,
        },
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
      minWidth: 220,
      slots: { default: 'actions' },
      title: $t('page.member.user.operation'),
    },
  ];
}
