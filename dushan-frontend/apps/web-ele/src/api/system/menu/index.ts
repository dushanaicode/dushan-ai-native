import type { NativeRequestConfig } from '#/api/response';

import { requestClient } from '#/api/request';
import { parseListResult } from '#/api/response';

/** 菜单端点（`/system/permission/menu`）。ID 均为雪花字符串，`parentId` 允许 '0'。 */
export namespace SystemMenuApi {
  /** 菜单类型（后端 kind 字符串枚举，非数字） */
  export type MenuKind = 'action' | 'group' | 'iframe' | 'link' | 'page';

  /** 菜单信息 RespVO */
  export interface MenuRespVO {
    alwaysShow?: boolean;
    component?: string;
    componentName?: string;
    createTime: string;
    dataPermission?: boolean;
    icon?: string;
    id: string;
    keepAlive?: boolean;
    kind: MenuKind;
    name: string;
    parentId: string;
    path?: string;
    permission?: string;
    sort: number;
    status: number;
    url?: string;
    visible?: boolean;
  }

  /** 菜单创建/修改 ReqVO */
  export interface MenuSaveReqVO {
    alwaysShow?: boolean;
    component?: null | string;
    componentName?: null | string;
    dataPermission?: boolean;
    icon?: string;
    id?: string;
    keepAlive?: boolean;
    kind: MenuKind;
    name: string;
    parentId: string;
    path?: string;
    permission?: string;
    sort: number;
    status: number;
    url?: string;
    visible?: boolean;
  }

  /** 菜单列表查询 ReqVO（非分页，返回树所需全量列表） */
  export interface MenuListReqVO {
    name?: string;
    paginate?: boolean;
    status?: number;
  }

  /** 菜单精简信息（分配菜单树用） */
  export interface MenuSimpleRespVO {
    delegatable: boolean;
    id: string;
    kind: MenuKind;
    name: string;
    parentId: string;
  }
}

const SNOWFLAKE_ID_PATTERN = /^[1-9][0-9]{0,18}$/;
const SNOWFLAKE_CURSOR_PATTERN = /^(0|[1-9][0-9]{0,18})$/;
const VALID_MENU_KINDS = new Set<SystemMenuApi.MenuKind>([
  'action',
  'group',
  'iframe',
  'link',
  'page',
]);

function decodeMenuSimpleItem(item: unknown): SystemMenuApi.MenuSimpleRespVO {
  if (typeof item !== 'object' || item === null || Array.isArray(item)) {
    throw new TypeError('菜单精简列表协议错误：菜单项必须是对象');
  }
  const record = item as Record<string, unknown>;
  if (typeof record.id !== 'string' || !SNOWFLAKE_ID_PATTERN.test(record.id)) {
    throw new TypeError('菜单精简列表协议错误：缺少合法菜单编号');
  }
  if (
    typeof record.parentId !== 'string' ||
    !SNOWFLAKE_CURSOR_PATTERN.test(record.parentId)
  ) {
    throw new TypeError('菜单精简列表协议错误：缺少合法父菜单编号');
  }
  if (typeof record.name !== 'string' || record.name.length === 0) {
    throw new TypeError('菜单精简列表协议错误：缺少合法菜单名称');
  }
  if (
    typeof record.kind !== 'string' ||
    !VALID_MENU_KINDS.has(record.kind as SystemMenuApi.MenuKind)
  ) {
    throw new TypeError('菜单精简列表协议错误：缺少合法菜单类型');
  }
  if (typeof record.delegatable !== 'boolean') {
    throw new TypeError('菜单精简列表协议错误：缺少布尔型可授标志');
  }
  return {
    delegatable: record.delegatable,
    id: record.id,
    kind: record.kind as SystemMenuApi.MenuKind,
    name: record.name,
    parentId: record.parentId,
  };
}

/** 获取菜单列表（树形由前端组装） */
export async function getMenuList(params?: SystemMenuApi.MenuListReqVO) {
  return parseListResult<SystemMenuApi.MenuRespVO>(
    await requestClient.get<SystemMenuApi.MenuRespVO[]>(
      '/system/permission/menu/list',
      { params },
    ),
  );
}

/** 获取菜单精简列表 */
export async function getMenuSimpleList(): Promise<
  SystemMenuApi.MenuSimpleRespVO[]
> {
  const raw = await requestClient.get<unknown>(
    '/system/permission/menu/simple-list',
  );
  if (!Array.isArray(raw)) {
    throw new TypeError('菜单精简列表协议错误：响应必须是数组');
  }
  return raw.map((item) => decodeMenuSimpleItem(item));
}

/** 获取菜单信息 */
export async function getMenu(id: string) {
  const raw = await requestClient.get<SystemMenuApi.MenuRespVO>(
    `/system/permission/menu/get?id=${encodeURIComponent(id)}`,
  );
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new TypeError('菜单详情协议错误：响应必须是对象');
  }
  return raw;
}

/** 创建菜单 */
export async function createMenu(
  data: SystemMenuApi.MenuSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.post('/system/permission/menu/create', data, config);
}

/** 修改菜单 */
export async function updateMenu(
  data: SystemMenuApi.MenuSaveReqVO,
  config?: NativeRequestConfig,
) {
  return requestClient.put('/system/permission/menu/update', data, config);
}

/** 修改菜单状态 */
export async function updateMenuStatus(
  id: string,
  status: number,
  config?: NativeRequestConfig,
) {
  return requestClient.put(
    '/system/permission/menu/update-status',
    {
      id,
      status,
    },
    config,
  );
}

/** 删除菜单 */
export async function deleteMenu(id: string, config?: NativeRequestConfig) {
  return requestClient.delete(
    `/system/permission/menu/delete?id=${encodeURIComponent(id)}`,
    config,
  );
}

/** 批量删除菜单 */
export async function deleteMenuList(
  ids: string[],
  config?: NativeRequestConfig,
) {
  return requestClient.delete('/system/permission/menu/delete-list', {
    ...config,
    params: { ids },
    paramsSerializer: 'repeat',
  });
}
