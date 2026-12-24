<script lang="ts" setup>
import type { VbenFormSchema } from '@vben/common-ui';
import type { Recordable } from '@vben/types';

import type { AuthApi } from '#/api/core/auth';
import type { SessionSnapshot } from '#/services/session/coordinator';

import {
  computed,
  onActivated,
  onBeforeUnmount,
  onDeactivated,
  ref,
} from 'vue';

import { AuthenticationLogin, z } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus';

import {
  AUTH_PASSWORD_CHANGE_REQUIRED,
  BusinessError,
} from '#/api/business-error';
import { isRegistrationEnabled } from '#/api/core/auth';
import { isQrLoginEnabled } from '#/api/core/qr-login';
import {
  isCancellationError,
  notifyError,
  readErrorMessage,
} from '#/api/error-feedback';
import { UnifiedCaptcha as UnifiedCaptchaComponent } from '#/components';
import { createCaptchaPorts } from '#/services/captcha/ports';
import {
  checkPasswordLength,
  loadPasswordPolicy,
  passwordLengthMessage,
} from '#/services/password-policy';
import { isMobileWeb } from '#/services/qr-login';
import { SessionChangedError } from '#/services/session/coordinator';
import { getSession } from '#/services/session/runtime';
import { useAuthStore } from '#/store';

import SocialLoginOptions from './social-login-options.vue';

defineOptions({ name: 'Login' });

const authStore = useAuthStore();
const loginRef = ref<InstanceType<typeof AuthenticationLogin>>();
const captchaRef = ref<InstanceType<typeof UnifiedCaptchaComponent>>();
const captchaPorts = createCaptchaPorts();
const showRegister = ref(false);
const qrLoginState = ref<'checking' | 'disabled' | 'enabled' | 'failed'>(
  'disabled',
);
const qrLoginError = ref('');
const showQrLogin = computed(() => qrLoginState.value === 'enabled');
const passwordChangeVisible = ref(false);
const pendingCredentials = ref({ username: '', password: '' });
const pendingSession = ref<SessionSnapshot>();
const newPassword = ref('');
const confirmPassword = ref('');
const passwordChangeError = ref('');
const passwordPolicy = ref<AuthApi.PasswordPolicyRespVO>();
const passwordPolicyFailed = ref(false);
const passwordPolicyLoading = ref(false);
const passwordPolicyError = ref('');
// 人机验证发生在 store 登录之前，也需要阻止重复提交。
const submitting = ref(false);
const loginBusy = computed(() => submitting.value || authStore.loginLoading);
let loginAttempt = 0;
let qrCapabilityAttempt = 0;
let policyAttempt = 0;

function closePasswordDialog() {
  const shouldResetForm = passwordChangeVisible.value;
  loginAttempt += 1;
  policyAttempt += 1;
  passwordChangeVisible.value = false;
  pendingCredentials.value = { username: '', password: '' };
  pendingSession.value = undefined;
  newPassword.value = '';
  confirmPassword.value = '';
  passwordChangeError.value = '';
  passwordPolicy.value = undefined;
  passwordPolicyFailed.value = false;
  passwordPolicyLoading.value = false;
  passwordPolicyError.value = '';
  if (shouldResetForm) {
    loginRef.value?.getFormApi().setValues({ username: '', password: '' });
  }
}

function leaveLoginPage() {
  qrCapabilityAttempt += 1;
  closePasswordDialog();
}

onDeactivated(leaveLoginPage);
onBeforeUnmount(leaveLoginPage);

async function loadQrLoginAvailability() {
  const attempt = ++qrCapabilityAttempt;
  qrLoginError.value = '';
  if (isMobileWeb()) {
    qrLoginState.value = 'disabled';
    return;
  }
  qrLoginState.value = 'checking';
  try {
    const enabled = await isQrLoginEnabled();
    if (attempt !== qrCapabilityAttempt) return;
    qrLoginState.value = enabled ? 'enabled' : 'disabled';
  } catch (error) {
    if (attempt !== qrCapabilityAttempt) return;
    qrLoginState.value = 'failed';
    const fallback = $t('ui.actionMessage.operationFailed');
    const message = readErrorMessage(error, fallback);
    qrLoginError.value = message.length > 0 ? message : fallback;
  }
}

async function refreshPasswordPolicy(): Promise<
  AuthApi.PasswordPolicyRespVO | undefined
