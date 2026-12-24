import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { getPasswordPolicy } from '#/api/core/auth';

const stubs = vi.hoisted(() => ({
  get: vi.fn(),
  translate: vi.fn((key: string, values: number[]) => `${key}: ${values[0]}`),
}));

vi.mock('#/api/request', () => ({
  anonymousClient: { get: stubs.get },
  authenticationClient: {},
  requestClient: {},
}));
vi.mock('@vben/locales', () => ({ $t: stubs.translate }));
vi.mock('#/locales', () => ({ $t: stubs.translate }));

beforeEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
  stubs.get.mockResolvedValue({ minLength: 8, maxBytes: 72 });
});

describe('anonymous password policy contract', () => {
  it('reads the policy with cookies and leaves error notifications to the request layer', async () => {
    stubs.get.mockResolvedValueOnce({ minLength: 12, maxBytes: 72 });
    await expect(getPasswordPolicy()).resolves.toEqual({
      minLength: 12,
      maxBytes: 72,
    });
    expect(stubs.get).toHaveBeenCalledExactlyOnceWith(
      '/system/auth/password-policy',
      { withCredentials: true },
    );
  });

  it.each([
    {},
    { minLength: 0, maxBytes: 72 },
    { minLength: 8.5, maxBytes: 72 },
    { minLength: '8', maxBytes: 72 },
    { minLength: 8, maxBytes: -1 },
    { minLength: 8, maxBytes: 72.5 },
  ])(
    'rejects malformed policy %j without substituting defaults',
    async (policy) => {
      stubs.get.mockResolvedValueOnce(policy);
      await expect(getPasswordPolicy()).rejects.toThrow();
    },
  );
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, reject, resolve };
}

describe('shared password policy', () => {
  it('shares the same promise during and after a successful request', async () => {
    const response = deferred<{
      maxBytes: number;
      minLength: number;
    }>();
    stubs.get.mockReturnValueOnce(response.promise);
    const { loadPasswordPolicy } = await import('#/services/password-policy');
    const first = loadPasswordPolicy();
    expect(loadPasswordPolicy()).toBe(first);
    expect(stubs.get).toHaveBeenCalledOnce();
    response.resolve({ minLength: 12, maxBytes: 64 });
    await expect(first).resolves.toEqual({ minLength: 12, maxBytes: 64 });
    expect(loadPasswordPolicy()).toBe(first);
    expect(stubs.get).toHaveBeenCalledOnce();
  });

  it('rethrows the original failure, clears the promise and retries without defaults', async () => {
    const error = new Error('offline');
    stubs.get.mockRejectedValueOnce(error);
    const { loadPasswordPolicy } = await import('#/services/password-policy');
    const first = loadPasswordPolicy();
    expect(loadPasswordPolicy()).toBe(first);
    await expect(first).rejects.toBe(error);
    stubs.get.mockResolvedValueOnce({ minLength: 12, maxBytes: 60 });
    const retry = loadPasswordPolicy();
    expect(retry).not.toBe(first);
    await expect(retry).resolves.toEqual({ minLength: 12, maxBytes: 60 });
    expect(stubs.get).toHaveBeenCalledTimes(2);
  });

  it.each([
    [8, 72, 'a'.repeat(7), 'tooShort'],
    [8, 72, 'a'.repeat(8), undefined],
    [8, 72, '😀'.repeat(4), 'tooShort'],
    [8, 72, '😀'.repeat(8), undefined],
    [8, 72, 'a'.repeat(72), undefined],
    [8, 72, 'a'.repeat(73), 'tooLong'],
    [8, 72, '汉'.repeat(24), undefined],
    [8, 72, '汉'.repeat(25), 'tooLong'],
    [12, 72, 'a'.repeat(11), 'tooShort'],
    [12, 72, 'a'.repeat(12), undefined],
    [8, 60, '汉'.repeat(21), 'tooLong'],
    [8, 72, '😀'.repeat(19), 'tooLong'],
  ])(
    'uses minLength=%s and maxBytes=%s for %s',
    async (minLength, maxBytes, value, issue) => {
      const { checkPasswordLength } =
        await import('#/services/password-policy');
      expect(checkPasswordLength(value, { minLength, maxBytes })).toBe(issue);
    },
  );

  it.each([
    ['tooShort', 12],
    ['tooLong', 72],
  ] as const)(
    'interpolates %s with the current policy value',
    async (issue, limit) => {
      const { passwordLengthMessage } =
        await import('#/services/password-policy');
      expect(
        passwordLengthMessage(issue, { minLength: 12, maxBytes: 72 }),
      ).toBe(`authentication.passwordPolicy.${issue}: ${limit}`);
      expect(stubs.translate).toHaveBeenLastCalledWith(
        `authentication.passwordPolicy.${issue}`,
        [limit],
      );
    },
  );
});

describe.each(['zh-CN', 'en-US'])('%s password translations', (locale) => {
  const load = (file: string) =>
    JSON.parse(
      readFileSync(
        resolve(
          dirname(fileURLToPath(import.meta.url)),
          `../../dushan-frontend/apps/web-ele/src/locales/langs/${locale}/${file}.json`,
        ),
        'utf8',
      ),
    );

  it('provides both parameterized length messages and every password form label', () => {
    const messages = load('authentication');
    expect(Object.keys(messages.passwordPolicy).toSorted()).toEqual([
      'tooLong',
      'tooShort',
    ]);
    for (const message of Object.values(messages.passwordPolicy))
      expect(message).toContain('{0}');
    expect(Object.keys(messages.changePassword).toSorted()).toEqual([
      'confirmPassword',
      'confirmPasswordTip',
      'mismatch',
      'newPassword',
      'newPasswordTip',
      'oldPassword',
      'oldPasswordTip',
      'sameAsOld',
      'submit',
      'successRelogin',
      'userPassword',
      'userPasswordTip',
    ]);
    expect(messages.forceChangePassword).toBeTruthy();
    expect(messages.forceChangePassword).not.toHaveProperty('tooShort');
    expect(messages.forceChangePassword).not.toHaveProperty('tooLong');
  });

  it.each(['authentication', 'recovery', 'registration'])(
    'removes fixed password ranges and obsolete keys from %s',
    (file) => {
      const messages = load(file);
      expect(JSON.stringify(messages)).not.toMatch(/8[–-]72/);
      expect(messages).not.toHaveProperty('passwordRule');
    },
  );
});
