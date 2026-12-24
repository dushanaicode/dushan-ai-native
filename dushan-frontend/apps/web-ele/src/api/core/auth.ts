import type { UserInfo } from '@vben/types';

import type { MenuNode } from '../../router/menu-adapter';

import type { NativeRequestConfig } from '#/api/response';

import { z } from '@vben/common-ui';
import { preferences } from '@vben/preferences';

import {
  AUTH_PASSWORD_CHANGE_REQUIRED,
  BusinessError,
} from '#/api/business-error';
import { notifyError } from '#/api/error-feedback';
import {
  anonymousClient,
  authenticationClient,
  requestClient,
} from '#/api/request';

import { parseBackendMenus } from '../../router/backend-menu';
import { readRedirect } from '../../router/session-access';
import { decodeLoginResult } from '../../services/session/identity';

export namespace AuthApi {
  export interface PasswordPolicyRespVO {
    minLength: number;
    maxBytes: number;
  }

  /** 登录接口参数 */
  export interface LoginParams {
    newPassword?: string;
    password?: string;
    username?: string;
    verification?: null | string;
  }

  /** 登录接口返回值 */
  export interface LoginResult {
    accessToken: string;
    userId: string;
  }

  export interface SmsLoginParams {
    mobile: string;
    code: string;
  }

  export interface RegisterParams {
    username: string;
    nickname: string;
    password: string;
    verification?: null | string;
  }

  export interface SocialLoginParams {
    type: number;
    code: string;
    state: string;
  }

  export interface SocialProvider {
    type: number;
    name: string;
    source: string;
    mode: 'browser' | 'native';
    codeParameter: string;
  }

  export interface SmsSendParams {
    mobile: string;
    verification?: null | string;
  }

  export type RecoveryTarget =
    | { channel: 'email'; email: string }
    | { channel: 'sms'; mobile: string };

  export interface LogoutOptions {
    includeRefreshCookie?: boolean;
    signal?: AbortSignal;
  }
}

const authenticationOptions: NativeRequestConfig = { withCredentials: true };

export async function getPasswordPolicy(): Promise<AuthApi.PasswordPolicyRespVO> {
  return z
    .object({
      minLength: z.number().int().positive(),
      maxBytes: z.number().int().positive(),
    })
    .parse(
      await anonymousClient.get('/system/auth/password-policy', {
        withCredentials: true,
      }),
    );
}

export async function getSocialProvidersApi() {
  const config: NativeRequestConfig = {
    ...authenticationOptions,
    errorMessageMode: 'form',
  };
  return z
    .array(
      z.object({
        type: z.number().int().positive(),
        name: z.string().min(1),
        source: z.string().regex(/^[A-Z][A-Z0-9_]*$/),
        mode: z.literal('browser'),
        codeParameter: z.string().regex(/^[a-zA-Z][a-zA-Z0-9_]*$/),
      }),
    )
    .parse(await anonymousClient.get('/system/auth/social-providers', config));
}

export async function socialAuthRedirectApi(type: number, redirectUri: string) {
  return z
    .string()
    .url()
    .parse(
      await anonymousClient.post(
        '/system/auth/social-auth-redirect',
        undefined,
        {
          ...authenticationOptions,
          params: { type, redirectUri },
        },
      ),
    );
}

export async function socialLoginApi(data: AuthApi.SocialLoginParams) {
  const config: NativeRequestConfig = {
    withCredentials: true,
    errorMessageMode: 'form',
  };
  return decodeLoginResult(
    await anonymousClient.post<unknown>(
      '/system/auth/social-login',
      data,
      config,
    ),
    '登录',
  );
}

/** 注册入口需双端开启；无法取得服务端许可时保持关闭。 */
export async function isRegistrationEnabled(): Promise<boolean> {
  if (import.meta.env.VITE_APP_REGISTER_ENABLE !== 'true') return false;
  try {
    return z
      .boolean()
      .parse(
        await authenticationClient.get('/system/auth/registration-enabled'),
      );
  } catch {
    return false;
  }
}

export async function registerApi(data: AuthApi.RegisterParams) {
  return decodeLoginResult(
    await anonymousClient.post<unknown>(
      '/system/auth/register',
      {
        username: data.username,
        nickname: data.nickname,
        password: data.password,
        verification: data.verification,
      },
      authenticationOptions,
    ),
    '登录',
  );
}

/** 登录用户的身份、角色、权限码与授权菜单，由后端一次返回。 */
export interface PermissionInfo {
  menus: MenuNode[];
  permissions: string[];
  user: UserInfo;
}

/** 只声明前端消费的字段；后端其余字段（deptId、email 等）在此丢弃。 */
const permissionInfoSchema = z.object({
  menus: z.array(z.unknown()),
  permissions: z.array(z.string().min(1)),
  roles: z.array(z.string().min(1)),
  user: z.object({
    avatar: z.string(),
    id: z.string().min(1),
    nickname: z.string(),
    username: z.string().min(1),
  }),
});

/**
 * 登录
 */
