<script lang="ts" setup>
import type { MemberAddressApi } from '#/api/member/address';
import type { MemberExperienceRecordApi } from '#/api/member/experience-record';
import type { MemberLevelRecordApi } from '#/api/member/level-record';
import type { MemberPointRecordApi } from '#/api/member/point-record';
import type { MemberSignInRecordApi } from '#/api/member/sign-in-record';
import type { MemberUserApi } from '#/api/member/user';

import { computed, onUnmounted, ref } from 'vue';

import { useAccess } from '@vben/access';
import { confirm, useVbenModal } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import {
  ElAlert,
  ElAvatar,
  ElButton,
  ElEmpty,
  ElMessage,
  ElPagination,
  ElTable,
  ElTableColumn,
  ElTabPane,
  ElTabs,
  ElTag,
} from 'element-plus';

import { TableAction } from '#/adapter/vxe-table';
import { notifyError } from '#/api/error-feedback';
import { getMemberAddressList } from '#/api/member/address';
import { getMemberExperienceRecordPage } from '#/api/member/experience-record';
import { getMemberLevelRecordPage } from '#/api/member/level-record';
import { getMemberPointRecordPage } from '#/api/member/point-record';
import { getMemberSignInRecordPage } from '#/api/member/sign-in-record';
import {
  forceLogoutMemberDevice,
  getMemberOnlineDevices,
  getMemberUser,
  getMemberUserCredentials,
} from '#/api/member/user';
import { parseListResult, parsePageResult } from '#/api/response';
import { DictTag, useDescription } from '#/components';
import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';

import { levelDescription, recordTitle } from '../../record-text';
import { useDetailSchema } from '../data';

defineOptions({ name: 'MemberUserDetail' });

const { hasAccessByCodes } = useAccess();
const canViewPointRecords = computed(() =>
  hasAccessByCodes(['member:point-record:query']),
);
const canViewLevelRecords = computed(() =>
  hasAccessByCodes(['member:level-record:query']),
);
const canViewExperienceRecords = computed(() =>
  hasAccessByCodes(['member:experience-record:query']),
);

const canViewSignIns = computed(() =>
  hasAccessByCodes(['member:sign-in-record:query']),
);
const canQueryUser = computed(() => hasAccessByCodes(['member:user:query']));

const canKickDevice = computed(() => hasAccessByCodes(['member:user:update']));

const detail = ref<MemberUserApi.UserRespVO>();
const loadError = ref('');
const activeTab = ref('address');

const addresses = ref<MemberAddressApi.AddressRespVO[]>([]);
const addressLoading = ref(false);
const addressLoaded = ref(false);

const pointRecords = ref<MemberPointRecordApi.PointRecordRespVO[]>([]);
const pointTotal = ref(0);
const pointPage = ref(1);
const pointLoading = ref(false);
const pointLoaded = ref(false);
const pointError = ref('');

const levelRecords = ref<MemberLevelRecordApi.LevelRecordRespVO[]>([]);
const levelTotal = ref(0);
const levelPage = ref(1);
const levelLoading = ref(false);
const levelLoaded = ref(false);
const levelError = ref('');

const experienceRecords = ref<
  MemberExperienceRecordApi.ExperienceRecordRespVO[]
>([]);
const experienceTotal = ref(0);
const experiencePage = ref(1);
const experienceLoading = ref(false);
const experienceLoaded = ref(false);
const experienceError = ref('');

const signIns = ref<MemberSignInRecordApi.SignInRecordRespVO[]>([]);
const signInTotal = ref(0);
const signInPage = ref(1);
const signInLoading = ref(false);
const signInLoaded = ref(false);
const signInError = ref('');

const credentials = ref<MemberUserApi.UserCredentialsRespVO>();
const credentialLoading = ref(false);
const credentialError = ref('');
let credentialController: AbortController | null = null;

