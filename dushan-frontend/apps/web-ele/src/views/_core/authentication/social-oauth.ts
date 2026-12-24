import type { SessionSnapshot } from '#/services/session/coordinator';

import { z } from '@vben/common-ui';

import { socialAuthRedirectApi } from '#/api/core/auth';
import { SessionChangedError } from '#/services/session/coordinator';
import { getSession } from '#/services/session/runtime';

import { readRedirect } from '../../../router/session-access';

const requestSchema = z
  .object({
    type: z.number().int().positive(),
    codeParameter: z.string().regex(/^[a-zA-Z][a-zA-Z0-9_]*$/),
    returnPath: z.string(),
    bindingAccountId: z.string().min(1).optional(),
  })
  .strict();
const contextSchema = requestSchema
  .extend({
    sessionGeneration: z.string().min(1),
  })
  .strict();
export type SocialOAuthRequest = z.infer<typeof requestSchema>;
export type SocialOAuthContext = z.infer<typeof contextSchema>;
const contextKey = 'dushan:social-oauth:';

export function socialCallbackUri() {
  return new URL(
    `${import.meta.env.BASE_URL}auth/social-login`,
    location.origin,
  ).href;
}

export function rewriteSocialCallbackForHash() {
  const base = import.meta.env.BASE_URL;
  if (
    import.meta.env.VITE_ROUTER_HISTORY === 'hash' &&
    !location.hash &&
    location.pathname === `${base}auth/social-login`
  ) {
    history.replaceState(
      history.state,
      '',
      `${base}#/auth/social-login${location.search}`,
    );
  }
}

export async function beginSocialOAuth(
  request: SocialOAuthRequest,
  expected?: SessionSnapshot,
) {
  const session = getSession();
  const owner =
    expected === undefined
      ? session.capture()
      : session.assertCurrent(expected);
  const parsed = requestSchema.parse(request);
  if (
    parsed.bindingAccountId !== undefined &&
    (owner.token === null || owner.userId !== parsed.bindingAccountId)
  ) {
    throw new SessionChangedError();
  }
  const value: SocialOAuthContext = {
    ...parsed,
    sessionGeneration: owner.generation,
  };
  if (value.returnPath) {
    value.returnPath = readRedirect(value.returnPath, '');
  }
  const url = new URL(
    await socialAuthRedirectApi(value.type, socialCallbackUri()),
  );
  session.assertCurrent(owner);
  const state = url.searchParams.get('state');
  if (
    url.protocol !== 'https:' ||
    url.username ||
    url.password ||
    !state ||
    url.searchParams.getAll('state').length !== 1
  ) {
    throw new Error('Invalid OAuth authorization URL');
  }
  sessionStorage.setItem(`${contextKey}${state}`, JSON.stringify(value));
  window.location.assign(url.href);
}

export function consumeSocialContext(state: string): SocialOAuthContext {
  const key = `${contextKey}${state}`;
  const value = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  const context = contextSchema.parse(
    value === null ? null : JSON.parse(value),
  );
  if (context.returnPath) {
    context.returnPath = readRedirect(context.returnPath, '');
  }
  return context;
}

export function socialCallbackCode(
  codeParameter: string,
  query: Record<string, unknown>,
): string {
  const code = query[codeParameter];
  return z.string().min(1).parse(code);
}