export async function loginApi(data: AuthApi.LoginParams) {
  if (
    typeof data.username !== 'string' ||
    data.username.length === 0 ||
    typeof data.password !== 'string' ||
    data.password.length === 0
  )
    throw new TypeError('登录需要用户名和密码');
  if (
    data.verification !== undefined &&
    data.verification !== null &&
    typeof data.verification !== 'string'
  )
    throw new TypeError('验证码结果必须是字符串或 null');
  if (
    data.newPassword !== undefined &&
    (typeof data.newPassword !== 'string' || data.newPassword.length === 0)
  )
    throw new TypeError('新密码必须是非空字符串');
  const config: NativeRequestConfig = {
    ...authenticationOptions,
    errorMessageMode: 'form',
  };
  try {
    const result = await anonymousClient.post<unknown>(
      '/system/auth/login',
      {
        username: data.username,
        password: data.password,
        verification: data.verification,
        ...(data.newPassword === undefined
          ? {}
          : { newPassword: data.newPassword }),
      },
      config,
    );
    return decodeLoginResult(result, '登录');
  } catch (error) {
    if (
      error instanceof BusinessError &&
      error.code !== AUTH_PASSWORD_CHANGE_REQUIRED
    )
      notifyError(error);
    throw error;
  }
}

export async function smsLoginApi(data: AuthApi.SmsLoginParams) {
  return decodeLoginResult(
    await anonymousClient.post<unknown>(
      '/system/auth/sms-login',
      data,
      authenticationOptions,
    ),
    '登录',
  );
}

export async function sendLoginSmsApi(
  data: AuthApi.SmsSendParams,
): Promise<number> {
  const result = await anonymousClient.post<unknown>(
    '/system/auth/send-sms-code',
    {
      ...data,
      scene: 21,
    },
    authenticationOptions,
  );
  return z.number().int().min(4).max(6).parse(result);
}

export async function sendRecoveryCodeApi(
  data: AuthApi.RecoveryTarget & { verification?: null | string },
) {
  return z
    .number()
    .int()
    .min(4)
    .max(6)
    .parse(
      await anonymousClient.post(
        '/system/auth/send-password-reset-code',
        data,
        authenticationOptions,
      ),
    );
}

export async function resetPasswordApi(
  data: AuthApi.RecoveryTarget & { code: string; password: string },
) {
  return z
    .literal(true)
    .parse(
      await anonymousClient.post(
        '/system/auth/reset-password',
        data,
        authenticationOptions,
      ),
    );
}

/**
 * 刷新accessToken
 *
 * 携带发起本次续期的原访问令牌与刷新 Cookie，由后端核对同族会话后再轮换。
 */
export async function refreshTokenApi(
  signal: AbortSignal,
  accessToken: string,
) {
  if (typeof accessToken !== 'string' || accessToken.length === 0) {
    throw new TypeError('刷新令牌必须提供非空原访问令牌');
  }
  const result = await authenticationClient.post<unknown>(
    '/system/auth/refresh-token',
    undefined,
    {
      headers: { Authorization: `Bearer ${accessToken}` },
      signal,
      withCredentials: true,
    },
  );
  return decodeLoginResult(result, '刷新');
}

/**
 * 退出登录
 *
 * 同代注销附带刷新 Cookie，有访问令牌时一并发送。换代后只撤销原访问令牌，
 * 禁止携带新会话的 Cookie。该客户端不安装会话拦截器，退出失败不会触发刷新。
 */
export async function logoutApi(
  token: null | string,
  options?: AuthApi.LogoutOptions,
) {
  if (token !== null && (typeof token !== 'string' || token.length === 0))
    throw new TypeError('退出登录的访问令牌必须是非空字符串或 null');
  const includeRefreshCookie =
    options === undefined || options.includeRefreshCookie !== false;
  if (!includeRefreshCookie && token === null)
    throw new TypeError('不携带刷新 Cookie 退出时必须提供访问令牌');
  const config: NativeRequestConfig = {
    ...(token === null
      ? {}
      : { headers: { Authorization: `Bearer ${token}` } }),
    withCredentials: includeRefreshCookie,
    ...(includeRefreshCookie ? {} : { adapter: 'fetch' }),
    ...(options !== undefined && options.signal !== undefined
      ? { signal: options.signal }
      : {}),
  };
  const result = await authenticationClient.post<unknown>(
    '/system/auth/logout',
    undefined,
    config,
  );
  if (result !== true) throw new Error('远端注销结果未确认');
}

/**
 * 获取登录用户的权限信息：身份、角色、权限码与授权菜单
 *
 * 后端同一响应提供四者，避免三次请求之间权限变更产生不一致组合。
 * `homePath` 后端不提供，由应用偏好决定。
 */
export async function getPermissionInfoApi(): Promise<PermissionInfo> {
  const body = permissionInfoSchema.parse(
    await requestClient.get<unknown>('/system/auth/get-permission-info'),
  );
  const homePath = preferences.app.defaultHomePath;
  readRedirect(homePath, '');
  return {
    menus: parseBackendMenus(body.menus),
    permissions: body.permissions,
    user: {
      avatar: body.user.avatar,
      desc: '',
      homePath,
      realName: body.user.nickname,
      roles: body.roles,
      token: '',
      userId: body.user.id,
      username: body.user.username,
    },
  };
}
