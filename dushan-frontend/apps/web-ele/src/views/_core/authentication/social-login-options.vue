<script setup lang="ts">
import type { AuthApi } from '#/api/core/auth';

import { computed, ref, watch } from 'vue';
import { useRoute } from 'vue-router';

import { SvgDingDingIcon, SvgWeChatIcon } from '@vben/icons';
import { $t } from '@vben/locales';

import { getSocialProvidersApi } from '#/api/core/auth';
import { isCancellationError, readErrorMessage } from '#/api/error-feedback';
import { readRedirect } from '#/router/session-access';
import { getSession } from '#/services/session/runtime';

import { beginSocialOAuth } from './social-oauth';

const props = defineProps<{
  disabled: boolean;
}>();
const route = useRoute();
const providers = ref<AuthApi.SocialProvider[]>([]);
const loadFailed = ref(false);
const actionFailed = ref(false);
const errorMessage = ref('');
const starting = ref(false);
const revision = ref(0);
const ready = computed(
  () =>
    import.meta.env.VITE_APP_SOCIAL_LOGIN_ENABLE === 'true' && !props.disabled,
);
const hasFailure = computed(() => loadFailed.value || actionFailed.value);

function readReturnPath(): string {
  const redirect = route.query.redirect;
  if (redirect === undefined) return '';
  if (redirect === null) {
    throw new TypeError('跳转地址必须是字符串');
  }
  return readRedirect(redirect, '');
}

function resolveFailureMessage(error: unknown): string {
  const fallback = $t('socialLogin.loadFailed');
  const message = readErrorMessage(error, fallback);
  return message.length > 0 ? message : fallback;
}

watch(
  [ready, revision],
  async (_, __, onCleanup) => {
    let active = true;
    onCleanup(() => {
      active = false;
    });
    providers.value = [];
    loadFailed.value = false;
    actionFailed.value = false;
    errorMessage.value = '';
    if (!ready.value) return;
    try {
      const result = await getSocialProvidersApi();
      if (active) providers.value = result;
    } catch (error) {
      if (!active || isCancellationError(error)) return;
      loadFailed.value = true;
      errorMessage.value = resolveFailureMessage(error);
    }
  },
  { immediate: true, flush: 'post' },
);

async function start(provider: AuthApi.SocialProvider) {
  if (!ready.value || starting.value) return;
  const owner = getSession().capture();
  starting.value = true;
  actionFailed.value = false;
  errorMessage.value = '';
  try {
    await beginSocialOAuth(
      {
        type: provider.type,
        codeParameter: provider.codeParameter,
        returnPath: readReturnPath(),
      },
      owner,
    );
  } catch (error) {
    starting.value = false;
    if (isCancellationError(error)) return;
    actionFailed.value = true;
    errorMessage.value = resolveFailureMessage(error);
  }
}
</script>

<template>
  <div v-if="providers.length > 0 || hasFailure" class="mt-4">
    <div class="flex items-center gap-4 text-xs text-muted-foreground">
      <span class="flex-1 border-b border-input"></span>
      {{ $t('authentication.thirdPartyLogin') }}
      <span class="flex-1 border-b border-input"></span>
    </div>
    <div class="mt-4 flex flex-wrap justify-center gap-4">
      <button
        v-for="provider in providers"
        :key="provider.type"
        type="button"
        :title="provider.name"
        :aria-label="provider.name"
        :disabled="starting || !ready"
        class="flex items-center gap-1 rounded px-2 py-1 hover:bg-accent disabled:opacity-50"
        @click="start(provider)"
      >
        <SvgDingDingIcon
          v-if="provider.source.startsWith('DINGTALK')"
          class="size-6"
        />
        <SvgWeChatIcon
          v-else-if="provider.source.startsWith('WECHAT')"
          class="size-6"
        />
        <span class="text-sm">{{ provider.name }}</span>
      </button>
    </div>
    <p v-if="hasFailure" role="alert" class="mt-2 text-sm text-destructive">
      {{ errorMessage }}
      <button type="button" class="ml-2 underline" @click="revision++">
        {{ $t('socialLogin.retry') }}
      </button>
    </p>
  </div>
</template>
