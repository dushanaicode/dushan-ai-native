import type { AuthApi } from '#/api/core/auth';

import { $t } from '@vben/locales';

import { getPasswordPolicy } from '#/api/core/auth';

let pending: Promise<AuthApi.PasswordPolicyRespVO> | undefined;

export function loadPasswordPolicy(): Promise<AuthApi.PasswordPolicyRespVO> {
  pending ??= getPasswordPolicy().catch((error: unknown) => {
    pending = undefined;
    throw error;
  });
  return pending;
}

export function checkPasswordLength(
  value: string,
  policy: AuthApi.PasswordPolicyRespVO,
): 'tooLong' | 'tooShort' | undefined {
  if (new TextEncoder().encode(value).length > policy.maxBytes)
    return 'tooLong';
  if ([...value].length < policy.minLength) return 'tooShort';
}

export function passwordLengthMessage(
  issue: 'tooLong' | 'tooShort',
  policy: AuthApi.PasswordPolicyRespVO,
): string {
  return $t(`authentication.passwordPolicy.${issue}`, [
    issue === 'tooShort' ? policy.minLength : policy.maxBytes,
  ]);
}
