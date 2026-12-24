import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { createApp, h, nextTick } from 'vue';

import { useUserStore } from '@vben/stores';

import { createPinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getMemberAddressList } from '#/api/member/address';
import { getMemberConfig, saveMemberConfig } from '#/api/member/config';
import {
  getMemberExperienceRecord,
  getMemberExperienceRecordPage,
} from '#/api/member/experience-record';
import {
  createMemberGroup,
  deleteMemberGroup,
  getMemberGroup,
  getMemberGroupPage,
  getSimpleMemberGroupList,
  updateMemberGroup,
  updateMemberGroupStatus,
} from '#/api/member/group';
import {
  createMemberLevel,
  deleteMemberLevel,
  getMemberLevel,
  getMemberLevelList,
  getSimpleMemberLevelList,
  updateMemberLevel,
  updateMemberLevelStatus,
} from '#/api/member/level';
import {
  getMemberLevelRecord,
  getMemberLevelRecordPage,
} from '#/api/member/level-record';
import { getMemberPointRecordPage } from '#/api/member/point-record';
import {
  createMemberProfileIndex,
  deleteMemberProfileIndex,
  getMemberProfileIndex,
  getMemberProfileIndexList,
  getMemberProfileIndexPage,
  updateMemberProfileIndex,
  updateMemberProfileIndexStatus,
} from '#/api/member/profile-index';
import {
  clearMemberSegmentCache,
  createMemberSegment,
  deleteMemberSegment,
  getMemberSegment,
  getMemberSegmentPage,
  getMemberSegmentUserIds,
  updateMemberSegment,
  updateMemberSegmentStatus,
} from '#/api/member/segment';
import {
  createMemberSignInConfig,
  deleteMemberSignInConfig,
  getMemberSignInConfig,
  getMemberSignInConfigList,
  updateMemberSignInConfig,
  updateMemberSignInConfigStatus,
} from '#/api/member/sign-in-config';
import { getMemberSignInRecordPage } from '#/api/member/sign-in-record';
import {
  createMemberTag,
  deleteMemberTag,
  getMemberTag,
  getMemberTagList,
  getMemberTagPage,
  getSimpleMemberTagList,
  updateMemberTag,
  updateMemberUserTag,
} from '#/api/member/tag';
import {
  getMemberUser,
  getMemberUserPage,
  getMemberUserPointAdjustment,
  updateMemberUser,
  updateMemberUserLevel,
  updateMemberUserPoint,
  updateMemberUserStatus,
} from '#/api/member/user';
import { DICT_TYPE } from '#/constants/dict-types';
import { setupI18n } from '#/locales';
import MemberUserPointForm from '#/views/member/user/modules/point-form.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';

