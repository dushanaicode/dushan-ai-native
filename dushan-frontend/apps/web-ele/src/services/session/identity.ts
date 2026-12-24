import type { AuthApi } from '../../api/core/auth';

export class SessionIdentityError extends TypeError {}

export function isSessionUserId(value: unknown): value is string {
  return (
    typeof value === 'string' &&
    /^[1-9][0-9]{0,18}$/.test(value) &&
    BigInt(value) <= 9_223_372_036_854_775_807n
  );
}

export function decodeLoginResult(
  value: unknown,
  action: '刷新' | '登录',
): AuthApi.LoginResult {
  if (
    typeof value !== 'object' ||
    value === null ||
    !('accessToken' in value) ||
    typeof value.accessToken !== 'string' ||
    value.accessToken.trim().length === 0
  ) {
    throw new SessionIdentityError(action + '接口必须返回非空令牌');
  }
  if (!('userId' in value) || !isSessionUserId(value.userId)) {
    throw new SessionIdentityError(action + '接口必须返回有效用户编号');
  }
  return { accessToken: value.accessToken, userId: value.userId };
}
