<script lang="ts" setup>
import type { MemberGroupApi } from '#/api/member/group';

import { computed, onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import {
  createMemberGroup,
  getMemberGroup,
  updateMemberGroup,
} from '#/api/member/group';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'MemberGroupForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

interface GroupFormValues {
  id?: string;
  name: string;
  remark?: null | string;
  status: number;
}

const mode = ref<'create' | 'edit'>('create');
const editingId = ref('');
const loadError = ref('');
const ready = ref(false);
const formData = ref<MemberGroupApi.GroupRespVO>();
let loadController: AbortController | null = null;

const title = computed(() =>
  $t(mode.value === 'edit' ? 'ui.actionTitle.edit' : 'ui.actionTitle.create', [
    $t('page.member.user.group'),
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
          : $t('page.member.group.notReady'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as GroupFormValues;
      if (!isCurrent()) return;
      const trimmedRemark = values.remark?.trim() || undefined;
      if (mode.value === 'edit') {
        const original = formData.value;
        if (!original || original.id !== editingId.value) {
          ElMessage.error($t('page.member.group.invalidTarget'));
          return;
        }
        let remark: null | string | undefined = trimmedRemark;
        if (remark === undefined && original.remark) {
          remark = null;
        }
        const updatePayload: MemberGroupApi.GroupUpdateReqVO = {
          id: original.id,
          name: values.name.trim(),
          remark,
          status: values.status,
        };
        await updateMemberGroup(updatePayload, operation.config);
        if (!isCurrent()) return;
      } else {
        const createPayload: MemberGroupApi.GroupCreateReqVO = {
          name: values.name.trim(),
          remark: trimmedRemark,
          status: values.status,
        };
        await createMemberGroup(createPayload, operation.config);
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
      | MemberGroupApi.GroupRespVO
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
      loadError.value = $t('page.member.group.missingId');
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
      const detail = await getMemberGroup(targetId, {
        signal: currentController.signal,
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      formData.value = detail;
      await formApi.setValues({
        ...detail,
        remark: detail.remark ?? '',
      });
      if (currentController.signal.aborted || !isCurrent()) return;
      ready.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch {
      if (currentController.signal.aborted || !isCurrent()) return;
      loadError.value = $t('page.member.group.loadError');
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