const devices = ref<MemberUserApi.OnlineDeviceRespVO[]>([]);
const devicesLoading = ref(false);
const devicesError = ref('');
const kicking = ref(false);
let deviceController: AbortController | null = null;

const SUB_PAGE_SIZE = 10;
let openGeneration = 0;
let detailController: AbortController | null = null;

interface SubTabRequestState {
  controller: AbortController | null;
  lastRequestedPage: number;
  seq: number;
}

const subTabRequests: Record<
  'experience' | 'level' | 'point' | 'signIn',
  SubTabRequestState
> = {
  experience: { controller: null, lastRequestedPage: 1, seq: 0 },
  level: { controller: null, lastRequestedPage: 1, seq: 0 },
  point: { controller: null, lastRequestedPage: 1, seq: 0 },
  signIn: { controller: null, lastRequestedPage: 1, seq: 0 },
};

const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: window.matchMedia('(min-width: 640px)').matches ? 2 : 1,
    labelStyle: { width: '120px' },
    layout: 'horizontal',
  },
  data: detail,
  schema: useDetailSchema(),
});

function abortSubTab(key: keyof typeof subTabRequests) {
  const tab = subTabRequests[key];
  tab.seq += 1;
  if (tab.controller) {
    tab.controller.abort();
    tab.controller = null;
  }
}

function abortPending() {
  openGeneration += 1;
  if (detailController) {
    detailController.abort();
    detailController = null;
  }
  abortSubTab('point');
  abortSubTab('level');
  abortSubTab('experience');
  abortSubTab('signIn');
  if (deviceController) {
    deviceController.abort();
    deviceController = null;
  }
  if (credentialController) {
    credentialController.abort();
    credentialController = null;
  }
}

function resetState() {
  detail.value = undefined;
  loadError.value = '';
  activeTab.value = 'address';
  addresses.value = [];
  addressLoading.value = false;
  addressLoaded.value = false;
  pointRecords.value = [];
  pointTotal.value = 0;
  pointPage.value = 1;
  pointLoading.value = false;
  pointLoaded.value = false;
  pointError.value = '';
  subTabRequests.point.lastRequestedPage = 1;
  levelRecords.value = [];
  levelTotal.value = 0;
  levelPage.value = 1;
  levelLoading.value = false;
  levelLoaded.value = false;
  levelError.value = '';
  subTabRequests.level.lastRequestedPage = 1;
  experienceRecords.value = [];
  experienceTotal.value = 0;
  experiencePage.value = 1;
  experienceLoading.value = false;
  experienceLoaded.value = false;
  experienceError.value = '';
  subTabRequests.experience.lastRequestedPage = 1;
  signIns.value = [];
  signInTotal.value = 0;
  signInPage.value = 1;
  signInLoading.value = false;
  signInLoaded.value = false;
  signInError.value = '';
  subTabRequests.signIn.lastRequestedPage = 1;
  devices.value = [];
  devicesLoading.value = false;
  devicesError.value = '';
  kicking.value = false;
  credentials.value = undefined;
  credentialLoading.value = false;
  credentialError.value = '';
}

async function loadAddresses(
  userId: string,
  signal: AbortSignal,
  generation: number,
) {
  addressLoading.value = true;
  try {
    const list = parseListResult<MemberAddressApi.AddressRespVO>(
      await getMemberAddressList(userId, { signal }),
    );
    if (signal.aborted || generation !== openGeneration) return;
    addresses.value = list;
    addressLoaded.value = true;
  } finally {
    if (!signal.aborted && generation === openGeneration) {
      addressLoading.value = false;
    }
  }
}

