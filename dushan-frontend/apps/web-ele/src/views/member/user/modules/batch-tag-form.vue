<script lang="ts" setup>
import type { MemberTagApi } from '#/api/member/tag';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { updateMemberUserTag } from '#/api/member/tag';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useBatchTagFormSchema } from '../data';

defineOptions({ name: 'MemberUserBatchTagForm' });

const emit = defineEmits<{ success: [] }>();

const operation = useSessionOperation();

interface BatchTagFormValues {
  action: MemberTagApi.TagAction;
  tagIds: string[];
}

const selectedUserIds = ref<string[]>([]);
const loadError = ref('');
const subtitle = computed(() =>
  $t('page.member.user.selectedCount', [selectedUserIds.value.length]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useBatchTagFormSchema(),
  showDefaultActions: false,
});

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (loadError.value.length > 0 || selectedUserIds.value.length === 0) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.user.selectMembers'),
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) return;

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as BatchTagFormValues;
      if (!isCurrent()) return;
      await updateMemberUserTag(
        {
          action: values.action,
          tagIds: values.tagIds,
          userIds: selectedUserIds.value,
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
    selectedUserIds.value = [];
    loadError.value = '';
    if (!isOpen) {
      modalApi.setState({ confirmDisabled: true });
      return;
    }
    const data = modalApi.getData() as undefined | { userIds?: unknown };
    if (!data || !Array.isArray(data.userIds) || data.userIds.length === 0) {
      loadError.value = $t('page.member.user.selectMembers');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    const normalizedIds: string[] = [];
    for (const item of data.userIds) {
      if (typeof item !== 'string' || item.trim().length === 0) {
        loadError.value = $t('page.member.user.invalidSelection');
        modalApi.setState({ confirmDisabled: true });
        ElMessage.error(loadError.value);
        return;
      }
      normalizedIds.push(item.trim());
    }

    selectedUserIds.value = normalizedIds;
    await formApi.setValues({ action: 'add', tagIds: [] });
    if (!isCurrent()) return;
    modalApi.setState({ confirmDisabled: false });
  },
});
</script>

<template>
  <Modal
    :title="$t('page.member.user.batchTagTitle')"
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
      <p v-else class="text-muted-foreground m-0 text-sm">{{ subtitle }}</p>
      <Form />
    </div>
  </Modal>
</template>
