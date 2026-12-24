<script lang="ts" setup>
import type { MemberLevelApi } from '#/api/member/level';

import { computed, onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import {
  createMemberLevel,
  getMemberLevel,
  updateMemberLevel,
} from '#/api/member/level';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'MemberLevelForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const editingId = ref('');
const loadError = ref('');
const ready = ref(false);
const formData = ref<MemberLevelApi.LevelRespVO>();
let loadController: AbortController | null = null;

const title = computed(() =>
  $t(mode.value === 'edit' ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
    $t('page.member.user.level'),
  ]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 100,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-1 md:grid-cols-2',
});

function abortLoad() {
  loadController?.abort();
  loadController = null;
}

onUnmounted(abortLoad);

function normalizeOptionalUrl(value: null | string | undefined) {
  return value?.trim() || undefined;
}

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (loadError.value.length > 0 || !ready.value) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.level.notReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    modalApi.lock();
    try {
      const values =
        (await formApi.getValues()) as MemberLevelApi.LevelSaveReqVO;
      if (!isCurrent()) return;
      const icon = normalizeOptionalUrl(values.icon);
      const backgroundUrl = normalizeOptionalUrl(values.backgroundUrl);
      const payload: MemberLevelApi.LevelSaveReqVO = {
        backgroundUrl,
        discountPercent: values.discountPercent,
        experience: values.experience,
        icon,
        level: values.level,
        name: values.name.trim(),
        status: values.status,
      };
      if (mode.value === 'edit') {
        const original = formData.value;
        if (!original || original.id !== editingId.value) {
          ElMessage.error($t('page.member.level.invalidTarget'));
          return;
        }
        payload.id = original.id;
        if (original.icon && payload.icon === undefined) {
          payload.icon = null;
        }
        if (original.backgroundUrl && payload.backgroundUrl === undefined) {
          payload.backgroundUrl = null;
        }
        await updateMemberLevel(payload, operation.config);
        if (!isCurrent()) return;
      } else {
        await createMemberLevel(payload, operation.config);
        if (!isCurrent()) return;
      }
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
    editingId.value = '';
    loadError.value = '';
    ready.value = false;
    if (!isOpen) {
      mode.value = 'create';
      modalApi.setState({ confirmDisabled: true });
      return;
    }
    const data = modalApi.sharedData.payload as
      | MemberLevelApi.LevelRespVO
      | null
      | undefined;
    if (data === null || data === undefined) {
      mode.value = 'create';
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
      return;
    }

    mode.value = 'edit';
    if (
      typeof data !== 'object' ||
      typeof data.id !== 'string' ||
      data.id.trim().length === 0
    ) {
      loadError.value = $t('page.member.level.missingId');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    const targetId = data.id.trim();
    editingId.value = targetId;
    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ confirmDisabled: true });
    modalApi.lock();
    try {
      const detail = await getMemberLevel(targetId, {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      formData.value = detail;
      await formApi.setValues({
        ...detail,
        backgroundUrl: detail.backgroundUrl ?? undefined,
        icon: detail.icon ?? undefined,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value = $t('page.member.level.loadError');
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
  <Modal :title="title" class="w-[min(780px,calc(100vw-2rem))]">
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
