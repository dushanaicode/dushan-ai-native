<script setup lang="ts">
import type { VbenFormSchema } from '@vben/common-ui';
import type { Recordable } from '@vben/types';

import type { SocialOAuthContext } from './social-oauth';

import type { SessionSnapshot } from '#/services/session/coordinator';

import { computed, onMounted, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';

import { AuthenticationLogin, z } from '@vben/common-ui';
import { LOGIN_PATH } from '@vben/constants';
import { $t } from '@vben/locales';
import { useUserStore } from '@vben/stores';

import { BusinessError } from '#/api/business-error';
import { readErrorMessage } from '#/api/error-feedback';
import { bindSocialUser } from '#/api/system/social/user';
import { UnifiedCaptcha } from '#/components';
import { createCaptchaPorts } from '#/services/captcha/ports';
import { SessionChangedError } from '#/services/session/coordinator';
import { getSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store';

import {
  beginSocialOAuth,
  consumeSocialContext,
  socialCallbackCode,
} from './social-oauth';

defineOptions({ name: 'SocialLogin' });
const route = useRoute();
const router = useRouter();
const auth = useAuthStore();
const users = useUserStore();
const captcha = ref<InstanceType<typeof UnifiedCaptcha>>();
const ports = createCaptchaPorts();
const context = ref<SocialOAuthContext>();
const bindingSession = ref<SessionSnapshot>();
const processing = ref(true);
const failed = ref(false);
const needsBinding = ref(false);
const busy = ref(false);
const failure = ref('');
const formSchema = computed((): VbenFormSchema[] => [
  {
    component: 'VbenInput',
    fieldName: 'username',
    label: $t('authentication.username'),
    componentProps: { placeholder: $t('authentication.usernameTip') },
    rules: z.string().min(1, $t('authentication.usernameTip')),
  },
  {
    component: 'VbenInputPassword',
    fieldName: 'password',
    label: $t('authentication.password'),
    componentProps: { placeholder: $t('authentication.password') },
    rules: z.string().min(1, $t('authentication.passwordTip')),
  },
]);

function showFailure(error: unknown, fallback = $t('socialLogin.failed')) {
  failed.value = true;
  if (error instanceof SessionChangedError) {
    failure.value = $t('socialLogin.sessionChanged');
    return;
  }
  const message = readErrorMessage(error, fallback);
  failure.value = message.length > 0 ? message : fallback;
}

async function finish(expected?: SessionSnapshot) {
  const oauthContext = context.value;
  const current =
    expected === undefined
      ? getSession().capture()
      : getSession().assertCurrent(expected);
  if (!oauthContext || !current.token) throw new SessionChangedError();
  const user = users.userInfo;
  if (!user?.userId || user.userId !== current.userId)
    throw new SessionChangedError();
  await router.replace(oauthContext.returnPath || user.homePath);
}

onMounted(async () => {
  try {
    const state = z.string().min(1).parse(route.query.state);
    context.value = consumeSocialContext(state);
    if (route.query.error !== undefined) {
      failed.value = true;
      failure.value = $t('socialLogin.denied');
      return;
    }
    const data = {
      type: context.value.type,
      state,
      code: socialCallbackCode(context.value.codeParameter, route.query),
    };
    if (context.value.bindingAccountId) {
      const session = getSession().capture();
      if (
        !session.token ||
        session.generation !== context.value.sessionGeneration ||
        session.userId !== context.value.bindingAccountId
      )
        throw new SessionChangedError();
      const user = await auth.fetchUserInfo();
      getSession().assertCurrent(session);
      if (user.userId !== context.value.bindingAccountId)
        throw new SessionChangedError();
      await bindSocialUser(data, session);
      getSession().assertCurrent(session);
      await finish(session);
    } else {
      const expected = getSession().capture();
      if (expected.generation !== context.value.sessionGeneration)
        throw new SessionChangedError();
      await auth.authSocialLogin(data, finish, expected);
    }
  } catch (error) {
    if (error instanceof BusinessError && error.code === 1_002_000_005) {
      bindingSession.value = getSession().capture();
      needsBinding.value = true;
    } else {
      showFailure(error);
    }
  } finally {
    processing.value = false;
  }
});

async function bindAccount(values: Recordable<any>) {
  const oauthContext = context.value;
  const expectedSession = bindingSession.value;
  const challenge = captcha.value;
  if (busy.value) return;
  if (!oauthContext || !expectedSession) {
    failed.value = true;
    failure.value = $t('socialLogin.sessionChanged');
    return;
  }
  if (!challenge) {
    failed.value = true;
    failure.value = $t('utils.captcha.failed');
    return;
  }
  busy.value = true;
  failed.value = false;
  failure.value = '';
  const credentials = { username: values.username, password: values.password };
  try {
    getSession().assertCurrent(expectedSession);
    let proof;
    try {
      proof = await challenge.verify();
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') {
        return;
      }
      showFailure(error, $t('utils.captcha.failed'));
      return;
    }
    getSession().assertCurrent(expectedSession);
    await auth.authLogin(
      { ...credentials, verification: proof?.verification },
      async () => {
        // 原授权码已经消费；验证本站账号后重新授权，用新码绑定刚建立的会话。
        const boundSession = getSession().capture();
        if (!boundSession.token || !boundSession.userId)
          throw new SessionChangedError();
        const user = users.userInfo;
        if (!user?.userId || user.userId !== boundSession.userId)
          throw new SessionChangedError();
        await beginSocialOAuth(
          {
            type: oauthContext.type,
            codeParameter: oauthContext.codeParameter,
            returnPath: oauthContext.returnPath,
            bindingAccountId: user.userId,
          },
          boundSession,
        );
      },
      expectedSession,
    );
  } catch (error) {
    if (
      !(error instanceof SessionChangedError) &&
      getSession().capture().token === null
    ) {
      bindingSession.value = getSession().capture();
    }
    showFailure(error);
  } finally {
    busy.value = false;
  }
}
</script>

<template>
  <div>
    <AuthenticationLogin
      v-if="needsBinding"
      :form-schema="formSchema"
      :loading="busy"
      :title="$t('socialLogin.bindTitle')"
      :sub-title="$t('socialLogin.bindDescription')"
      :submit-button-text="$t('socialLogin.bindAction')"
      :show-code-login="false"
      :show-forget-password="false"
      :show-qrcode-login="false"
      :show-register="false"
      :show-third-party-login="false"
      :show-remember-me="false"
      @submit="bindAccount"
    />
    <p v-else-if="processing" role="status" class="py-10 text-center">
      {{ $t('socialLogin.processing') }}
    </p>
    <p v-if="failed" role="alert" class="my-4 text-sm text-destructive">
      {{ failure }}
    </p>
    <button
      v-if="failed || needsBinding"
      type="button"
      class="mt-4 w-full underline"
      @click="router.replace(LOGIN_PATH)"
    >
      {{ $t('authentication.goToLogin') }}
    </button>
    <UnifiedCaptcha
      ref="captcha"
      :ports="ports"
      purpose="login"
      mode="dialog"
    />
  </div>
</template>
