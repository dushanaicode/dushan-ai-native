import { AxiosError } from '@vben/request';

import { describe, expect, it, vi } from 'vitest';

import { BusinessError } from '../../dushan-frontend/apps/web-ele/src/api/business-error';
import {
  SessionCoordinator,
  type SessionSnapshot,
} from '../../dushan-frontend/apps/web-ele/src/services/session/coordinator';

function createFixture() {
  let snapshot: SessionSnapshot = {
    generation: 'gen-1',
    userId: '1',
    token: 'old-token',
  };
  const expire = vi.fn(async () => {});
  const refresh = vi.fn(async (_signal: AbortSignal) => ({
    accessToken: 'new-token',
    userId: '1',
  }));
  const session = new SessionCoordinator({
    expire,
    lock: (operation) => operation(),
    read: () => snapshot,
    refresh,
    subscribe: () => () => {},
    write: (next) => {
      snapshot = next;
    },
  });
  return { expire, read: () => snapshot, refresh, session };
}

function refreshBusinessError(code: number, message: string) {
  return new BusinessError(
    { code, data: null, error: null, message },
    { url: '/system/auth/refresh-token' },
  );
}

function refreshAxiosError(status?: number) {
  const config = { headers: {}, url: '/system/auth/refresh-token' } as any;
  return new AxiosError(
    status ? `Request failed with status code ${status}` : 'Network Error',
    status ? 'ERR_BAD_RESPONSE' : 'ERR_NETWORK',
    config,
    undefined,
    status
      ? {
          config,
          data: null,
          headers: {},
          status,
          statusText: String(status),
        }
      : undefined,
  );
}

describe('SessionCoordinator 刷新失败的失效判定边界', () => {
  it.each([
    ['数据库死锁系统错误', refreshBusinessError(500, '数据库事务发生死锁')],
    [
      '刷新接口触发限流',
      refreshBusinessError(1_008_021, '请求过于频繁，请稍后重试'),
    ],
    [
      '安全依赖暂不可用',
      refreshBusinessError(1_004_009, '安全依赖暂不可用'),
    ],
    ['网络中断错误', refreshAxiosError()],
    ['网关 502 错误', refreshAxiosError(502)],
    ['通用运行时异常', new Error('temporary failure')],
  ])('遇到非认证错误（%s）时不调用 expire 且保留当前会话', async (_, error) => {
    const { expire, read, refresh, session } = createFixture();
    refresh.mockRejectedValueOnce(error);

    await expect(session.refresh()).rejects.toBe(error);
    expect(expire).not.toHaveBeenCalled();
    expect(read()).toEqual({
      generation: 'gen-1',
      userId: '1',
      token: 'old-token',
    });

    await expect(session.refresh()).resolves.toBe('new-token');
    expect(read()).toEqual({
      generation: 'gen-1',
      userId: '1',
      token: 'new-token',
    });
    session.dispose();
  });

  it.each([
    ['401 未登录', refreshBusinessError(401, '未登录')],
    ['1004001 缺少凭据', refreshBusinessError(1_004_001, '用户未登录')],
    ['1004002 刷新令牌无效', refreshBusinessError(1_004_002, '无效的访问凭据')],
    ['1004003 刷新令牌已过期', refreshBusinessError(1_004_003, '访问凭据已过期')],
    ['1004004 刷新令牌已吊销', refreshBusinessError(1_004_004, '登录态已撤销')],
    ['1004005 账号已禁用', refreshBusinessError(1_004_005, '账号已禁用')],
    ['1004006 凭据已失效', refreshBusinessError(1_004_006, '凭据已失效')],
    ['HTTP 401 响应', refreshAxiosError(401)],
  ])('遇到认证类错误（%s）时清理会话并调用 expire', async (_, error) => {
    const { expire, read, refresh, session } = createFixture();
    refresh.mockRejectedValueOnce(error);

    await expect(session.refresh()).rejects.toBe(error);
    expect(expire).toHaveBeenCalledTimes(1);
    expect(read().token).toBeNull();
    session.dispose();
  });
});
