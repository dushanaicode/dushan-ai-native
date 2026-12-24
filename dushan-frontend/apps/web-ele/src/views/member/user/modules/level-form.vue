<script lang="ts" setup>
import type { MemberUserApi } from '#/api/member/user';

import { onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getMemberUser, updateMemberUserLevel } from '#/api/member/user';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useLevelFormSchema } from '../data';

defineOptions({ name: 'MemberUserLevelForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

interface LevelFormValues {
  id: string;
  levelId?: null | string;
  nickname: string;
  reason: string;
}

const loadError = ref('');
const loadedUserId = ref('');
let loadController: AbortController | null = null;

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useLevelFormSchema(),
  showDefaultActions: false,
});

function abortLoad() {
  loadController?.abort();
  loadController = null;
}

onUnmounted(abortLoad);

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (loadError.value.length > 0 || loadedUserId.value.length === 0) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.user.levelNotReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const values = (await formApi.getValues()) as LevelFormValues;
    if (!isCurrent()) return;
    if (values.id !== loadedUserId.value) {
      ElMessage.error($t('page.member.user.invalidId'));
      return;
    }

    modalApi.lock();
    try {
      const levelId =
        values.levelId === undefined ||
        values.levelId === null ||
        values.levelId === ''
          ? null
          : values.levelId;
      await updateMemberUserLevel(
        {
          id: values.id,
          levelId,
          reason: values.reason.trim(),
        },
        operation.config,
      );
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
    loadError.value = '';
    loadedUserId.value = '';
    if (!isOpen) {
      modalApi.setState({ confirmDisabled: true });
      return;
    }

    const data = modalApi.getData() as MemberUserApi.UserRespVO | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.user.levelMissingId');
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
      await formApi.resetForm();
      if (!isCurrent()) return;
      loadedUserId.value = detail.id;
      await formApi.setValues({
        id: detail.id,
        levelId: detail.levelId ?? undefined,
        nickname: detail.nickname ?? detail.username ?? detail.id,
        reason: '',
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
  <Modal
    :title="$t('page.member.user.levelTitle')"
    class="w-[min(560px,calc(100vw-2rem))]"
  >
    <div class="mx-4 flex flex-col gap-3">
      <ElAlert
        v-if="loadError"
        :closable="false"
        :title="loadError"
        show-icon
        type="error"
      />
      <Form />
    </div>
  </Modal>
</template>
