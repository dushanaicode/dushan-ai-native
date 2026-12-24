import type { MemberUserApi } from '#/api/member/user';
import type { SystemUserApi } from '#/api/system/user';
import type {
  DeptNode,
  UserSelectPorts,
} from '#/components/user-select/selection';

import {
  getSimpleMemberUserListByIds,
  getSimpleMemberUserPage,
} from '#/api/member/user';
import { requestClient } from '#/api/request';
import {
  parseListResult,
  parsePageResult,
  parseSimpleDeptList,
} from '#/api/response';
import { getSimpleDeptList } from '#/api/system/dept';
import { SwitchStatus } from '#/constants/status';

const USER_SELECTED_BATCH_SIZE = 100;

function parseSimpleUserRecord(value: unknown): SystemUserApi.UserSimpleRespVO {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) {
    throw new TypeError('用户精简列表响应格式无效');
  }
  const item = value as Record<string, unknown>;
  if (
    typeof item.id !== 'string' ||
    item.id.trim().length === 0 ||
    typeof item.nickname !== 'string'
  ) {
    throw new TypeError('用户精简列表响应格式无效');
  }
  if (
    item.deptId !== undefined &&
    item.deptId !== null &&
    typeof item.deptId !== 'string'
  ) {
    throw new TypeError('用户精简列表响应格式无效');
  }
  if (
    item.deptName !== undefined &&
    item.deptName !== null &&
    typeof item.deptName !== 'string'
  ) {
    throw new TypeError('用户精简列表响应格式无效');
  }
  return {
    deptId: typeof item.deptId === 'string' ? item.deptId : undefined,
    deptName: typeof item.deptName === 'string' ? item.deptName : undefined,
    id: item.id,
    nickname: item.nickname,
  };
}

function toUserSelectRecord(user: SystemUserApi.UserSimpleRespVO) {
  return {
    description: typeof user.deptName === 'string' ? user.deptName : '',
    id: user.id,
    label: user.nickname,
  };
}

function buildDeptTree(
  list: { id: string; name: string; parentId: string }[],
): DeptNode[] {
  const parentById = new Map<string, string>();
  const nodes = new Map<string, DeptNode>();
  for (const item of list) {
    if (item.parentId === item.id) {
      throw new Error(`组织树结构错误：部门 ${item.id} 不能以自身作为上级`);
    }
    parentById.set(item.id, item.parentId);
    nodes.set(item.id, { children: [], label: item.name, value: item.id });
  }

  const visitState = new Map<string, number>();
  const checkCycle = (id: string) => {
    const state = visitState.get(id);
    if (state === 1) {
      throw new Error(`组织树结构错误：部门 ${id} 存在循环上级引用`);
    }
    if (state === 2) {
      return;
    }
    visitState.set(id, 1);
    const parentId = parentById.get(id);
    if (parentId !== undefined && parentId !== '0' && nodes.has(parentId)) {
      checkCycle(parentId);
    }
    visitState.set(id, 2);
  };
  for (const item of list) {
    checkCycle(item.id);
  }

  const roots: DeptNode[] = [];
  for (const item of list) {
    const node = nodes.get(item.id);
    if (!node) continue;
    const parent = nodes.get(item.parentId);
    if (item.parentId !== '0' && parent) {
      parent.children.push(node);
    } else {
      roots.push(node);
    }
  }
  return roots;
}

/** UserSelect 组件的后端端口：部门树、精简分页员工、按批回显已选员工。 */
export function createUserSelectPorts(): UserSelectPorts {
  return {
    departments: async (signal) => {
      const list = await getSimpleDeptList();
      if (signal.aborted) throw new DOMException('已取消', 'AbortError');
      return buildDeptTree(parseSimpleDeptList(list));
    },
    users: async (query, signal) => {
      const keyword = query.keyword.trim();
      const page = parsePageResult<unknown>(
        await requestClient.get('/system/user/simple-page', {
          params: {
            deptId: query.deptId,
            keyword: keyword.length > 0 ? keyword : undefined,
            page: query.page,
            pageSize: query.pageSize,
          },
          signal,
        }),
      );
      if (signal.aborted) throw new DOMException('已取消', 'AbortError');
      return {
        items: page.items.map((entry) =>
          toUserSelectRecord(parseSimpleUserRecord(entry)),
        ),
        total: page.total,
      };
    },
    selected: async (ids, signal) => {
      if (signal.aborted) throw new DOMException('已取消', 'AbortError');
      if (ids.length === 0) return [];
      const resolvedById = new Map<string, SystemUserApi.UserSimpleRespVO>();
      for (
        let offset = 0;
        offset < ids.length;
        offset += USER_SELECTED_BATCH_SIZE
      ) {
        if (signal.aborted) throw new DOMException('已取消', 'AbortError');
        const batchIds = ids.slice(offset, offset + USER_SELECTED_BATCH_SIZE);
        const list = parseListResult<unknown>(
          await requestClient.get('/system/user/simple-list-by-ids', {
            params: { ids: batchIds },
            paramsSerializer: 'repeat',
            signal,
          }),
        );
        if (signal.aborted) throw new DOMException('已取消', 'AbortError');
        for (const entry of list) {
          const user = parseSimpleUserRecord(entry);
          resolvedById.set(user.id, user);
        }
      }
      return ids.map((id) => {
        const matched = resolvedById.get(id);
        if (matched !== undefined) {
          return toUserSelectRecord(matched);
        }
        return {
          description: '已删除或无权查看',
          id,
          label: `${id}（已删除或无权查看）`,
        };
      });
    },
  };
}

const MEMBER_SELECTED_BATCH_SIZE = 100;

function toMemberRecord(user: MemberUserApi.UserSimpleRespVO) {
  const baseLabel = user.nickname || user.mobile || user.id;
  return {
    description: user.mobile ?? '',
    id: user.id,
    label:
      user.status === SwitchStatus.DISABLED
        ? `${baseLabel}（已禁用）`
        : baseLabel,
  };
}

/** UserSelect 组件的会员端口：无部门筛选、分页查会员、按编号批量回显。 */
export function createMemberSelectPorts(): UserSelectPorts {
  return {
    departments: async (signal) => {
      if (signal.aborted) throw new DOMException('已取消', 'AbortError');
      return [];
    },
    users: async (query, signal) => {
      const keyword = query.keyword.trim();
      const page = parsePageResult<MemberUserApi.UserSimpleRespVO>(
        await getSimpleMemberUserPage(
          {
            keyword: keyword || undefined,
            page: query.page,
            pageSize: query.pageSize,
          },
          { signal },
        ),
      );
      if (signal.aborted) throw new DOMException('已取消', 'AbortError');
      return {
        items: page.items.map((user) => toMemberRecord(user)),
        total: page.total,
      };
    },
    selected: async (ids, signal) => {
      if (signal.aborted) throw new DOMException('已取消', 'AbortError');
      if (ids.length === 0) return [];
      const records: ReturnType<typeof toMemberRecord>[] = [];
      for (
        let offset = 0;
        offset < ids.length;
        offset += MEMBER_SELECTED_BATCH_SIZE
      ) {
        if (signal.aborted) throw new DOMException('已取消', 'AbortError');
        const batchIds = ids.slice(offset, offset + MEMBER_SELECTED_BATCH_SIZE);
        const users = await getSimpleMemberUserListByIds(batchIds, { signal });
        if (signal.aborted) throw new DOMException('已取消', 'AbortError');
        records.push(...users.map((user) => toMemberRecord(user)));
      }
      return records;
    },
  };
}
