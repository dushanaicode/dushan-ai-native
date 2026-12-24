<script lang="ts" setup>
import type { MemberTagApi } from '#/api/member/tag';

import { computed, onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import {
  createMemberTag,
  getMemberTag,
  updateMemberTag,
} from '#/api/member/tag';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'MemberTagForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const editingId = ref('');
const loadError = ref('');
const ready = ref(false);
const formData = ref<MemberTagApi.TagRespVO>();
let loadController: AbortController | null = null;

const title = computed(() =>
  $t(mode.value === 'edit' ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
    $t('page.member.tag.formLabel'),
  ]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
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
    if (loadError.value.length > 0 || !ready.value) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.tag.notReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as {
        id?: string;
        name: string;
      };
      if (!isCurrent()) return;
      const name = values.name.trim();
      if (mode.value === 'edit') {
        const original = formData.value;
        if (!original || original.id !== editingId.value) {
          ElMessage.error($t('page.member.tag.invalidTarget'));
          return;
        }
        await updateMemberTag({ id: original.id, name }, operation.config);
        if (!isCurrent()) return;
      } else {
        await createMemberTag({ name }, operation.config);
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
      | MemberTagApi.TagRespVO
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
      loadError.value = $t('page.member.tag.missingId');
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
      const detail = await getMemberTag(targetId, {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      formData.value = detail;
      await formApi.setValues(detail);
      if (currentController.signal.aborted || !isCurrent()) return;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value = $t('page.member.tag.loadError');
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
  <Modal :title="title">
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