const client = vi.hoisted(() => ({
  delete: vi.fn(),
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient: client }));
const snapshot = { generation: 'first', token: 'active' };
vi.mock('#/services/session/runtime', () => ({
  getSession: () => ({ capture: () => snapshot }),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe('会员后台 API 封装与后端控制器契约对齐', () => {
  it.each([
    ['为空', null],
    ['缺少编号', { birthday: null }],
    ['不同编号', { id: '1002' }],
    ['数字类型', { id: 1001 }],
    ['额外空格', { id: ' 1001 ' }],
  ] as const)('会员详情%s时在解码处拒绝', async (_reason, detail) => {
    client.get.mockResolvedValueOnce(detail);
    await expect(getMemberUser('1001')).rejects.toThrow(
      '会员详情缺失或会员编号与请求不一致',
    );
    expect(client.get).toHaveBeenCalledExactlyOnceWith('/member/user/get', {
      params: { id: '1001' },
    });
  });

  it('会员用户与收件地址 API 路径、参数与信号透传正确', async () => {
    const controller = new AbortController();
    client.get.mockResolvedValue({ items: [], total: 0 });
    client.put.mockResolvedValue(true);

    await getMemberUserPage({
      createTime: ['2026-12-01T00:00:00', '2026-12-10T23:59:59'],
      page: 1,
      pageSize: 20,
      tagIds: ['101', '102'],
    });
    expect(client.get).toHaveBeenLastCalledWith('/member/user/page', {
      params: {
        createTime: ['2026-12-01T00:00:00', '2026-12-10T23:59:59'],
        page: 1,
        pageSize: 20,
        tagIds: ['101', '102'],
      },
      paramsSerializer: 'repeat',
    });

    client.get.mockResolvedValueOnce({
      birthday: '1995-06-15T00:00:00',
      id: '1001',
    });
    await expect(
      getMemberUser('1001', { signal: controller.signal }),
    ).resolves.toEqual({ birthday: '1995-06-15', id: '1001' });
    expect(client.get).toHaveBeenLastCalledWith('/member/user/get', {
      params: { id: '1001' },
      signal: controller.signal,
    });

    await updateMemberUser({
      id: '1001',
      nickname: '新昵称',
      status: 1,
      tagIds: undefined,
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/user/update',
      { id: '1001', nickname: '新昵称', status: 1 },
      undefined,
    );

    await updateMemberUserStatus({ id: '1001', status: 0 });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/user/update',
      { id: '1001', status: 0 },
      undefined,
    );

    expect(() => updateMemberUser({ id: '1001' })).toThrow('至少需要提供一个待更新字段');
    expect(() =>
      updateMemberUser({
        id: '1001',
        tagIds: null as unknown as string[],
      }),
    ).toThrow('会员标签不能为 null');

    await updateMemberUserLevel({
      id: '1001',
      levelId: '4001',
      reason: '人工调整等级',
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/user/update-level',
      { id: '1001', levelId: '4001', reason: '人工调整等级' },
      undefined,
    );

    await updateMemberUserLevel({
      id: '1001',
      levelId: null,
      reason: '取消会员等级',
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/user/update-level',
      { id: '1001', levelId: null, reason: '取消会员等级' },
      undefined,
    );

    await updateMemberUserPoint({
      bizId: 'adj-contract-1',
      id: '1001',
      changePoint: -25,
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/user/update-point',
      { bizId: 'adj-contract-1', id: '1001', changePoint: -25 },
      undefined,
    );

    expect(() =>
      updateMemberUserPoint({ bizId: '   ', id: '1001', changePoint: 10 }),
    ).toThrow('调账业务键不能为空');
    expect(() =>
      updateMemberUserPoint({ bizId: 'adj-zero', id: '1001', changePoint: 0 }),
    ).toThrow('变动积分必须为非零且在允许范围内的整数');

    client.get.mockResolvedValueOnce({
      action: null,
      bizId: 'adj-contract-1',
      createTime: null,
      point: null,
      recordId: null,
      settled: false,
      totalPoint: null,
      userId: null,
    });
    await getMemberUserPointAdjustment(
      { bizId: 'adj-contract-1', userId: '1001' },
      { signal: controller.signal },
    );
    expect(client.get).toHaveBeenLastCalledWith(
      '/member/user/point-adjustment',
      {
        params: { bizId: 'adj-contract-1', userId: '1001' },
        signal: controller.signal,
      },
    );

    client.get.mockResolvedValueOnce([]);
    await getMemberAddressList('1001', { signal: controller.signal });
    expect(client.get).toHaveBeenLastCalledWith('/member/address/list', {
      params: { userId: '1001' },
      signal: controller.signal,
    });
  });

  it('会员分组与标签 API 使用 /simple-list 及 repeat 序列化', async () => {
    client.get.mockImplementation(async (url: string) =>
      url.endsWith('/page') ? { items: [], total: 0 } : [],
    );
    client.post.mockResolvedValue('2001');
    client.put.mockResolvedValue(true);
    client.delete.mockResolvedValue(true);

    await getMemberGroupPage({ name: '核心', page: 1, pageSize: 10 });
    expect(client.get).toHaveBeenLastCalledWith('/member/group/page', {
      params: { name: '核心', page: 1, pageSize: 10 },
      paramsSerializer: 'repeat',
    });
    await getSimpleMemberGroupList();
    expect(client.get).toHaveBeenLastCalledWith('/member/group/simple-list');
    await getMemberGroup('2001');
    expect(client.get).toHaveBeenLastCalledWith('/member/group/get', {
      params: { id: '2001' },
    });
    await createMemberGroup({ name: '核心会员', status: 1 });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/group/create',
      { name: '核心会员', status: 1 },
      undefined,
    );
    await updateMemberGroup({ id: '2001', name: 'VIP', remark: null, status: 1 });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/group/update',
      { id: '2001', name: 'VIP', remark: null, status: 1 },
      undefined,
    );
    await deleteMemberGroup('2001');
    expect(client.delete).toHaveBeenLastCalledWith('/member/group/delete', {
      params: { id: '2001' },
    });

    await getMemberTagPage({ page: 1, pageSize: 10 });
    expect(client.get).toHaveBeenLastCalledWith('/member/tag/page', {
      params: { page: 1, pageSize: 10 },
      paramsSerializer: 'repeat',
    });
    await getSimpleMemberTagList();
    expect(client.get).toHaveBeenLastCalledWith('/member/tag/simple-list');
    await getMemberTagList(['3001', '3002']);
    expect(client.get).toHaveBeenLastCalledWith('/member/tag/list', {
      params: { ids: ['3001', '3002'] },
      paramsSerializer: 'repeat',
    });
    await getMemberTag('3001');
    expect(client.get).toHaveBeenLastCalledWith('/member/tag/get', {
      params: { id: '3001' },
    });
    await createMemberTag({ name: '高价值' });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/tag/create',
      { name: '高价值' },
      undefined,
    );
    await updateMemberTag({ id: '3001', name: '超高价值' });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/tag/update',
      { id: '3001', name: '超高价值' },
      undefined,
    );
    await deleteMemberTag('3001');
    expect(client.delete).toHaveBeenLastCalledWith('/member/tag/delete', {
      params: { id: '3001' },
    });
    await updateMemberUserTag({
      action: 'add',
      tagIds: ['3001'],
      userIds: ['1001'],
    });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/tag/update-user-tag',
      { action: 'add', tagIds: ['3001'], userIds: ['1001'] },
      undefined,
    );
  });

  it('等级、经验、配置、积分与签到 API 路径与参数契约正确', async () => {
    client.get.mockImplementation(async (url: string) =>
      url.endsWith('/page') ? { items: [], total: 0 } : [],
    );
    client.post.mockResolvedValue('4001');
    client.put.mockResolvedValue(true);
    client.delete.mockResolvedValue(true);

    await getMemberLevelList({ name: '黄金', status: 1 });
    expect(client.get).toHaveBeenLastCalledWith('/member/level/list', {
      params: { name: '黄金', status: 1 },
    });
    await getSimpleMemberLevelList();
    expect(client.get).toHaveBeenLastCalledWith('/member/level/simple-list');
    await getMemberLevel('4001');
    expect(client.get).toHaveBeenLastCalledWith('/member/level/get', {
      params: { id: '4001' },
    });
    await createMemberLevel({
      discountPercent: 95,
      experience: 100,
      level: 1,
      name: '黄金',
      status: 1,
    });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/level/create',
      { discountPercent: 95, experience: 100, level: 1, name: '黄金', status: 1 },
      undefined,
    );
    await updateMemberLevel({
      discountPercent: 90,
      experience: 200,
      id: '4001',
      level: 1,
      name: '黄金',
      status: 1,
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/level/update',
      {
        discountPercent: 90,
        experience: 200,
        id: '4001',
        level: 1,
        name: '黄金',
        status: 1,
      },
      undefined,
    );
    await deleteMemberLevel('4001');
    expect(client.delete).toHaveBeenLastCalledWith('/member/level/delete', {
      params: { id: '4001' },
    });

    await getMemberLevelRecordPage({ page: 1, pageSize: 10, userId: '1001' });
    expect(client.get).toHaveBeenLastCalledWith('/member/level-record/page', {
      params: { page: 1, pageSize: 10, userId: '1001' },
      paramsSerializer: 'repeat',
    });
    await getMemberLevelRecord('5001');
    expect(client.get).toHaveBeenLastCalledWith('/member/level-record/get', {
      params: { id: '5001' },
    });

    await getMemberExperienceRecordPage({ bizType: 4, page: 1, pageSize: 10 });
    expect(client.get).toHaveBeenLastCalledWith(
      '/member/experience-record/page',
      {
        params: { bizType: 4, page: 1, pageSize: 10 },
        paramsSerializer: 'repeat',
      },
    );
    await getMemberExperienceRecord('6001');
    expect(client.get).toHaveBeenLastCalledWith(
      '/member/experience-record/get',
      { params: { id: '6001' } },
    );

    await getMemberConfig();
    expect(client.get).toHaveBeenLastCalledWith('/member/config/get', undefined);
    await saveMemberConfig({
      deletionRetentionDays: 200,
      original: { deletionRetentionDays: 180 },
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/config/save',
      {
        deletionRetentionDays: 200,
        original: { deletionRetentionDays: 180 },
      },
      undefined,
    );

    await getMemberPointRecordPage({ action: 1, page: 1, pageSize: 10 });
    expect(client.get).toHaveBeenLastCalledWith('/member/point/record/page', {
      params: { action: 1, page: 1, pageSize: 10 },
      paramsSerializer: 'repeat',
    });

    await getMemberSignInConfigList();
    expect(client.get).toHaveBeenLastCalledWith('/member/sign-in/config/list');
    await getMemberSignInConfig('7001');
    expect(client.get).toHaveBeenLastCalledWith('/member/sign-in/config/get', {
      params: { id: '7001' },
    });
    await createMemberSignInConfig({
      day: 1,
      experience: 5,
      point: 10,
      status: 1,
    });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/sign-in/config/create',
      { day: 1, experience: 5, point: 10, status: 1 },
      undefined,
    );
    await updateMemberSignInConfig({
      day: 1,
      experience: 5,
      id: '7001',
      point: 20,
      status: 1,
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/sign-in/config/update',
      { day: 1, experience: 5, id: '7001', point: 20, status: 1 },
      undefined,
    );
    await deleteMemberSignInConfig('7001');
    expect(client.delete).toHaveBeenLastCalledWith(
      '/member/sign-in/config/delete',
      { params: { id: '7001' } },
    );

    await getMemberSignInRecordPage({
      page: 1,
      pageSize: 10,
      signDate: ['2026-12-01', '2026-12-10'],
    });
    expect(client.get).toHaveBeenLastCalledWith('/member/sign-in/record/page', {
      params: {
        page: 1,
        pageSize: 10,
        signDate: ['2026-12-01', '2026-12-10'],
      },
      paramsSerializer: 'repeat',
    });
  });

  it('画像指标与动态分群 API（含 POST clear-cache JSON body）契约正确', async () => {
    client.get.mockImplementation(async (url: string) =>
      url.endsWith('/page') || url.endsWith('/get-user-ids')
        ? { items: [], total: 0 }
        : [],
    );
    client.post.mockResolvedValue('8001');
    client.put.mockResolvedValue(true);
    client.delete.mockResolvedValue(true);

    await getMemberProfileIndexPage({ category: 'basic', page: 1, pageSize: 10 });
    expect(client.get).toHaveBeenLastCalledWith('/member/profile-index/page', {
      params: { category: 'basic', page: 1, pageSize: 10 },
      paramsSerializer: 'repeat',
    });
    await getMemberProfileIndexList(['8001']);
    expect(client.get).toHaveBeenLastCalledWith('/member/profile-index/list', {
      params: { ids: ['8001'] },
      paramsSerializer: 'repeat',
    });
    await getMemberProfileIndex('8001');
    expect(client.get).toHaveBeenLastCalledWith('/member/profile-index/get', {
      params: { id: '8001' },
    });
    await createMemberProfileIndex({
      category: 'basic',
      code: 'user_point',
      dataType: 'number',
      name: '积分',
      sourceType: 'table',
      status: 1,
    });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/profile-index/create',
      {
        category: 'basic',
        code: 'user_point',
        dataType: 'number',
        name: '积分',
        sourceType: 'table',
        status: 1,
      },
      undefined,
    );
    await updateMemberProfileIndex({
      category: 'basic',
      code: 'user_point',
      dataType: 'number',
      id: '8001',
      name: '积分余额',
      sourceType: 'table',
      status: 1,
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/profile-index/update',
      {
        category: 'basic',
        code: 'user_point',
        dataType: 'number',
        id: '8001',
        name: '积分余额',
        sourceType: 'table',
        status: 1,
      },
      undefined,
    );
    await deleteMemberProfileIndex('8001');
    expect(client.delete).toHaveBeenLastCalledWith(
      '/member/profile-index/delete',
      { params: { id: '8001' } },
    );

    const ruleExpression = {
      conditions: [{ field: 'point', operator: 'gte', value: 100 }],
      groups: [],
      logicalOperator: 'and' as const,
    };
    await getMemberSegmentPage({ page: 1, pageSize: 10 });
    expect(client.get).toHaveBeenLastCalledWith('/member/segment/page', {
      params: { page: 1, pageSize: 10 },
      paramsSerializer: 'repeat',
    });
    await getMemberSegment('9001');
    expect(client.get).toHaveBeenLastCalledWith('/member/segment/get', {
      params: { id: '9001' },
    });
    await createMemberSegment({
      name: '高积分会员',
      ruleExpression,
      status: 1,
    });
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/segment/create',
      { name: '高积分会员', ruleExpression, status: 1 },
      undefined,
    );
    await updateMemberSegment({
      id: '9001',
      name: '高积分会员',
      ruleExpression,
      status: 1,
    });
    expect(client.put).toHaveBeenLastCalledWith(
      '/member/segment/update',
      { id: '9001', name: '高积分会员', ruleExpression, status: 1 },
      undefined,
    );
    await deleteMemberSegment('9001');
    expect(client.delete).toHaveBeenLastCalledWith('/member/segment/delete', {
      params: { id: '9001' },
    });
    await getMemberSegmentUserIds({ id: '9001', page: 1, pageSize: 20 });
    expect(client.get).toHaveBeenLastCalledWith('/member/segment/get-user-ids', {
      params: { id: '9001', page: 1, pageSize: 20 },
    });
    const config = { __session: { generation: 'editor', token: 'active' } };
    await clearMemberSegmentCache('9001', config);
    expect(client.post).toHaveBeenLastCalledWith(
      '/member/segment/clear-cache',
      {
        id: '9001',
      },
      config,
    );
  });

  it('5 个会员子资源行内状态切换走 PUT .../update-status 并严格校验十进制字符串 id 与整型 0/1 状态', async () => {
    client.put.mockResolvedValue(true);

    const cases = [
      {
        fn: updateMemberGroupStatus,
        id: '2001',
        url: '/member/group/update-status',
        view: 'group/index.vue',
      },
      {
        fn: updateMemberSegmentStatus,
        id: '9001',
        url: '/member/segment/update-status',
        view: 'segment/index.vue',
      },
      {
        fn: updateMemberLevelStatus,
        id: '4001',
        url: '/member/level/update-status',
        view: 'level/index.vue',
      },
      {
        fn: updateMemberProfileIndexStatus,
        id: '8001',
        url: '/member/profile-index/update-status',
        view: 'profile-index/index.vue',
      },
      {
        fn: updateMemberSignInConfigStatus,
        id: '7001',
        url: '/member/sign-in/config/update-status',
        view: 'sign-in-config/index.vue',
      },
    ] as const;

    const config = { __session: { generation: 'editor', token: 'active' } };
    for (const item of cases) {
      await item.fn({ id: item.id, status: 0 }, config);
      expect(client.put).toHaveBeenLastCalledWith(
        item.url,
        { id: item.id, status: 0 },
        config,
      );
      await item.fn({ id: item.id, status: 1 });
      expect(client.put).toHaveBeenLastCalledWith(
        item.url,
        { id: item.id, status: 1 },
        undefined,
      );

      expect(() =>
        item.fn({ id: 2001 as unknown as string, status: 1 }),
      ).toThrow(/规范十进制字符串/);
      expect(() => item.fn({ id: '002001', status: 1 })).toThrow(
        /规范十进制字符串/,
      );
      expect(() =>
        item.fn({ id: '9223372036854775808', status: 1 }),
      ).toThrow(/64 位|上限|十进制/);
      expect(() =>
        item.fn({ id: item.id, status: '1' as unknown as 1 }),
      ).toThrow(/整型 0（关闭）或 1（开启）/);
      expect(() =>
        item.fn({ id: item.id, status: true as unknown as 1 }),
      ).toThrow(/整型 0（关闭）或 1（开启）/);

      const viewSource = readFileSync(
        resolve(
          __dirname,
          '../../dushan-frontend/apps/web-ele/src/views/member',
          item.view,
        ),
        'utf8',
      );
      expect(viewSource).toMatch(/Status\(\s*\{/);
    }
  });
});

describe('会员字典常量与 12 个页面结构规范核对', () => {
  const memberViewRoot = resolve(
    __dirname,
    '../../dushan-frontend/apps/web-ele/src/views/member',
  );
  const expectedDirs = [
    'user',
    'group',
    'tag',
    'level',
    'level-record',
    'experience-record',
    'config',
    'point-record',
    'sign-in-config',
    'sign-in-record',
    'profile-index',
    'segment',
  ];

  function collectFiles(directory: string): string[] {
    return readdirSync(directory, { withFileTypes: true }).flatMap((entry) =>
      entry.isDirectory()
        ? collectFiles(resolve(directory, entry.name))
        : [resolve(directory, entry.name)],
    );
  }

  it('DICT_TYPE 包含规格定义的 7 个会员字典类型与 terminal 字典', () => {
    expect(DICT_TYPE.MEMBER_EXPERIENCE_BIZ_TYPE).toBe(
      'member_experience_biz_type',
    );
    expect(DICT_TYPE.MEMBER_IDENTITY_TYPE).toBe('member_identity_type');
    expect(DICT_TYPE.MEMBER_POINT_ACTION).toBe('member_point_action');
    expect(DICT_TYPE.MEMBER_POINT_BIZ_TYPE).toBe('member_point_biz_type');
    expect(DICT_TYPE.MEMBER_POINT_EXPIRE_TYPE).toBe('member_point_expire_type');
    expect(DICT_TYPE.MEMBER_PROFILE_INDEX_CATEGORY).toBe(
      'member_profile_index_category',
    );
    expect(DICT_TYPE.MEMBER_PROFILE_INDEX_DATA_TYPE).toBe(
      'member_profile_index_data_type',
    );
    expect(DICT_TYPE.TERMINAL).toBe('terminal');
  });

  it('12 个会员入口页全部存在且严格遵守 web-ele 布局与权限约束', () => {
    const backendPermissionCodes = new Set([
      'member:user:query',
      'member:user:update',
      'member:user:update-level',
      'member:user:update-point',
      'member:group:query',
      'member:group:create',
      'member:group:update',
      'member:group:delete',
      'member:tag:query',
      'member:tag:create',
      'member:tag:update',
      'member:tag:delete',
      'member:level:query',
      'member:level:create',
      'member:level:update',
      'member:level:delete',
      'member:level-record:query',
      'member:experience-record:query',
      'member:config:query',
      'member:config:save',
      'member:point-record:query',
      'member:sign-in-config:query',
      'member:sign-in-config:create',
      'member:sign-in-config:update',
      'member:sign-in-config:delete',
      'member:sign-in-record:query',
      'member:profile-index:query',
      'member:profile-index:create',
      'member:profile-index:update',
      'member:profile-index:delete',
      'member:segment:query',
      'member:segment:create',
      'member:segment:update',
      'member:segment:delete',
    ]);

    for (const dir of expectedDirs) {
      const entry = resolve(memberViewRoot, dir, 'index.vue');
      expect(existsSync(entry), `缺少入口页 ${dir}/index.vue`).toBe(true);
      const content = readFileSync(entry, 'utf8');
      expect(content).toContain('<Page auto-content-height>');
      expect(content).toMatch(/defineOptions\(\{\s*name:\s*'Member[A-Z]/);
    }

    for (const file of collectFiles(memberViewRoot)) {
      const content = readFileSync(file, 'utf8');
      expect(content, file).not.toMatch(/\bElRow\b|\bElCol\b/);
      expect(content, file).not.toContain('#toolbar-actions');
      expect(content, file).not.toContain("type: 'link'");
      expect(content, file).not.toContain('useVbenDrawer');
      expect(content, file).not.toContain('ElMessageBox');
      expect(content, file).not.toContain('useI18n');
      expect(content, file).not.toContain('pageNo');
      expect(content, file).not.toContain('MEMBER_TERMINAL_LABELS');
      if (content.includes('$t(')) {
        expect(content, file).toContain("import { $t } from '#/locales'");
      }
      for (const match of content.matchAll(/'(member:[^']+)'/g)) {
        expect(
          backendPermissionCodes.has(match[1]!),
          `未在后端声明的权限码：${match[1]} (${file})`,
        ).toBe(true);
      }
    }
  });
});

describe('会员调积分弹窗幂等键、断响应查账与缺目标阻断', () => {
  const sampleMember = {
    areaId: null,
    areaName: null,
    avatar: null,
    birthday: null,
    createTime: '2026-12-01T00:00:00',
    email: null,
    experience: 80,
    groupId: null,
    groupName: null,
    id: '1001',
    levelId: null,
    levelName: null,
    loginDate: null,
    loginIp: null,
    mark: null,
    mobile: '13800138000',
    name: '渡山',
    nickname: '渡山',
    point: 120,
    registerIp: null,
    registerTerminal: 20,
    sex: 1,
    status: 1,
    tagIds: [],
    tagNames: [],
    username: 'member_user',
  };

  afterAll(() => vi.dynamicImportSettled());

  async function mountPointModal(onSuccess = vi.fn()) {
    await initComponentAdapter();
    await initSetupVbenForm();
    const [Modal, modal] = useVbenModal({
      connectedComponent: MemberUserPointForm,
    });
    const app = createApp({
      render: () => h(Modal, { onSuccess }),
    });
    const pinia = createPinia();
    app.use(pinia);
    useUserStore(pinia).setUserInfo({
      avatar: '',
      realName: '操作员',
      userId: 'op-contract',
      username: 'operator',
    });
    await setupI18n(app);
    const host = document.createElement('div');
    document.body.append(host);
    app.mount(host);
    onTestFinished(() => {
      app.unmount();
      host.remove();
    });
    return { host, modal, onSuccess };
  }

  function captureForms() {
    const captured: FormApi[] = [];
    const origSetValues = FormApi.prototype.setValues;
    const spy = vi
      .spyOn(FormApi.prototype, 'setValues')
      .mockImplementation(function (this: FormApi, ...args) {
        if (!captured.includes(this)) captured.push(this);
        return origSetValues.apply(this, args);
      });
    onTestFinished(() => spy.mockRestore());
    return captured;
  }

  it('打开弹窗缺少或空白会员编号以及加载失败时报错并禁用确认，不发起调账请求', async () => {
    const { modal } = await mountPointModal();
    modal.setData({}).open();
    await vi.dynamicImportSettled();
    await nextTick();

    expect(modal.state.confirmDisabled).toBe(true);
    expect(document.body.textContent).toContain('缺少会员编号，无法调整积分');
    modal.onConfirm();
    await vi.dynamicImportSettled();
    expect(client.get).not.toHaveBeenCalled();
    expect(client.put).not.toHaveBeenCalled();

    // 纯空白 id 同样阻断
    modal.close();
    await nextTick();
    modal.setData({ id: '   ' }).open();
    await vi.dynamicImportSettled();
    await nextTick();

    expect(modal.state.confirmDisabled).toBe(true);
    expect(document.body.textContent).toContain('缺少会员编号，无法调整积分');
    expect(client.get).not.toHaveBeenCalled();

    // 详情请求失败时保持禁用确认并展示加载失败提示，不发起调账
    client.get.mockRejectedValueOnce(new Error('detail load failed'));
    modal.close();
    await nextTick();
    modal.setData({ id: '1001' }).open();
    await vi.waitFor(() => expect(client.get).toHaveBeenCalledTimes(1));
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('加载会员详情失败，请关闭后重试'),
    );
    expect(modal.state.confirmDisabled).toBe(true);
    modal.onConfirm();
    await vi.dynamicImportSettled();
    expect(client.put).not.toHaveBeenCalled();
  });

  it('待确认态重试遇 401 或不确定业务码时不得轮换业务键，且超范围输入不进入待确认态', async () => {
    client.get.mockResolvedValue(sampleMember);
    const forms = captureForms();
    const { modal } = await mountPointModal();

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false));

    // 1. 超 int32 范围的输入在发起请求前直接拦截，不发 PUT 也不进入待确认查账态
    await forms[0]!.setFieldValue('changePoint', 2_147_483_648);
    await nextTick();
    modal.onConfirm();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(client.put).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toContain('待确认调账');

    // 2. 首次提交遇 423(LOCKED) 属于结果不确定，必须锁定当前 bizId
    client.put.mockRejectedValueOnce(
      new BusinessError(
        { code: 423, data: null, error: null, message: '请求失败，请稍后重试' },
        { url: '/member/user/update-point' },
      ),
    );
    await forms[0]!.setFieldValue('changePoint', 40);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(1));
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('待确认调账'),
    );
    const lockedBizId = (client.put.mock.calls[0]![1] as { bizId: string })
      .bizId;

    // 3. 待确认态下重试遇 HTTP 401 -> 必须继续锁定原 bizId，绝不清空或换键
    client.put.mockRejectedValueOnce({ response: { status: 401 } });
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(2));
    await vi.waitFor(() => expect(modal.state.submitting).toBe(false));
    expect(client.put.mock.calls[1]![1]).toEqual({
      bizId: lockedBizId,
      id: '1001',
      changePoint: 40,
    });
    expect(document.body.textContent).toContain(`业务键：${lockedBizId}`);

    // 4. 待确认态下重试遇业务码 900(REPEATED_REQUESTS) -> 仍锁定原 bizId
    client.put.mockRejectedValueOnce(
      new BusinessError(
        { code: 900, data: null, error: null, message: '重复请求，请稍后重试' },
        { url: '/member/user/update-point' },
      ),
    );
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(3));
    await vi.waitFor(() => expect(modal.store.state.submitting).toBe(false));
    expect(client.put.mock.calls[2]![1]).toEqual({
      bizId: lockedBizId,
      id: '1001',
      changePoint: 40,
    });
    expect(document.body.textContent).toContain(`业务键：${lockedBizId}`);

    // 5. 核对调账结果请求进行中时，点击确定必须拦截不得并发发 PUT
    let resolveReconcile!: (value: unknown) => void;
    client.get.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveReconcile = resolve;
        }),
    );
    const reconcileButton = Array.from(
      document.querySelectorAll('button'),
    ).find((btn) => btn.textContent?.includes('核对调账结果'));
    expect(reconcileButton).toBeTruthy();
    reconcileButton!.click();
    await vi.waitFor(() => expect(client.get).toHaveBeenCalledTimes(2));

    modal.onConfirm();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(client.put).toHaveBeenCalledTimes(3);

    resolveReconcile({
      action: null,
      bizId: lockedBizId,
      createTime: null,
      point: null,
      recordId: null,
      settled: false,
      totalPoint: null,
      userId: null,
    });
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain(
        '主库尚未查到该业务键落账记录',
      ),
    );

    // 6. 查账完成后仍保持同业务键可直接重试并成功闭环
    client.put.mockResolvedValueOnce(true);
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(4));
    expect(client.put.mock.calls[3]![1]).toEqual({
      bizId: lockedBizId,
      id: '1001',
      changePoint: 40,
    });
  });

  it('断响应后锁定原业务键，禁止改额重发，同额重试复用原键且查账确认落账后闭环', async () => {
    let firstBizId = '';
    client.get.mockImplementation(async (url: string) => {
      if (url === '/member/user/get') return sampleMember;
      if (url === '/member/user/point-adjustment') {
        return {
          action: 1,
          bizId: firstBizId,
          createTime: '2026-12-13T00:00:00',
          point: 50,
          recordId: '9001',
          settled: true,
          totalPoint: 170,
          userId: '1001',
        };
      }
      return null;
    });
    client.put.mockRejectedValueOnce(new Error('Network timeout'));

    const forms = captureForms();
    const { modal, onSuccess } = await mountPointModal();

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false));

    await forms[0]!.setFieldValue('changePoint', 50);
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(1));
    await vi.waitFor(() =>
      expect(
        Array.from(document.querySelectorAll('button')).some((btn) =>
          btn.textContent?.includes('核对调账结果'),
        ),
      ).toBe(true),
    );
    const firstCallPayload = client.put.mock.calls[0]![1] as {
      bizId: string;
      changePoint: number;
      id: string;
    };
    firstBizId = firstCallPayload.bizId;
    expect(firstCallPayload.id).toBe('1001');
    expect(firstCallPayload.changePoint).toBe(50);
    expect(firstBizId).toMatch(/^adj-[0-9a-f]{32}$/);
    expect(onSuccess).not.toHaveBeenCalled();

    // 未知结果状态下尝试修改金额直接提交 -> 必须拦截，不得发第二次 PUT
    await forms[0]!.setFieldValue('changePoint', 80);
    await nextTick();
    modal.onConfirm();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(client.put).toHaveBeenCalledTimes(1);

    // 恢复原金额并重试（再次模拟超时）-> 必须复用完全相同的 bizId
    client.put.mockRejectedValueOnce(new Error('Network timeout again'));
    await forms[0]!.setFieldValue('changePoint', 50);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(2));
    expect(client.put.mock.calls[1]![1]).toEqual({
      bizId: firstBizId,
      id: '1001',
      changePoint: 50,
    });

    // 点击“核对调账结果”查到已落账 -> 不再重发 PUT，触发 success 回调
    const reconcileButton = Array.from(
      document.querySelectorAll('button'),
    ).find((btn) => btn.textContent?.includes('核对调账结果'));
    expect(reconcileButton).toBeTruthy();
    reconcileButton!.click();

    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(client.get).toHaveBeenCalledWith('/member/user/point-adjustment', {
      __session: snapshot,
      errorMessageMode: 'form',
      params: { bizId: firstBizId, userId: '1001' },
      signal: expect.any(AbortSignal),
    });
    expect(client.put).toHaveBeenCalledTimes(2);
  });

  it('明确业务拒绝释放原键；查账业务键不符或未落账均禁止换键，仅在同键重试确认终态后才释放换键', async () => {
    let timedOutBizId = '';
    let reconcileAttempt = 0;
    client.get.mockImplementation(async (url: string) => {
      if (url === '/member/user/get') return sampleMember;
      if (url === '/member/user/point-adjustment') {
        reconcileAttempt += 1;
        if (reconcileAttempt === 1) {
          return {
            action: null,
            bizId: 'unused',
            createTime: null,
            point: null,
            recordId: null,
            settled: false,
            totalPoint: null,
            userId: null,
          };
        }
        return {
          action: null,
          bizId: timedOutBizId,
          createTime: null,
          point: null,
          recordId: null,
          settled: false,
          totalPoint: null,
          userId: null,
        };
      }
      return null;
    });
    // 1. 明确的写前业务拒绝（余额不足）不锁定待确认状态，并轮换业务键
    client.put.mockRejectedValueOnce(
      new BusinessError(
        {
          code: 1_003_001_004,
          data: null,
          error: null,
          message: '会员积分余额不足',
        },
        { url: '/member/user/update-point' },
      ),
    );
    // 2. 紧接着网络超时进入未知态，仅允许同键同额重试；确认 true 后重开才允许换键重填
    client.put.mockRejectedValueOnce(new Error('Connection reset'));
    client.put.mockResolvedValueOnce(true);
    client.put.mockResolvedValueOnce(true);

    const forms = captureForms();
    const { modal, onSuccess } = await mountPointModal();

    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(forms.length).toBeGreaterThan(0));
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false));

    await forms[0]!.setFieldValue('changePoint', -999);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(modal.state.submitting).toBe(false));
    const rejectedBizId = (client.put.mock.calls[0]![1] as { bizId: string })
      .bizId;

    await forms[0]!.setFieldValue('changePoint', -30);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(client.put).toHaveBeenCalledTimes(2));
    await vi.waitFor(() =>
      expect(
        Array.from(document.querySelectorAll('button')).some((btn) =>
          btn.textContent?.includes('核对调账结果'),
        ),
      ).toBe(true),
    );
    timedOutBizId = (client.put.mock.calls[1]![1] as { bizId: string }).bizId;
    expect(timedOutBizId).not.toBe(rejectedBizId);

    // 首次查账返回与请求不符的业务键 -> 留在未知态，禁止放开重填
    const reconcileButton = Array.from(
      document.querySelectorAll('button'),
    ).find((btn) => btn.textContent?.includes('核对调账结果'));
    expect(reconcileButton).toBeTruthy();
    reconcileButton!.click();
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain('核对调账结果失败'),
    );
    expect(
      Array.from(document.querySelectorAll('button')).some((btn) =>
        btn.textContent?.includes('重新填写'),
      ),
    ).toBe(false);

    // 二次查账返回同业务键 settled=false -> 主库无记录仍无法排除在途提交，禁止放开换键
    reconcileButton!.click();
    await vi.waitFor(() =>
      expect(document.body.textContent).toContain(
        '主库尚未查到该业务键落账记录',
      ),
    );
    expect(
      Array.from(document.querySelectorAll('button')).some((btn) =>
        btn.textContent?.includes('重新填写'),
      ),
    ).toBe(false);

    // 尝试改额为 20 必须被拦截，不得发新 PUT
    await forms[0]!.setFieldValue('changePoint', 20);
    await nextTick();
    modal.onConfirm();
    await vi.dynamicImportSettled();
    await nextTick();
    expect(client.put).toHaveBeenCalledTimes(2);

    // 保持原额 -30 同键重试并拿到明确 true，才释放原业务键
    await forms[0]!.setFieldValue('changePoint', -30);
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(client.put.mock.calls[2]![1]).toEqual({
      bizId: timedOutBizId,
      id: '1001',
      changePoint: -30,
    });

    // 确认终态释放后重新打开同一会员，才能分配新业务键并提交新金额
    modal.setData({ id: '1001' }).open();
    await vi.dynamicImportSettled();
    await vi.waitFor(() => expect(modal.state.confirmDisabled).toBe(false));
    await forms.at(-1)!.setFieldValue('changePoint', 20);
    await nextTick();
    modal.onConfirm();

    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(2));
    const finalPayload = client.put.mock.calls[3]![1] as {
      bizId: string;
      changePoint: number;
      id: string;
    };
    expect(finalPayload.id).toBe('1001');
    expect(finalPayload.changePoint).toBe(20);
    expect(finalPayload.bizId).not.toBe(timedOutBizId);
  });
});