> {
  const attempt = ++policyAttempt;
  passwordPolicyLoading.value = true;
  passwordPolicyFailed.value = false;
  passwordPolicyError.value = '';
  try {
    const loaded = await loadPasswordPolicy();
    if (attempt !== policyAttempt) return undefined;
    passwordPolicy.value = loaded;
    return loaded;
  } catch (error) {
    if (attempt !== policyAttempt) return undefined;
    if (!isCancellationError(error)) {
      passwordPolicyFailed.value = true;
      const fallback = $t('ui.actionMessage.operationFailed');
      const message = readErrorMessage(error, fallback);
      passwordPolicyError.value = message.length > 0 ? message : fallback;
    }
    return undefined;
  } finally {
    if (attempt === policyAttempt) passwordPolicyLoading.value = false;
  }
}

onActivated(async () => {
  showRegister.value = false;
  showRegister.value = await isRegistrationEnabled();
  await loadQrLoginAvailability();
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
      rules: z.string().min(1, { message: $t('authentication.usernameTip') }),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.password'),
      },
      fieldName: 'password',
      label: $t('authentication.password'),
      rules: z.string().min(1, { message: $t('authentication.passwordTip') }),
    },
  ];
});

/**
 * 提交前先完成人机验证：后端验证码关闭时 acquire 立即返回 null，
 * 开启时弹出对话框，通过后将 verification 凭证随登录参数提交。
 */
async function handleSubmit(values: Recordable<any>) {
  if (passwordChangeVisible.value) return;
  const owner = getSession().capture();
  await submitLogin(
    { username: values.username, password: values.password },
    owner,
  );
}

async function submitLogin(
  credentials: {
    newPassword?: string;
    password: string;
    username: string;
  },
  owner: SessionSnapshot,
) {
  if (loginBusy.value) return;
  if (getSession().capture().generation !== owner.generation) {
    closePasswordDialog();
    return;
  }
  const captcha = captchaRef.value;
  if (!captcha) {
    const message = $t('utils.captcha.failed');
    if (passwordChangeVisible.value) {
      passwordChangeError.value = message;
    }
    ElMessage.error(message);
    return;
  }
  const attempt = loginAttempt;
  submitting.value = true;
  try {
    let verification;
    try {
      verification = await captcha.verify();
    } catch (error) {
      if (!(error instanceof DOMException && error.name === 'AbortError')) {
        const fallback = $t('utils.captcha.failed');
        notifyError(error, fallback);
        if (passwordChangeVisible.value) {
          const message = readErrorMessage(error, fallback);
          passwordChangeError.value = message.length > 0 ? message : fallback;
        }
      }
      return;
    }
    // 页面离开、状态清空或会话换代后，不能继续使用旧凭据，也不能恢复改密对话框。
    if (attempt !== loginAttempt) return;
    if (getSession().capture().generation !== owner.generation) {
      closePasswordDialog();
      return;
    }
    await authStore.authLogin(
      {
        ...credentials,
        verification: verification?.verification,
      },
      undefined,
      owner,
    );
    closePasswordDialog();
  } catch (error) {
    if (error instanceof SessionChangedError) {
      closePasswordDialog();
      return;
    }
    if (!(error instanceof BusinessError)) throw error;
    if (
      error.code === AUTH_PASSWORD_CHANGE_REQUIRED &&
      attempt === loginAttempt
    ) {
      pendingCredentials.value = {
        username: credentials.username,
        password: credentials.password,
      };
      pendingSession.value = getSession().capture();
      passwordChangeVisible.value = true;
    } else if (passwordChangeVisible.value && attempt === loginAttempt) {
      pendingSession.value = getSession().capture();
    }
    // 其余业务错误已由 loginApi 提示，改密对话框保持打开以便重试。
  } finally {
    submitting.value = false;
  }
}

