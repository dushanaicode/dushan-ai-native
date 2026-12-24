<script setup lang="ts">
import { onLoad } from '@dcloudio/uni-app'
import { computed, ref } from 'vue'
import AddressRow from '../components/AddressRow.vue'
import ConfirmAction from '../components/ConfirmAction.vue'
import Heading from '../components/Heading.vue'
import type { Address } from '../core/types'
import { back, requireMember, t, useTask, validMobile } from '../core/ui'
import { addresses, children, knownRegion, regionName, remove, save, selected } from '../modules/member'

const confirmation = ref<InstanceType<typeof ConfirmAction>>()

const { busy, error, run } = useTask()
const rows = ref<Address[]>([])
const pick = ref(false)
const editing = ref(false)
const id = ref<string | null>(null)
const name = ref('')
const mobile = ref('')
const street = ref('')
const primary = ref(false)
const areaId = ref<number | null>(null)
const parent = ref<number | null>(null)
const options = computed(() => (parent.value === null ? [] : children(parent.value)))
const caption = computed(() =>
  editing.value ? (id.value === null ? 'add' : 'editAddress') : pick.value ? 'choose' : 'addresses'
)

onLoad((query) =>
  run(async () => {
    if (!requireMember()) return
    pick.value = query?.pick === '1'
    rows.value = await addresses()
  })
)

function choose(address: Address) {
  if (!pick.value || busy.value) return
  selected.value = address.id
  back()
}

function edit(address: Address | null) {
  error.value = ''
  editing.value = true
  parent.value = null
  if (address === null) {
    id.value = areaId.value = null
    name.value = mobile.value = street.value = ''
    primary.value = false
    return
  }
  id.value = address.id
  name.value = address.name
  mobile.value = address.mobile
  street.value = address.detailAddress
  primary.value = address.defaultStatus
  areaId.value = knownRegion(address.areaId) ? address.areaId : null
}

function cancelEdit() {
  editing.value = false
  error.value = ''
}

function selectArea(value: number) {
  if (children(value).length) parent.value = value
  else {
    areaId.value = value
    parent.value = null
  }
}

function store() {
  run(async () => {
    if (!name.value.trim() || !street.value.trim() || areaId.value === null) {
      error.value = t('required')
      return
    }
    if (!validMobile(mobile.value)) {
      error.value = t('badMobile')
      return
    }
    const saved = await save(
      {
        name: name.value.trim(),
        mobile: mobile.value,
        detailAddress: street.value.trim(),
        areaId: areaId.value,
        defaultStatus: primary.value,
      },
      id.value
    )
    editing.value = false
    if (pick.value) {
      selected.value = saved
      back()
    } else rows.value = await addresses()
  })
}

function drop(value: string) {
  run(async () => {
    if (!(await confirmation.value!.ask('deleteConfirm'))) return
    await remove(value)
    rows.value = await addresses()
  })
}
</script>

<template>
  <view class="screen">
    <Heading :title="caption" />
    <ConfirmAction ref="confirmation" />
    <view v-if="error" class="notice">{{ error }}</view>
    <template v-if="!editing">
      <wd-status-tip v-if="!rows.length && !busy && !error" :tip="t('noAddress')">
        <template #image><wd-icon name="location" size="48px" /></template>
      </wd-status-tip>
      <view v-for="item in rows" :key="item.id" class="section">
        <view class="between" @click="choose(item)">
          <AddressRow class="grow" :address="item" />
          <wd-icon v-if="pick" name="arrow-right" />
        </view>
        <view class="row split buttons">
          <wd-button type="text" :disabled="busy" @click="edit(item)">{{ t('edit') }}</wd-button>
          <wd-button type="text" :disabled="busy" @click="drop(item.id)">{{ t('delete') }}</wd-button>
        </view>
      </view>
      <view class="dock">
        <wd-button block size="large" custom-style="width:100%" :disabled="busy" @click="edit(null)">
          {{ t('add') }}
        </wd-button>
      </view>
    </template>
    <view v-else-if="parent !== null">
      <view class="section between">
        <view class="heading">{{ parent === 1 ? t('region') : regionName(parent) }}</view>
        <wd-button type="text" @click="parent = 1">{{ t('pickAgain') }}</wd-button>
      </view>
      <view class="wrap section">
        <wd-button
          type="info"
          size="small"
          v-for="area in options"
          :key="area.id"
          @click="selectArea(area.id)"
        >
          {{ area.name }}
        </wd-button>
      </view>
      <wd-button block type="info" @click="parent = null">{{ t('cancel') }}</wd-button>
    </view>
    <view v-else class="section stack">
      <text class="label">{{ t('recipient') }}</text>
      <input v-model="name" class="field" :maxlength="32" :placeholder="t('recipient')" />
      <text class="label">{{ t('mobile') }}</text>
      <input v-model="mobile" class="field" type="number" :maxlength="11" :placeholder="t('mobile')" />
      <text class="label">{{ t('region') }}</text>
      <view class="field between" @click="parent = 1">
        <view>{{ areaId === null ? t('areaHint') : regionName(areaId) }}</view>
        <wd-icon name="arrow-right" />
      </view>
      <text class="label">{{ t('street') }}</text>
      <input v-model="street" class="field" :maxlength="256" :placeholder="t('streetHint')" />
      <view class="between gap">
        <text>{{ t('defaultAddress') }}</text>
        <wd-switch v-model="primary" />
      </view>
      <view class="dock">
        <wd-button type="info" :disabled="busy" @click="cancelEdit">
          {{ t('cancel') }}
        </wd-button>
        <wd-button custom-style="min-width:56%" :disabled="busy" @click="store">{{ t('save') }}</wd-button>
      </view>
    </view>
  </view>
</template>
<style scoped>
.buttons {
  justify-content: flex-end;
  margin-top: 12px;
  padding: 4px 0 0;
  gap: 22px;
  --wot-button-medium-height: 36px;
}
</style>