async function loadSubTabPage<T>(
  key: keyof typeof subTabRequests,
  targetPage: number,
  options: {
    errorRef: typeof pointError;
    fetcher: (
      params: { page: number; pageSize: number; userId: string },
      config: { signal: AbortSignal },
    ) => Promise<unknown>;
    label: string;
    loadedRef: typeof pointLoaded;
    loadingRef: typeof pointLoading;
    pageRef: typeof pointPage;
    recordsRef: { value: T[] };
    totalRef: typeof pointTotal;
  },
) {
  const userId = detail.value ? detail.value.id : '';
  if (!userId) return;

  const generation = openGeneration;
  const tab = subTabRequests[key];
  if (tab.controller) {
    tab.controller.abort();
  }
  const currentController = new AbortController();
  tab.controller = currentController;
  const seq = ++tab.seq;
  tab.lastRequestedPage = targetPage;
  options.loadingRef.value = true;
  options.errorRef.value = '';

  try {
    const raw = await options.fetcher(
      { page: targetPage, pageSize: SUB_PAGE_SIZE, userId },
      { signal: currentController.signal },
    );
    if (
      currentController.signal.aborted ||
      generation !== openGeneration ||
      seq !== tab.seq
    ) {
      return;
    }
    const result = parsePageResult<T>(raw);
    options.recordsRef.value = result.items;
    options.totalRef.value = result.total;
    options.pageRef.value = targetPage;
    options.loadedRef.value = true;
  } catch (error) {
    if (
      currentController.signal.aborted ||
      generation !== openGeneration ||
      seq !== tab.seq
    ) {
      return;
    }
    options.errorRef.value = $t('page.member.user.historyError', [
      options.label,
    ]);
    notifyError(error, options.errorRef.value);
  } finally {
    if (tab.controller === currentController) {
      tab.controller = null;
    }
    if (generation === openGeneration && seq === tab.seq) {
      options.loadingRef.value = false;
    }
  }
}

async function loadPointRecords(page = 1) {
  await loadSubTabPage('point', page, {
    errorRef: pointError,
    fetcher: getMemberPointRecordPage,
    label: $t('page.member.user.pointRecords'),
    loadedRef: pointLoaded,
    loadingRef: pointLoading,
    pageRef: pointPage,
    recordsRef: pointRecords,
    totalRef: pointTotal,
  });
}

async function loadLevelRecords(page = 1) {
  await loadSubTabPage('level', page, {
    errorRef: levelError,
    fetcher: getMemberLevelRecordPage,
    label: $t('page.member.user.levelRecords'),
    loadedRef: levelLoaded,
    loadingRef: levelLoading,
    pageRef: levelPage,
    recordsRef: levelRecords,
    totalRef: levelTotal,
  });
}

async function loadExperienceRecords(page = 1) {
  await loadSubTabPage('experience', page, {
    errorRef: experienceError,
    fetcher: getMemberExperienceRecordPage,
    label: $t('page.member.user.experienceRecords'),
    loadedRef: experienceLoaded,
    loadingRef: experienceLoading,
    pageRef: experiencePage,
    recordsRef: experienceRecords,
    totalRef: experienceTotal,
  });
}

async function loadSignIns(page = 1) {
  await loadSubTabPage('signIn', page, {
    errorRef: signInError,
    fetcher: getMemberSignInRecordPage,
    label: $t('page.member.user.signIns'),
    loadedRef: signInLoaded,
    loadingRef: signInLoading,
    pageRef: signInPage,
    recordsRef: signIns,
    totalRef: signInTotal,
  });
}

async function loadCredentials() {
  if (!detail.value || credentialLoading.value) return;
  const controller = new AbortController();
  credentialController = controller;
  credentialLoading.value = true;
  credentialError.value = '';
  try {
    const result = await getMemberUserCredentials(detail.value.id, {
      signal: controller.signal,
    });
    if (!controller.signal.aborted) credentials.value = result;
  } catch (error) {
    if (controller.signal.aborted) return;
    credentialError.value = $t('page.member.user.credentialError');
    notifyError(error, credentialError.value);
  } finally {
    if (credentialController === controller) {
      credentialController = null;
      credentialLoading.value = false;
    }
  }
}

