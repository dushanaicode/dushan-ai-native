import { beforeEach, describe, expect, it, vi } from 'vitest';

import {
  AUTH_PASSWORD_CHANGE_REQUIRED,
  BusinessError,
} from '#/api/business-error';
import { loginApi } from '#/api/core/auth';

const stubs = vi.hoisted(() => ({ post: vi.fn(), notifyError: vi.fn() }));

vi.mock('#/api/request', () => ({
  anonymousClient: { post: stubs.post },
  authenticationClient: {},
  requestClient: {},
}));
vi.mock('#/api/error-feedback', () => ({ notifyError: stubs.notifyError }));

beforeEach(() => {
  vi.resetAllMocks();
  stubs.post.mockResolvedValue({ accessToken: 'login-token', userId: '1' });
});

describe('password login request', () => {
  it('omits an undefined new password', async () => {
    await expect(
      loginApi({
        username: 'imported',
        password: 'Initial123',
        newPassword: undefined,
      }),
    ).resolves.toEqual({ accessToken: 'login-token', userId: '1' });
    expect(stubs.post).toHaveBeenCalledWith(
      '/system/auth/login',
      {
        username: 'imported',
        password: 'Initial123',
        verification: undefined,
      },
      { withCredentials: true, errorMessageMode: 'form' },
    );
  });

  it('rejects an explicit empty new password without sending a request', async () => {
    await expect(
      loginApi({
        username: 'imported',
        password: 'Initial123',
        newPassword: '',
      }),
    ).rejects.toThrow(new TypeError('新密码必须是非空字符串'));
    expect(stubs.post).not.toHaveBeenCalled();
  });

  it('sends newPassword and the fresh verification without confirmation fields', async () => {
    const payload = {
      username: 'imported',
      password: 'Initial123',
      newPassword: 'Changed123',
      verification: 'fresh-proof',
      confirmPassword: 'Changed123',
    };
    await loginApi(payload);
    expect(stubs.post).toHaveBeenCalledWith(
      '/system/auth/login',
      {
        username: 'imported',
        password: 'Initial123',
        newPassword: 'Changed123',
        verification: 'fresh-proof',
      },
      { withCredentials: true, errorMessageMode: 'form' },
    );
  });

  it('rethrows the password change requirement without a generic notification', async () => {
    const error = new BusinessError(
      {
        code: AUTH_PASSWORD_CHANGE_REQUIRED,
        message: 'Change password',
        data: null,
        error: null,
      },
      {},
    );
    stubs.post.mockRejectedValueOnce(error);
    await expect(
      loginApi({ username: 'imported', password: 'Initial123' }),
    ).rejects.toBe(error);
    expect(stubs.notifyError).not.toHaveBeenCalled();
  });

  it.each([
    1_002_000_000, 1_002_000_019, 1_002_003_013, 1_002_003_014, 1_002_003_015,
    1_002_003_017, 1_002_003_018,
  ])('notifies and rethrows business error %s unchanged', async (code) => {
    const error = new BusinessError(
      { code, message: `Backend reason ${code}`, data: null, error: null },
      {},
    );
    stubs.post.mockRejectedValueOnce(error);
    await expect(
      loginApi({ username: 'imported', password: 'Initial123' }),
    ).rejects.toBe(error);
    expect(stubs.notifyError).toHaveBeenCalledExactlyOnceWith(error);
  });

  it('leaves transport error notifications to the request layer', async () => {
    const error = new Error('offline');
    stubs.post.mockRejectedValueOnce(error);
    await expect(
      loginApi({ username: 'imported', password: 'Initial123' }),
    ).rejects.toBe(error);
    expect(stubs.notifyError).not.toHaveBeenCalled();
  });
});
