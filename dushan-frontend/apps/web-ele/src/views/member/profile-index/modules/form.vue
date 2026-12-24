<script lang="ts" setup>
import type { MemberProfileIndexApi } from '#/api/member/profile-index';

import { computed, onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import {
  createMemberProfileIndex,
  getMemberProfileIndex,
  updateMemberProfileIndex,
} from '#/api/member/profile-index';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { parseSourceConfigText, useFormSchema } from '../data';

defineOptions({ name: 'MemberProfileIndexForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

interface ProfileIndexFormValues {
  category: string;
  code: string;
  dataType: string;
  description?: null | string;
  id?: string;
  name: string;
  sourceConfigText?: string;
  sourceType: string;
  status: number;
}

const mode = ref<'create' | 'edit'>('create');
const editingId = ref('');
const loadError = ref('');
const ready = ref(false);
const formData = ref<MemberProfileIndexApi.ProfileIndexRespVO>();
let loadController: AbortController | null = null;

const title = computed(() =>
  $t(mode.value === 'edit' ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
    $t('page.member.profileIndex.label'),
  ]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 110,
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

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (loadError.value.length > 0 || !ready.value) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.profileIndex.notReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    const values = (await formApi.getValues()) as ProfileIndexFormValues;
    if (!isCurrent()) return;
    const { error, value: parsedConfig } = parseSourceConfigText(
      values.sourceConfigText,
    );
    if (error) {
      ElMessage.warning(error);
      return;
    }

    modalApi.lock();
    try {
      const description = values.description?.trim() || undefined;
      const payload: MemberProfileIndexApi.ProfileIndexSaveReqVO = {
        category: values.category,
        code: values.code.trim(),
        dataType: values.dataType,
        description,
        name: values.name.trim(),
        sourceConfig: parsedConfig,
        sourceType: values.sourceType.trim(),
        status: values.status,
      };
      if (mode.value === 'edit') {
        const original = formData.value;
        if (!original || original.id !== editingId.value) {
          ElMessage.error($t('page.member.profileIndex.invalidTarget'));
          return;
        }
        payload.id = original.id;
        if (original.description && payload.description === undefined) {
          payload.description = null;
        }
        if (original.sourceConfig && payload.sourceConfig === undefined) {
          payload.sourceConfig = null;
        }
        await updateMemberProfileIndex(payload, operation.config);
        if (!isCurrent()) return;
      } else {
        await createMemberProfileIndex(payload, operation.config);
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
      | MemberProfileIndexApi.ProfileIndexRespVO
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
      loadError.value = $t('page.member.profileIndex.missingId');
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
      const detail = await getMemberProfileIndex(targetId, {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      formData.value = detail;
      await formApi.setValues({
        category: detail.category,
        code: detail.code,
        dataType: detail.dataType,
        description: detail.description ?? '',
        id: detail.id,
        name: detail.name,
        sourceConfigText: detail.sourceConfig
          ? JSON.stringify(detail.sourceConfig, null, 2)
          : '',
        sourceType: detail.sourceType,
        status: detail.status,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value = $t('page.member.profileIndex.loadError');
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
