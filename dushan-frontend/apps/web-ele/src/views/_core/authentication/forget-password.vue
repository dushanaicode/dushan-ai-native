<script lang="ts" setup>
import type { VbenFormSchema } from '@vben/common-ui';
import type { Recordable } from '@vben/types';

import type { AuthApi } from '#/api/core/auth';

import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { AuthenticationForgetPassword, z } from '@vben/common-ui';
import { LOGIN_PATH } from '@vben/constants';
import { $t } from '@vben/locales';

import { ElMessage } from 'element-plus';

import { resetPasswordApi, sendRecoveryCodeApi } from '#/api/core/auth';
import { isCancellationError, readErrorMessage } from '#/api/error-feedback';
import { UnifiedCaptcha } from '#/components';
import { createCaptchaPorts } from '#/services/captcha/ports';
import {
  checkPasswordLength,
  loadPasswordPolicy,
  passwordLengthMessage,
} from '#/services/password-policy';

defineOptions({ name: 'ForgetPassword' });
const router = useRouter();
const formRef = ref<InstanceType<typeof AuthenticationForgetPassword>>();
const captchaRef = ref<InstanceType<typeof UnifiedCaptcha>>();
const captchaPorts = createCaptchaPorts();
const channel = ref<'email' | 'sms'>('sms');
const codeLength = ref(4);
const sending = ref(false);
const loading = ref(false);
const busy = computed(() => sending.value || loading.value);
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

function target(values: Recordable<any>): AuthApi.RecoveryTarget {
  return channel.value === 'sms'
    ? { channel: 'sms', mobile: values.mobile }
    : { channel: 'email', email: values.email };
}

async function sendCode() {
  const view = formRef.value;
  const captcha = captchaRef.value;
  if (busy.value || !view || !captcha)
    throw new Error($t('recovery.unavailable'));
  sending.value = true;
  try {
    const form = view.getFormApi();
    const fields = ['channel', channel.value === 'sms' ? 'mobile' : 'email'];
    for (const field of fields) {
      await form.validateField(field);
      if (!(await form.isFieldValid(field)))
        throw new Error($t('recovery.checkFields'));
    }
    const values = await form.getValues();
    const data = target(values);
    const proof = await captcha.verify();
    codeLength.value = await sendRecoveryCodeApi({
      ...data,
      verification: proof?.verification,
    });
    form.setFieldValue('code', '');
    ElMessage.success($t('recovery.sent'));
  } finally {
    sending.value = false;
  }
}

const formSchema = computed((): VbenFormSchema[] => [
  {
    component: 'VbenSelect',
    componentProps: {
      // 只重建缓存了选项文字的选择框，保留表单中已输入的内容。
      key: $t('recovery.channel'),
      disabled: busy.value,
      options: [
        { label: $t('recovery.sms'), value: 'sms' },
        { label: $t('recovery.email'), value: 'email' },
      ],
    },
    dependencies: {
      triggerFields: ['channel'],
      resolve({ actions, values }) {
        if (
          (values.channel === 'sms' || values.channel === 'email') &&
          values.channel !== channel.value
        ) {
          channel.value = values.channel;
          codeLength.value = values.channel === 'sms' ? 4 : 6;
          actions.setFieldValue('code', '');
        }
        return {};
      },
    },
    fieldName: 'channel',
    label: $t('recovery.channel'),
    rules: z.enum(['sms', 'email']).default('sms'),
  },
  channel.value === 'sms'
    ? {
        component: 'VbenInput',
        fieldName: 'mobile',
        label: $t('authentication.mobile'),
        componentProps: {
          disabled: busy.value,
          autocomplete: 'tel',
          placeholder: $t('recovery.mobileTip'),
        },
        rules: z
          .string({ message: $t('recovery.required') })
          .regex(/^1[3-9]\d{9}$/, {
            message: $t('authentication.mobileErrortip'),
          }),
      }
    : {
        component: 'VbenInput',
        fieldName: 'email',
        label: $t('authentication.email'),
        componentProps: {
          disabled: busy.value,
          autocomplete: 'email',
          placeholder: $t('recovery.emailTip'),
        },
        rules: z
          .string({ message: $t('recovery.required') })
          .email($t('authentication.emailValidErrorTip')),
      },
  {
    component: 'VbenPinInput',
    fieldName: 'code',
    label: $t('authentication.code'),
    componentProps: {
      codeLength: codeLength.value,
      loading: sending.value,
      disabled: loading.value,
      createText: (countdown: number) =>
        countdown > 0
          ? $t('authentication.sendText', [countdown])
          : $t('authentication.sendCode'),
      handleSendCode: sendCode,
    },
    rules: z
      .string({ message: $t('recovery.required') })
      .length(codeLength.value, {
        message: $t('authentication.codeTip', [codeLength.value]),
      }),
  },
  {
    component: 'VbenInputPassword',
    fieldName: 'password',
    label: $t('recovery.password'),
    componentProps: {
      autocomplete: 'new-password',
      placeholder: $t('recovery.password'),
      passwordStrength: true,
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
    fieldName: 'confirmPassword',
    label: $t('authentication.confirmPassword'),
    componentProps: {
      autocomplete: 'new-password',
      placeholder: $t('authentication.confirmPassword'),
    },
    dependencies: {
      triggerFields: ['password'],
      resolve({ values }) {
        return {
          rules: z
            .string({ message: $t('recovery.required') })
            .min(1, $t('recovery.empty'))
            .refine((value) => value === values.password, {
              message: $t('authentication.confirmPasswordTip'),
            }),
        };
      },
    },
  },
]);

async function handleSubmit(values: Recordable<any>) {
  if (busy.value) return;
  const data = {
    ...target(values),
    code: values.code,
    password: values.password,
  };
  loading.value = true;
  try {
    await resetPasswordApi(data);
    ElMessage.success($t('recovery.success'));
    await router.replace(LOGIN_PATH);
  } finally {
    loading.value = false;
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
        :disabled="passwordPolicyLoading || busy"
        @click="loadPolicy"
      >
        {{ $t('qrLogin.retry') }}
      </button>
    </p>
    <AuthenticationForgetPassword
      ref="formRef"
      :form-schema="formSchema"
      :loading="loading"
      :sub-title="$t('recovery.subtitle')"
      :submit-button-text="$t('recovery.submit')"
      @submit="handleSubmit"
    />
    <UnifiedCaptcha
      ref="captchaRef"
      :ports="captchaPorts"
      purpose="password_reset"
      mode="dialog"
    />
  </div>
</template>