async function loadDevices() {
  if (!detail.value || devicesLoading.value) return;
  const controller = new AbortController();
  deviceController = controller;
  devicesLoading.value = true;
  devicesError.value = '';
  devices.value = [];
  try {
    const result = await getMemberOnlineDevices(detail.value.id, {
      signal: controller.signal,
    });
    if (!controller.signal.aborted) devices.value = result;
  } catch (error) {
    if (controller.signal.aborted) return;
    devicesError.value = $t('page.member.user.devicesError');
    notifyError(error, devicesError.value);
  } finally {
    if (deviceController === controller) {
      deviceController = null;
      devicesLoading.value = false;
    }
  }
}

async function kickDevice(familyId: string) {
  if (!detail.value || kicking.value) return;
  const generation = openGeneration;
  const userId = detail.value.id;
  kicking.value = true;
  try {
    const confirmed = await confirm({
      content: $t('page.member.user.kickConfirm'),
    }).then(
      () => true,
      () => false,
    );
    if (!confirmed || generation !== openGeneration) return;
    await forceLogoutMemberDevice(userId, familyId);
    if (generation !== openGeneration) return;
    ElMessage.success($t('ui.actionMessage.operationSuccess'));
    await loadDevices();
  } catch (error) {
    if (generation === openGeneration) {
      notifyError(error, $t('page.member.user.kickError'));
    }
  } finally {
    if (generation === openGeneration) kicking.value = false;
  }
}

function retryPointRecords() {
  void loadPointRecords(subTabRequests.point.lastRequestedPage);
}

function retryLevelRecords() {
  void loadLevelRecords(subTabRequests.level.lastRequestedPage);
}

function retryExperienceRecords() {
  void loadExperienceRecords(subTabRequests.experience.lastRequestedPage);
}

function handleTabChange(name: number | string) {
  if (name === 'point' && !pointLoaded.value) {
    void loadPointRecords(1);
  } else if (name === 'level' && !levelLoaded.value) {
    void loadLevelRecords(1);
  } else if (name === 'experience' && !experienceLoaded.value) {
    void loadExperienceRecords(1);
  } else if (name === 'signIn' && !signInLoaded.value) {
    void loadSignIns();
  } else if (name === 'credentials' && !credentials.value) {
    void loadCredentials();
  } else if (name === 'devices' && !kicking.value) {
    void loadDevices();
  }
}

onUnmounted(abortPending);

const [Modal, modalApi] = useVbenModal({
  async onOpenChange(isOpen) {
    abortPending();
    resetState();
    if (!isOpen) {
      modalApi.setState({ loading: false });
      return;
    }
    const data = modalApi.getData() as MemberUserApi.UserRespVO | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.user.detailMissingId');
      ElMessage.error(loadError.value);
      return;
    }

    const generation = openGeneration;
    const currentController = new AbortController();
    detailController = currentController;
    modalApi.setState({ loading: true });
    try {
      const user = await getMemberUser(data.id.trim(), {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || generation !== openGeneration) {
        return;
      }
      detail.value = user;
      await loadAddresses(user.id, currentController.signal, generation);
    } catch {
      if (currentController.signal.aborted || generation !== openGeneration) {
        return;
      }
      loadError.value = $t('page.member.user.loadError');
      ElMessage.error(loadError.value);
    } finally {
      if (detailController === currentController) {
        detailController = null;
        modalApi.setState({ loading: false });
      }
    }
  },
});
</script>