async function handlePasswordChange() {
  if (loginBusy.value || passwordPolicyLoading.value) return;
  const owner = pendingSession.value;
  if (!owner || getSession().capture().generation !== owner.generation) {
    closePasswordDialog();
    return;
  }
  const attempt = loginAttempt;
  const policy =
    passwordPolicy.value === undefined
      ? await refreshPasswordPolicy()
      : passwordPolicy.value;
  if (
    attempt !== loginAttempt ||
    loginBusy.value ||
    passwordPolicyLoading.value
  )
    return;
  if (getSession().capture().generation !== owner.generation) {
    closePasswordDialog();
    return;
  }
  const result = z
    .object({
      newPassword: z
        .string()
        .min(1, $t('authentication.forceChangePassword.newPasswordTip'))
        .superRefine((value, ctx) => {
          if (!value || !policy) return;
          const issue = checkPasswordLength(value, policy);
          if (issue)
            ctx.addIssue({
              code: 'custom',
              message: passwordLengthMessage(issue, policy),
            });
        })
        .refine(
          (value) => value !== pendingCredentials.value.password,
          $t('authentication.forceChangePassword.sameAsOld'),
        ),
      confirmPassword: z
        .string()
        .min(1, $t('authentication.forceChangePassword.confirmRequired')),
    })
    .refine((values) => values.newPassword === values.confirmPassword, {
      message: $t('authentication.forceChangePassword.mismatch'),
    })
    .safeParse({
      newPassword: newPassword.value,
      confirmPassword: confirmPassword.value,
    });
  if (!result.success) {
    const firstIssue = result.error.issues[0];
    if (!firstIssue || firstIssue.message.length === 0) {
      throw new TypeError('密码校验失败但未返回校验错误原因');
    }
    passwordChangeError.value = firstIssue.message;
    return;
  }
  passwordChangeError.value = '';
  await submitLogin(
    {
      ...pendingCredentials.value,
      newPassword: result.data.newPassword,
    },
    owner,
  );
}
</script>

<template>
  <div>
    <AuthenticationLogin
      ref="loginRef"
      :form-schema="formSchema"
      :loading="loginBusy"
      :show-register="showRegister"
      :show-qrcode-login="showQrLogin"
      @submit="handleSubmit"
    >
      <template #third-party-login>
        <p
          v-if="qrLoginState === 'failed'"
          role="alert"
          class="text-destructive mt-2 text-center text-sm"
        >
          {{ $t('qrLogin.title') }}: {{ qrLoginError }}
          <button
            type="button"
            class="ml-2 underline"
            :disabled="loginBusy"
            @click="loadQrLoginAvailability"
          >
            {{ $t('qrLogin.retry') }}
          </button>
        </p>
        <SocialLoginOptions :disabled="loginBusy" />
      </template>
    </AuthenticationLogin>
    <ElDialog
      v-if="passwordChangeVisible"
      :model-value="passwordChangeVisible"
      :title="$t('authentication.forceChangePassword.title')"
      :close-on-click-modal="!loginBusy"
      :close-on-press-escape="!loginBusy"
      :show-close="!loginBusy"
      width="480px"
      class="max-w-[calc(100vw-2rem)]"
      append-to-body
      @update:model-value="closePasswordDialog"
    >
      <p class="mb-4">
        {{ $t('authentication.forceChangePassword.description') }}
      </p>
      <p
        v-if="passwordPolicyFailed"
        role="alert"
        class="text-destructive mb-3 text-sm"
      >
        {{ passwordPolicyError }}
        <button
          type="button"
          class="ml-2 underline"
          :disabled="passwordPolicyLoading || loginBusy"
          @click="refreshPasswordPolicy"
        >
          {{ $t('qrLogin.retry') }}
        </button>
      </p>
      <form @submit.prevent="handlePasswordChange">
        <label for="login-new-password" class="mb-2 block">
          {{ $t('authentication.forceChangePassword.newPassword') }}
        </label>
        <ElInput
          id="login-new-password"
          v-model="newPassword"
          :placeholder="$t('authentication.forceChangePassword.newPasswordTip')"
          :disabled="loginBusy"
          type="password"
          autocomplete="new-password"
          aria-describedby="login-password-change-error"
          show-password
        />
        <label for="login-confirm-password" class="mb-2 mt-4 block">
          {{ $t('authentication.forceChangePassword.confirmPassword') }}
        </label>
        <ElInput
          id="login-confirm-password"
          v-model="confirmPassword"
          :placeholder="
            $t('authentication.forceChangePassword.confirmPasswordTip')
          "
          :disabled="loginBusy"
          type="password"
          autocomplete="new-password"
          aria-describedby="login-password-change-error"
          show-password
        />
        <p
          id="login-password-change-error"
          role="alert"
          class="text-destructive mt-2 text-sm"
        >
          {{ passwordChangeError }}
        </p>
        <div class="mt-6 flex justify-end">
          <ElButton :disabled="loginBusy" @click="closePasswordDialog">
            {{ $t('authentication.forceChangePassword.cancel') }}
          </ElButton>
          <ElButton
            type="primary"
            native-type="submit"
            :loading="loginBusy || passwordPolicyLoading"
            :disabled="loginBusy || passwordPolicyLoading"
          >
            {{ $t('authentication.forceChangePassword.confirm') }}
          </ElButton>
        </div>
      </form>
    </ElDialog>
    <UnifiedCaptchaComponent
      ref="captchaRef"
      :ports="captchaPorts"
      purpose="login"
      mode="dialog"
    />
  </div>
</template>
