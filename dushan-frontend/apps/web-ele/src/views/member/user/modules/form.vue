<script lang="ts" setup>
import type { MemberUserFormAreaState } from '../data';

import type { MemberUserApi } from '#/api/member/user';

import { computed, onUnmounted, reactive, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { normalizeCalendarDate } from '#/api/member/calendar-date';
import { getMemberUser, updateMemberUser } from '#/api/member/user';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'MemberUserForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

interface UserFormValues {
  areaId?: null | string;
  avatar?: null | string;
  birthday?: null | string;
  email?: null | string;
  groupId?: null | string;
  id: string;
  mark?: null | string;
  mobile?: null | string;
  name?: null | string;
  nickname: string;
  sex?: null | number;
  status: number;
  tagIds?: unknown;
}

const formData = ref<MemberUserApi.UserRespVO>();
const loadedUserId = ref('');
const loadError = ref('');
const areaState = reactive<MemberUserFormAreaState>({
  reason: '',
  unavailable: false,
});
let loadController: AbortController | null = null;

const title = computed(() =>
  $t('ui.actionTitle.edit', [$t('page.member.user.member')]),
);
const areaUnavailableNotice = computed(() => {
  if (!areaState.unavailable) {
    return '';
  }
  const original = formData.value;
  if (original && original.areaName) {
    return $t('page.member.user.originalRegion', [
      areaState.reason,
      original.areaName,
    ]);
  }
  if (original && original.areaId !== null) {
    return $t('page.member.user.originalAreaId', [
      areaState.reason,
      original.areaId,
    ]);
  }
  return areaState.reason;
});

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useFormSchema(areaState),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});

function abortLoad() {
  loadController?.abort();
  loadController = null;
}

onUnmounted(abortLoad);

function emptyToNull(value: null | string | undefined): null | string {
  if (value === undefined || value === null || value === '') {
    return null;
  }
  return value;
}

function sameStringSet(
  left: readonly string[],
  right: readonly string[],
): boolean {
  const leftSet = new Set(left);
  const rightSet = new Set(right);
  if (leftSet.size !== rightSet.size) {
    return false;
  }
  for (const item of leftSet) {
    if (!rightSet.has(item)) {
      return false;
    }
  }
  return true;
}

type BuildIncrementalPayloadResult =
  | {
      changed: boolean;
      error?: undefined;
      payload: MemberUserApi.UserUpdateReqVO;
    }
  | { changed?: undefined; error: string; payload?: undefined };