<template>
  <Modal
    class="w-[min(960px,calc(100vw-2rem))]"
    :title="$t('page.member.user.detailTitle')"
    :show-cancel-button="false"
    :show-confirm-button="false"
  >
    <div v-if="loadError" class="mb-4">
      <ElAlert :closable="false" :title="loadError" show-icon type="error" />
    </div>
    <div v-if="detail" class="flex flex-col gap-4">
      <div class="flex items-center gap-3">
        <ElAvatar :size="48" :src="detail.avatar ?? undefined">
          {{
            (
              detail.nickname ??
              detail.username ??
              $t('page.member.user.avatarInitial')
            ).slice(0, 1)
          }}
        </ElAvatar>
        <div class="min-w-0">
          <div class="truncate text-base font-medium">
            {{ detail.nickname ?? detail.username ?? detail.id }}
          </div>
          <div class="text-muted-foreground text-xs">
            {{ $t('page.member.user.detailId', [detail.id]) }}
          </div>
        </div>
      </div>

      <Descriptions :data="detail" />

      <ElTabs v-model="activeTab" @tab-change="handleTabChange">
        <ElTabPane :label="$t('page.member.user.addresses')" name="address">
          <div v-loading="addressLoading" class="min-h-24">
            <ElTable
              v-if="addresses.length > 0"
              :data="addresses"
              border
              size="small"
            >
              <ElTableColumn
                :label="$t('page.member.user.recipient')"
                prop="name"
                min-width="100"
              />
              <ElTableColumn
                :label="$t('page.member.user.mobile')"
                prop="mobile"
                min-width="120"
              />
              <ElTableColumn
                :label="$t('page.member.user.region')"
                min-width="160"
              >
                <template #default="{ row }">
                  {{ row.areaName ?? row.areaId }}
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.user.streetAddress')"
                prop="detailAddress"
                min-width="200"
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.user.defaultAddress')"
                width="90"
                align="center"
              >
                <template #default="{ row }">
                  <ElTag
                    :type="row.defaultStatus ? 'success' : 'info'"
                    size="small"
                  >
                    {{
                      row.defaultStatus
                        ? $t('page.member.user.defaultLabel')
                        : $t('page.member.common.no')
                    }}
                  </ElTag>
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.common.createdAt')"
                min-width="160"
              >
                <template #default="{ row }">
                  {{ formatDateTime(row.createTime) }}
                </template>
              </ElTableColumn>
            </ElTable>
            <ElEmpty
              v-else-if="addressLoaded"
              :description="$t('page.member.user.noAddresses')"
              :image-size="60"
            />
          </div>
        </ElTabPane>

        <ElTabPane
          v-if="canViewPointRecords"
          :label="$t('page.member.user.pointRecords')"
          name="point"
        >
          <div v-loading="pointLoading" class="min-h-24">
            <ElAlert
              v-if="pointError"
              class="mb-3"
              :closable="false"
              show-icon
              type="error"
            >
              <template #title>
                <div class="flex items-center justify-between gap-3">
                  <span>{{ pointError }}</span>
                  <ElButton
                    link
                    size="small"
                    type="primary"
                    @click="retryPointRecords"
                  >
                    {{ $t('page.member.common.retry') }}
                  </ElButton>
                </div>
              </template>
            </ElAlert>
            <ElTable
              v-if="pointRecords.length > 0"
              :data="pointRecords"
              border
              size="small"
            >
              <ElTableColumn
                :label="$t('page.member.common.businessType')"
                min-width="120"
              >
                <template #default="{ row }">
                  <DictTag
                    :type="DICT_TYPE.MEMBER_POINT_BIZ_TYPE"
                    :value="row.bizType"
                  />
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.pointRecord.action')"
                width="90"
              >
                <template #default="{ row }">
                  <DictTag
                    :type="DICT_TYPE.MEMBER_POINT_ACTION"
                    :value="row.action"
                  />
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.common.title')"
                prop="title"
                min-width="150"
                :formatter="
                  (row) => recordTitle('pointRecord', row.bizType, row.title)
                "
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.user.pointDelta')"
                width="100"
                align="right"
              >
                <template #default="{ row }">
                  <span
                    :class="
                      row.point >= 0 ? 'text-success' : 'text-destructive'
                    "
                  >
                    {{ row.point > 0 ? `+${row.point}` : row.point }}
                  </span>
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.pointRecord.total')"
                prop="totalPoint"
                width="100"
                align="right"
              />
              <ElTableColumn
                :label="$t('page.member.pointRecord.occurredAt')"
                min-width="160"
              >
                <template #default="{ row }">
                  {{ formatDateTime(row.createTime) }}
                </template>
              </ElTableColumn>
            </ElTable>
            <ElEmpty
              v-else-if="pointLoaded"
              :description="
                pointTotal > 0
                  ? $t('page.member.common.emptyPage')
                  : $t('page.member.user.noPointRecords')
              "
              :image-size="60"
            />
            <div
              v-if="
                pointTotal > SUB_PAGE_SIZE || (pointPage > 1 && pointTotal > 0)
              "
              class="mt-3 flex justify-end"
            >
              <ElPagination
                :current-page="pointPage"
                :page-size="SUB_PAGE_SIZE"
                :total="pointTotal"
                layout="total, prev, pager, next"
                size="small"
                @current-change="loadPointRecords"
              />
            </div>
          </div>
        </ElTabPane>

        <ElTabPane
          v-if="canViewLevelRecords"
          :label="$t('page.member.user.levelRecords')"
          name="level"
        >
          <div v-loading="levelLoading" class="min-h-24">
            <ElAlert
              v-if="levelError"
              class="mb-3"
              :closable="false"
              show-icon
              type="error"
            >
              <template #title>
                <div class="flex items-center justify-between gap-3">
                  <span>{{ levelError }}</span>
                  <ElButton
                    link
                    size="small"
                    type="primary"
                    @click="retryLevelRecords"
                  >
                    {{ $t('page.member.common.retry') }}
                  </ElButton>
                </div>
              </template>
            </ElAlert>
            <ElTable
              v-if="levelRecords.length > 0"
              :data="levelRecords"
              border
              size="small"
            >
              <ElTableColumn
                :label="$t('page.member.level.number')"
                prop="level"
                width="90"
              />
              <ElTableColumn
                :label="$t('page.member.level.discountShort')"
                width="90"
              >
                <template #default="{ row }">
                  {{ row.discountPercent }}%
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.experienceRecord.delta')"
                prop="experience"
                width="100"
              />
              <ElTableColumn
                :label="$t('page.member.experienceRecord.total')"
                prop="userExperience"
                width="110"
              />
              <ElTableColumn
                :label="$t('page.member.levelRecord.description')"
                prop="description"
                min-width="180"
                :formatter="(row) => levelDescription(row.description)"
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.levelRecord.changedAt')"
                min-width="160"
              >
                <template #default="{ row }">
                  {{ formatDateTime(row.createTime) }}
                </template>
              </ElTableColumn>
            </ElTable>
            <ElEmpty
              v-else-if="levelLoaded"
              :description="
                levelTotal > 0
                  ? $t('page.member.common.emptyPage')
                  : $t('page.member.user.noLevelRecords')
              "
              :image-size="60"
            />
            <div
              v-if="
                levelTotal > SUB_PAGE_SIZE || (levelPage > 1 && levelTotal > 0)
              "
              class="mt-3 flex justify-end"
            >
              <ElPagination
                :current-page="levelPage"
                :page-size="SUB_PAGE_SIZE"
                :total="levelTotal"
                layout="total, prev, pager, next"
                size="small"
                @current-change="loadLevelRecords"
              />
            </div>
          </div>
        </ElTabPane>

        <ElTabPane
          v-if="canViewExperienceRecords"
          :label="$t('page.member.user.experienceRecords')"
          name="experience"
        >
          <div v-loading="experienceLoading" class="min-h-24">
            <ElAlert
              v-if="experienceError"
              class="mb-3"
              :closable="false"
              show-icon
              type="error"
            >
              <template #title>
                <div class="flex items-center justify-between gap-3">
                  <span>{{ experienceError }}</span>
                  <ElButton
                    link
                    size="small"
                    type="primary"
                    @click="retryExperienceRecords"
                  >
                    {{ $t('page.member.common.retry') }}
                  </ElButton>
                </div>
              </template>
            </ElAlert>
            <ElTable
              v-if="experienceRecords.length > 0"
              :data="experienceRecords"
              border
              size="small"
            >
              <ElTableColumn
                :label="$t('page.member.common.businessType')"
                min-width="120"
              >
                <template #default="{ row }">
                  <DictTag
                    :type="DICT_TYPE.MEMBER_EXPERIENCE_BIZ_TYPE"
                    :value="row.bizType"
                  />
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.common.title')"
                prop="title"
                min-width="150"
                :formatter="
                  (row) =>
                    recordTitle('experienceRecord', row.bizType, row.title)
                "
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.experienceRecord.delta')"
                width="100"
                align="right"
              >
                <template #default="{ row }">
                  <span
                    :class="
                      row.experience >= 0 ? 'text-success' : 'text-destructive'
                    "
                  >
                    {{
                      row.experience > 0 ? `+${row.experience}` : row.experience
                    }}
                  </span>
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.experienceRecord.totalExperience')"
                prop="totalExperience"
                width="100"
                align="right"
              />
              <ElTableColumn
                :label="$t('page.member.common.createdAt')"
                min-width="160"
              >
                <template #default="{ row }">
                  {{ formatDateTime(row.createTime) }}
                </template>
              </ElTableColumn>
            </ElTable>
            <ElEmpty
              v-else-if="experienceLoaded"
              :description="
                experienceTotal > 0
                  ? $t('page.member.common.emptyPage')
                  : $t('page.member.user.noExperienceRecords')
              "
              :image-size="60"
            />
            <div
              v-if="
                experienceTotal > SUB_PAGE_SIZE ||
                (experiencePage > 1 && experienceTotal > 0)
              "
              class="mt-3 flex justify-end"
            >
              <ElPagination
                :current-page="experiencePage"
                :page-size="SUB_PAGE_SIZE"
                :total="experienceTotal"
                layout="total, prev, pager, next"
                size="small"
                @current-change="loadExperienceRecords"
              />
            </div>
          </div>
        </ElTabPane>
        <ElTabPane
          v-if="canViewSignIns"
          :label="$t('page.member.user.signIns')"
          name="signIn"
        >
          <div v-loading="signInLoading" class="min-h-24">
            <ElAlert
              v-if="signInError"
              class="mb-3"
              :closable="false"
              show-icon
              type="error"
            >
              <template #title>
                {{ signInError }}
                <ElButton
                  link
                  type="primary"
                  @click="loadSignIns(subTabRequests.signIn.lastRequestedPage)"
                >
                  {{ $t('page.member.user.retry') }}
                </ElButton>
              </template>
            </ElAlert>
            <ElTable
              v-if="signIns.length > 0"
              :data="signIns"
              border
              size="small"
            >
              <ElTableColumn
                :label="$t('page.member.user.signInTime')"
                min-width="170"
              >
                <template #default="{ row }">
                  {{ formatDateTime(row.createTime) }}
                </template>
              </ElTableColumn>
              <ElTableColumn
                :label="$t('page.member.user.signInDay')"
                prop="day"
                align="right"
              />
              <ElTableColumn
                :label="$t('page.member.user.signInPoints')"
                prop="point"
                align="right"
              />
              <ElTableColumn
                :label="$t('page.member.user.signInExperience')"
                prop="experience"
                align="right"
              />
            </ElTable>
            <ElEmpty
              v-else-if="signInLoaded"
              :description="$t('page.member.user.noSignIns')"
              :image-size="60"
            />
            <div
              v-if="signInTotal > SUB_PAGE_SIZE || signInPage > 1"
              class="mt-3 flex justify-end"
            >
              <ElPagination
                :current-page="signInPage"
                :page-size="SUB_PAGE_SIZE"
                :total="signInTotal"
                layout="total, prev, pager, next"
                size="small"
                @current-change="loadSignIns"
              />
            </div>
          </div>
        </ElTabPane>

        <ElTabPane
          v-if="canQueryUser"
          :label="$t('page.member.user.credentials')"
          name="credentials"
        >
          <div v-loading="credentialLoading" class="min-h-24">
            <ElAlert
              v-if="credentialError"
              :closable="false"
              show-icon
              type="error"
            >
              <template #title>
                {{ credentialError }}
                <ElButton link type="primary" @click="loadCredentials">
                  {{ $t('page.member.user.retry') }}
                </ElButton>
              </template>
            </ElAlert>
            <template v-if="credentials">
              <div class="mb-3 flex items-center gap-2 text-sm">
                {{ $t('page.member.user.password') }}
                <ElTag :type="credentials.passwordSet ? 'success' : 'info'">
                  {{
                    credentials.passwordSet
                      ? $t('page.member.user.passwordSet')
                      : $t('page.member.user.passwordUnset')
                  }}
                </ElTag>
              </div>
              <ElTable
                :data="credentials.identities"
                :empty-text="$t('page.member.user.noCredentials')"
                border
                size="small"
              >
                <ElTableColumn :label="$t('page.member.user.identityType')">
                  <template #default="{ row }">
                    <ElTag size="small">
                      {{
                        $t(`page.member.user.identityTypes.${row.identityType}`)
                      }}
                    </ElTag>
                  </template>
                </ElTableColumn>
                <ElTableColumn
                  :label="$t('page.member.user.mobile')"
                  prop="mobile"
                />
                <ElTableColumn :label="$t('page.member.user.verification')">
                  <template #default="{ row }">
                    {{
                      row.verified
                        ? $t('page.member.user.verified')
                        : $t('page.member.user.unverified')
                    }}
                  </template>
                </ElTableColumn>
              </ElTable>
            </template>
          </div>
        </ElTabPane>

        <ElTabPane
          v-if="canQueryUser"
          :label="$t('page.member.user.onlineDevices')"
          name="devices"
        >
          <div v-loading="devicesLoading" class="min-h-24">
            <ElAlert
              v-if="devicesError"
              :closable="false"
              show-icon
              type="error"
            >
              <template #title>
                {{ devicesError }}
                <ElButton link type="primary" @click="loadDevices">
                  {{ $t('page.member.user.retry') }}
                </ElButton>
              </template>
            </ElAlert>
            <ElTable
              v-else-if="!devicesLoading"
              :data="devices"
              :empty-text="$t('page.member.user.noOnlineDevices')"
              row-key="familyId"
              border
              size="small"
            >
              <ElTableColumn
                :label="$t('page.member.user.deviceName')"
                prop="deviceName"
                min-width="180"
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.user.clientId')"
                prop="clientId"
                min-width="110"
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.user.deviceIp')"
                prop="ipaddr"
                min-width="140"
                show-overflow-tooltip
              />
              <ElTableColumn
                :label="$t('page.member.user.loginDate')"
                min-width="170"
              >
                <template #default="{ row }">
                  {{ formatDateTime(row.loginTime) }}
                </template>
              </ElTableColumn>
              <ElTableColumn
                v-if="canKickDevice"
                :label="$t('page.member.user.deviceAction')"
                width="100"
                align="center"
              >
                <template #default="{ row }">
                  <TableAction
                    :actions="[
                      {
                        type: 'text',
                        danger: true,
                        auth: ['member:user:update'],
                        disabled: kicking,
                        label: $t('page.member.user.kickDevice'),
                        onClick: () => kickDevice(row.familyId),
                      },
                    ]"
                  />
                </template>
              </ElTableColumn>
            </ElTable>
          </div>
        </ElTabPane>
      </ElTabs>
    </div>
  </Modal>
</template>
