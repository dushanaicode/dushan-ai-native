<script lang="ts" setup>
import type { VbenFormSchema } from '@vben/common-ui';
import type { Recordable } from '@vben/types';

import type { AuthApi } from '#/api/core/auth';

import { computed, h, onBeforeUnmount, onMounted, ref } from 'vue';

import { AuthenticationRegister, z } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElMessage } from 'element-plus';

import { isRegistrationEnabled } from '#/api/core/auth';
import {
  isCancellationError,
  notifyError,
  readErrorMessage,
} from '#/api/error-feedback';
import { UnifiedCaptcha } from '#/components';
import { createCaptchaPorts } from '#/services/captcha/ports';
import {
  checkPasswordLength,
  loadPasswordPolicy,
  passwordLengthMessage,
} from '#/services/password-policy';
import { SessionChangedError } from '#/services/session/coordinator';
import { getSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store';

defineOptions({ name: 'Register' });

const authStore = useAuthStore();
const captchaRef = ref<InstanceType<typeof UnifiedCaptcha>>();
const captchaPorts = createCaptchaPorts();
const submitting = ref(false);
const passwordPolicy = ref<AuthApi.PasswordPolicyRespVO>();
const passwordPolicyFailed = ref(false);
const passwordPolicyLoading = ref(false);
const passwordPolicyError = ref('');
let policyAttempt = 0;

async function loadPolicy() {
  const attempt = ++policyAttempt;
  passwordPolicyLoading.value = true;
  passwordPolicyFailed.value = false;
  passwordPolicyError.value = '';
  try {
    const loaded = await loadPasswordPolicy();
    if (attempt !== policyAttempt) return;
    passwordPolicy.value = loaded;
  } catch (error) {
    if (attempt !== policyAttempt || isCancellationError(error)) return;
    passwordPolicyFailed.value = true;
    const fallback = $t('ui.actionMessage.operationFailed');
    const message = readErrorMessage(error, fallback);
    passwordPolicyError.value = message.length > 0 ? message : fallback;
  } finally {
    if (attempt === policyAttempt) passwordPolicyLoading.value = false;
  }
}

onMounted(loadPolicy);
onBeforeUnmount(() => {
  policyAttempt += 1;
});

const formSchema = computed((): VbenFormSchema[] => {
  return [
    {
      component: 'VbenInput',
      componentProps: {
        placeholder: $t('authentication.usernameTip'),
      },
      fieldName: 'username',
      label: $t('authentication.username'),
      rules: z.string().regex(/^[a-zA-Z0-9]{4,30}$/, {
        message: $t('registration.usernameRule'),
      }),
    },
    {
      component: 'VbenInput',
      componentProps: { placeholder: $t('registration.nicknameTip') },
      fieldName: 'nickname',
      label: $t('registration.nickname'),
      rules: z
        .string()
        .min(1, { message: $t('registration.nicknameTip') })
        .max(30, { message: $t('registration.nicknameTip') }),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        passwordStrength: true,
        placeholder: $t('authentication.password'),
      },
      fieldName: 'password',
      label: $t('authentication.password'),
      renderComponentContent() {
        return {
          strengthText: () => $t('authentication.passwordStrength'),
        };
      },
      rules: z
        .string({ message: $t('authentication.passwordTip') })
        .min(1, $t('authentication.passwordTip'))
        .superRefine((value, ctx) => {
          const policy = passwordPolicy.value;
          if (!value || !policy) return;
          const issue = checkPasswordLength(value, policy);
          if (issue)
            ctx.addIssue({
              code: 'custom',
              message: passwordLengthMessage(issue, policy),
            });
        }),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.confirmPassword'),
      },
      dependencies: {
        resolve({ values }) {
          const { password } = values;
          return {
            rules: z
              .string({ message: $t('authentication.passwordTip') })
              .min(1, { message: $t('authentication.passwordTip') })
              .refine((value) => value === password, {
                message: $t('authentication.confirmPasswordTip'),
              }),
          };
        },
        triggerFields: ['password'],
      },
      fieldName: 'confirmPassword',
      label: $t('authentication.confirmPassword'),
    },
    {
      component: 'VbenCheckbox',
      fieldName: 'agreePolicy',
      renderComponentContent: () => ({
        default: () =>
          h('span', [
            $t('authentication.agree'),
            h(
              'a',
              {
                class: 'vben-link ml-1 ',
                href: '',
              },
              `${$t('authentication.privacyPolicy')} & ${$t('authentication.terms')}`,
            ),
          ]),
      }),
      rules: z.boolean().refine((value) => !!value, {
        message: $t('authentication.agreeTip'),
      }),
    },
  ];
});

async function handleSubmit(values: Recordable<any>) {
  if (submitting.value) return;
  const captcha = captchaRef.value;
  if (!captcha) {
    ElMessage.error($t('utils.captcha.failed'));
    return;
  }
  const owner = getSession().capture();
  const credentials = {
    username: values.username,
    nickname: values.nickname,
    password: values.password,
  };
  submitting.value = true;
  try {
    if (!(await isRegistrationEnabled())) {
      ElMessage.error($t('registration.disabled'));
      return;
    }
    if (getSession().capture().generation !== owner.generation) {
      return;
    }
    let proof;
    try {
      proof = await captcha.verify();
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) {
        notifyError(error, $t('utils.captcha.failed'));
      }
      return;
    }
    if (getSession().capture().generation !== owner.generation) {
      return;
    }
    await authStore.authRegister(
      {
        ...credentials,
        verification: proof?.verification,
      },
      owner,
    );
  } catch (error) {
    if (error instanceof SessionChangedError) return;
    throw error;
  } finally {
    submitting.value = false;
  }
}
</script>

<template>
  <div>
    <p
      v-if="passwordPolicyFailed"
      role="alert"
      class="text-destructive mb-3 text-sm"
    >
      {{ passwordPolicyError }}
      <button
        type="button"
        class="ml-2 underline"
        :disabled="passwordPolicyLoading || submitting"
        @click="loadPolicy"
      >
        {{ $t('qrLogin.retry') }}
      </button>
    </p>
    <AuthenticationRegister
      :form-schema="formSchema"
      :loading="submitting"
      @submit="handleSubmit"
    />
    <UnifiedCaptcha
      ref="captchaRef"
      :ports="captchaPorts"
      purpose="register"
      mode="dialog"
    />
  </div>
</template>