function buildIncrementalPayload(
  values: UserFormValues,
  original: MemberUserApi.UserRespVO,
): BuildIncrementalPayloadResult {
  if (
    !Array.isArray(values.tagIds) ||
    !values.tagIds.every((item): item is string => typeof item === 'string')
  ) {
    return { error: $t('page.member.user.tagsNotReady') };
  }

  const payload: MemberUserApi.UserUpdateReqVO = { id: original.id };
  let changed = false;

  const originalNickname = original.nickname === null ? '' : original.nickname;
  if (values.nickname !== originalNickname) {
    payload.nickname = values.nickname;
    changed = true;
  }

  const optionalStringFields = [
    'avatar',
    'email',
    'groupId',
    'mark',
    'mobile',
    'name',
  ] as const;
  for (const field of optionalStringFields) {
    const nextValue = emptyToNull(values[field]);
    const prevValue = emptyToNull(original[field]);
    if (nextValue !== prevValue) {
      payload[field] = nextValue;
      changed = true;
    }
  }

  let nextBirthday: null | string;
  let prevBirthday: null | string;
  try {
    nextBirthday = normalizeCalendarDate(values.birthday);
    prevBirthday = normalizeCalendarDate(original.birthday);
  } catch (error) {
    if (error instanceof RangeError)
      return { error: $t('page.member.user.invalidCalendarDate') };
    if (error instanceof TypeError)
      return { error: $t('page.member.user.invalidBirthday') };
    throw error;
  }
  if (nextBirthday !== prevBirthday) {
    payload.birthday = nextBirthday;
    changed = true;
  }

  const nextSex =
    values.sex === undefined || values.sex === null ? null : values.sex;
  const prevSex = original.sex;
  if (nextSex !== prevSex) {
    payload.sex = nextSex;
    changed = true;
  }

  if (!areaState.unavailable) {
    const rawAreaId = emptyToNull(values.areaId);
    let nextAreaId: null | number;
    if (rawAreaId === null) {
      nextAreaId = null;
    } else if (/^\d+$/.test(rawAreaId)) {
      nextAreaId = Number.parseInt(rawAreaId, 10);
    } else {
      return { error: $t('page.member.user.invalidArea') };
    }
    if (nextAreaId !== original.areaId) {
      payload.areaId = nextAreaId;
      changed = true;
    }
  }

  if (values.status !== original.status) {
    payload.status = values.status;
    changed = true;
  }

  if (!sameStringSet(values.tagIds, original.tagIds)) {
    payload.tagIds = [...new Set(values.tagIds)];
    changed = true;
  }

  return { changed, payload };
}

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    const original = formData.value;
    if (
      loadError.value.length > 0 ||
      loadedUserId.value.length === 0 ||
      !original
    ) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.user.notReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const values = (await formApi.getValues()) as UserFormValues;
    if (!isCurrent()) return;
    if (values.id !== loadedUserId.value) {
      ElMessage.error($t('page.member.user.invalidId'));
      return;
    }

    const built = buildIncrementalPayload(values, original);
    if (built.error !== undefined) {
      ElMessage.error(built.error);
      return;
    }
    if (!built.changed) {
      await modalApi.close();
      if (!operation.isCurrent()) return;
      ElMessage.info($t('page.member.user.noChanges'));
      return;
    }

    modalApi.lock();
    try {
      await updateMemberUser(built.payload, operation.config);
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    abortLoad();
    formData.value = undefined;
    loadedUserId.value = '';
    loadError.value = '';
    if (!isOpen) {
      areaState.unavailable = false;
      areaState.reason = '';
      modalApi.setState({ confirmDisabled: true });
      return;
    }
    const data = modalApi.getData() as MemberUserApi.UserRespVO | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.user.editMissingId');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ confirmDisabled: true });
    modalApi.lock();
    try {
      const detail = await getMemberUser(data.id.trim(), {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      if (!Array.isArray(detail.tagIds)) {
        loadError.value = $t('page.member.user.invalidTags');
        modalApi.setState({ confirmDisabled: true });
        ElMessage.error(loadError.value);
        return;
      }
      formData.value = detail;
      loadedUserId.value = detail.id;
      await formApi.setValues({
        areaId: detail.areaId === null ? undefined : String(detail.areaId),
        avatar: detail.avatar ?? undefined,
        birthday: normalizeCalendarDate(detail.birthday) ?? undefined,
        email: detail.email ?? '',
        groupId: detail.groupId ?? undefined,
        id: detail.id,
        mark: detail.mark ?? '',
        mobile: detail.mobile ?? '',
        name: detail.name ?? '',
        nickname: detail.nickname ?? '',
        sex: detail.sex ?? undefined,
        status: detail.status,
        tagIds: [...detail.tagIds],
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      modalApi.setState({ confirmDisabled: false });
    } catch {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value = $t('page.member.user.loadError');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
    } finally {
      if (loadController === currentController) {
        loadController = null;
      }
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal :title="title" class="w-[min(820px,calc(100vw-2rem))]">
    <div class="mx-4 flex flex-col gap-3">
      <ElAlert
        v-if="loadError"
        :closable="false"
        :title="loadError"
        show-icon
        type="error"
      />
      <ElAlert
        v-if="areaState.unavailable"
        :closable="false"
        :title="areaUnavailableNotice"
        show-icon
        type="warning"
      />
      <Form />
    </div>
  </Modal>
</template>
