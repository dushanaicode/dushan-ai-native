<script setup lang="ts">
import { onShow } from '@dcloudio/uni-app'
import { ref } from 'vue'
import ConfirmAction from '../components/ConfirmAction.vue'
import Tabs from '../components/Tabs.vue'
import { ApiError, logout, session } from '../core/request'
import type { Member } from '../core/types'
import { locale, open, t, tab, useTask } from '../core/ui'
import { profile } from '../modules/member'

const confirmation = ref<InstanceType<typeof ConfirmAction>>()

const member = ref<Member>()
const { busy, error, run } = useTask()
onShow(() =>
  run(async () => {
    uni.setNavigationBarTitle({ title: t('me') })
    member.value = session.value ? await profile() : undefined
  })
)

function switchLanguage() {
  locale.value = locale.value === 'zh' ? 'en' : 'zh'
  uni.setStorageSync('mall.language', locale.value)
  uni.setNavigationBarTitle({ title: t('me') })
}

function exit() {
  run(async () => {
    if (!(await confirmation.value!.ask('logoutConfirm'))) return
    member.value = undefined
    try {
      await logout()
    } catch (reason) {
      if (!(reason instanceof ApiError)) throw reason
      uni.showToast({ title: t('logoutLocal'), icon: 'none' })
    }
    tab('me')
  })
}
</script>

<template>
  <view class="screen">
    <ConfirmAction ref="confirmation" />
    <view class="profile">
      <view class="heading">{{ t('me') }}</view>
      <view class="row identity">
        <image v-if="member && member.avatar" class="avatar" :src="member.avatar" mode="aspectFill" />
        <view v-else class="avatar letter">
          <text v-if="member && member.nickname">{{ Array.from(member.nickname)[0] }}</text>
          <wd-icon v-else name="user" size="38px" />
        </view>
        <view v-if="member" class="grow">
          <view class="title">{{ member.nickname === null ? t('member') : member.nickname }}</view>
          <view class="points">
            <wd-icon name="money-circle" size="16px" />
            {{ t('points') }} {{ member.point }}
          </view>
        </view>
        <wd-button
          v-else-if="!session"
          type="text"
          custom-style="color:var(--on);font-size:20px"
          @click="open('login')"
        >
          {{ t('login') }}
          <wd-icon name="arrow-right" />
        </wd-button>
      </view>
    </view>
    <view v-if="error" class="notice">{{ error }}</view>
    <view class="card orders">
      <wd-cell
        icon="file"
        :title="t('orders')"
        :label="t('allHistory')"
        center
        size="large"
        title-width="58%"
        :value="t('moreOrders')"
        is-link
        @click="tab('orders')"
      />
    </view>
    <view class="card tools">
      <view class="heading">{{ t('myTools') }}</view>
      <wd-cell
        v-if="session"
        icon="location"
        border
        :title="t('addresses')"
        is-link
        @click="open('addresses')"
      />
      <wd-cell
        icon="translate-bold"
        border
        :title="t('language')"
        :value="locale === 'zh' ? 'English' : '简体中文'"
        is-link
        @click="switchLanguage"
      />
      <wd-cell icon="bags" border :title="t('forYou')" is-link @click="tab('home')" />
    </view>
    <view v-if="session" class="card top">
      <wd-button type="text" size="large" block :disabled="busy" @click="exit">{{ t('logout') }}</wd-button>
    </view>
    <Tabs active="me" />
  </view>
</template>
<style scoped>
.profile {
  position: relative;
  overflow: hidden;
  margin: 0 var(--bleed) -24px;
  padding: calc(16px + env(safe-area-inset-top)) 20px 52px;
  background: var(--hero);
  color: var(--on);
}
.profile::before,
.profile::after {
  content: '';
  position: absolute;
  right: -48px;
  top: -85px;
  width: 180px;
  height: 180px;
  border: 30px solid rgba(255, 255, 255, 0.09);
  border-radius: 50%;
  pointer-events: none;
}
.profile::after {
  top: 60px;
  right: -110px;
}
.identity {
  margin-top: 22px;
  gap: var(--pad);
}
.avatar {
  width: 68px;
  height: 68px;
  border: 3px solid rgba(255, 255, 255, 0.65);
  border-radius: 50%;
}
.letter {
  background: var(--tint);
  font-size: 29px;
  font-weight: 650;
  color: var(--accent);
  display: flex;
  align-items: center;
  justify-content: center;
}
.points {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  background: rgba(63, 7, 0, 0.23);
  padding: 3px 10px;
  margin-top: 7px;
  border-radius: 20px;
  font-size: 13px;
}
.orders {
  position: relative;
  margin-bottom: var(--gap);
  --wot-cell-wrapper-padding-large: 18px;
}
.tools {
  --wot-cell-wrapper-padding: 16px;
}
.tools .heading {
  padding: var(--pad) var(--pad) 8px;
}
</style>
