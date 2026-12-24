<script setup lang="ts">
import type { ProfileApi } from '#/api/core/profile';

import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { Page } from '@vben/common-ui';

import { ElAlert, ElButton, ElCard, ElTabPane, ElTabs } from 'element-plus';

import { getUserProfile } from '#/api/core/profile';
import { isQrLoginEnabled } from '#/api/core/qr-login';
import { $t } from '#/locales';
import { isMobileWeb } from '#/services/qr-login';
import { useAuthStore } from '#/store';

import BaseInfo from './modules/base-info.vue';
import OnlineDevices from './modules/online-devices.vue';
import ProfileUser from './modules/profile-user.vue';
import ResetPwd from './modules/reset-pwd.vue';

defineOptions({ name: 'CoreProfile' });

const authStore = useAuthStore();
const router = useRouter();
const qrLoginState = ref<'disabled' | 'enabled' | 'error' | 'idle'>('idle');
const qrLoginLoading = ref(false);
const qrLoginError = ref('');

async function loadQrLoginAvailability() {
  if (!isMobileWeb()) {
    qrLoginState.value = 'disabled';
    qrLoginError.value = '';
    return;
  }
  qrLoginLoading.value = true;
  qrLoginError.value = '';
  try {
    const enabled = await isQrLoginEnabled();
    qrLoginState.value = enabled ? 'enabled' : 'disabled';
  } catch (error) {
    qrLoginState.value = 'error';
    qrLoginError.value =
      error instanceof Error && error.message.trim().length > 0
        ? $t('page.profile.qrError', [error.message])
        : $t('page.profile.qrUnavailable');
  } finally {
    qrLoginLoading.value = false;
  }
}

onMounted(loadQrLoginAvailability);
const activeName = ref('basicInfo');
const loading = ref(false);
const profile = ref<ProfileApi.UserProfileRespVO>();

async function loadProfile() {
  loading.value = true;
  try {
    profile.value = await getUserProfile();
  } finally {
    loading.value = false;
  }
}

async function refreshProfile() {
  await loadProfile();
  await authStore.fetchUserInfo();
}

onMounted(loadProfile);
</script>

<template>
  <Page auto-content-height>
    <ElButton
      v-if="qrLoginState === 'enabled'"
      class="mb-4"
      type="primary"
      @click="router.push({ name: 'QrLoginScan' })"
    >
      {{ $t('qrLogin.scan') }}
    </ElButton>
    <ElAlert
      v-else-if="qrLoginState === 'error'"
      :closable="false"
      :title="qrLoginError"
      class="mb-4"
      show-icon
      type="warning"
    >
      <template #default>
        <ElButton
          :loading="qrLoginLoading"
          link
          type="primary"
          @click="loadQrLoginAvailability"
        >
          {{ $t('page.profile.retry') }}
        </ElButton>
      </template>
    </ElAlert>
    <div
      v-loading="loading"
      class="grid min-h-0 grid-cols-1 gap-4 lg:grid-cols-[320px_minmax(0,1fr)]"
    >
      <ElCard shadow="never">
        <ProfileUser :profile="profile" @success="refreshProfile" />
      </ElCard>

      <ElCard shadow="never" class="min-w-0">
        <ElTabs v-model="activeName">
          <ElTabPane name="basicInfo" :label="$t('page.profile.basic')">
            <BaseInfo :profile="profile" @success="refreshProfile" />
          </ElTabPane>
          <ElTabPane
            name="resetPwd"
            :label="$t('authentication.changePassword.submit')"
          >
            <ResetPwd />
          </ElTabPane>
          <ElTabPane name="onlineDevices" :label="$t('page.profile.devices')">
            <OnlineDevices />
          </ElTabPane>
        </ElTabs>
      </ElCard>
    </div>
  </Page>
</template>
