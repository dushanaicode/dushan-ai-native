<script setup lang="ts">
import { onLoad, onUnload } from '@dcloudio/uni-app'
import { ref } from 'vue'
import Heading from '../components/Heading.vue'
import { login, sendCode, session } from '../core/request'
import { back, t, tab, useTask, validMobile } from '../core/ui'

const { busy, error, run } = useTask()
const mobile = ref('')
const password = ref('')
const code = ref('')
const sms = ref(false)
const seconds = ref(0)
const codeLength = ref<number>()
let timer: ReturnType<typeof setInterval>
let next: string | undefined
let attempt: ReturnType<typeof login> | undefined

onLoad((query) => {
  next = query?.next
  if (session.value) tab('me')
})
onUnload(() => {
  clearInterval(timer)
  attempt?.cancel()
})

function switchMode(useCode: boolean) {
  sms.value = useCode
  error.value = ''
}

function submit(send: boolean) {
  run(async () => {
    if (!validMobile(mobile.value)) {
      error.value = t('badMobile')
      return
    }
    if (send) {
      codeLength.value = await sendCode(mobile.value)
      code.value = ''
      seconds.value = 60
      timer = setInterval(() => {
        if (--seconds.value === 0) clearInterval(timer)
      }, 1000)
      return
    }
    if (sms.value ? !code.value : !password.value) {
      error.value = t('required')
      return
    }
    if (sms.value && codeLength.value !== undefined && code.value.length !== codeLength.value) {
      error.value = t('badLogin')
      return
    }
    attempt = login(
      sms.value
        ? { mobile: mobile.value, code: code.value }
        : { mobile: mobile.value, password: password.value }
    )
    await attempt.done
    if (!attempt.current()) return
    password.value = ''
    code.value = ''
    if (next === 'product') back()
    else tab(next === 'orders' ? 'orders' : 'me')
  })
}
</script>

<template>
  <view class="screen login">
    <Heading title="login" />
    <view class="intro row">
      <view class="logo"><wd-icon name="shop" size="32px" /></view>
      <view>
        <view class="title">{{ t('welcome') }}</view>
        <view class="muted">{{ t('brand') }}</view>
      </view>
    </view>
    <view class="section stack form">
      <wd-tabs :model-value="sms ? 1 : 0" @change="switchMode($event.index === 1)">
        <wd-tab :title="t('byPassword')" />
        <wd-tab :title="t('bySms')" />
      </wd-tabs>
      <view class="field row">
        <wd-icon name="mobile" size="20px" />
        <input v-model="mobile" class="grow" type="number" :maxlength="11" :placeholder="t('mobile')" />
      </view>
      <view v-if="sms" class="field row">
        <wd-icon name="mail" size="20px" />
        <input v-model="code" class="grow" type="number" :maxlength="codeLength" :placeholder="t('sms')" />
        <wd-button type="text" :disabled="busy || seconds > 0" @click="submit(true)">
          {{ seconds ? seconds + 's' : t('send') }}
        </wd-button>
      </view>
      <view v-else class="field row">
        <wd-icon name="lock-on" size="20px" />
        <input
          v-model="password"
          class="grow"
          password
          :placeholder="t('password')"
          @confirm="submit(false)"
        />
      </view>
      <view v-if="error" class="notice">{{ error }}</view>
      <wd-button block size="large" :disabled="busy" @click="submit(false)">{{ t('login') }}</wd-button>
    </view>
  </view>
</template>
<style scoped>
.login {
  background: linear-gradient(var(--tint), var(--wash) 420px);
}
.intro {
  padding: 36px var(--edge) 30px;
  gap: var(--pad);
}
.logo {
  width: 56px;
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 16px;
  color: var(--on);
  background: var(--hero);
}
.title {
  font-size: 24px;
}
.form {
  gap: 18px;
  padding: var(--edge) 20px 24px;
  --wot-tabs-nav-fs: 16px;
}
</style>
