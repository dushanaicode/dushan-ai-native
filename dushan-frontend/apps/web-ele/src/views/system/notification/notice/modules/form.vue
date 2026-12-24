<script lang="ts" setup>
import type { SystemNoticeApi } from '#/api/system/notification/notice';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createNotice,
  getNotice,
  notifySystemError,
  updateNotice,
  validateNoticeSavePayload,
} from '#/api/system/notification/notice';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemNoticeForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.notice.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.notice.entity')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
  wrapperClass: 'grid-cols-2',
});

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  detailReady.value = true;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function assertNoticeDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemNoticeApi.NoticeRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [$t('page.system.notice.entity')]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.title !== 'string' ||
    record.title.trim().length === 0 ||
    typeof record.content !== 'string' ||
    typeof record.type !== 'number' ||
    !Number.isInteger(record.type) ||
    typeof record.userType !== 'number' ||
    !Number.isInteger(record.userType) ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [$t('page.system.notice.entity')]),
    );
  }
  if (!Array.isArray(record.channels)) {
    throw new TypeError($t('page.system.notice.invalidChannels'));
  }
}

function normalizeSaveData(
  values: Record<string, any>,
  editTargetId: null | string,
): SystemNoticeApi.NoticeSaveReqVO | undefined {
  try {
    return validateNoticeSavePayload({
      ...values,
      id: editTargetId === null ? undefined : editTargetId,
    } as SystemNoticeApi.NoticeSaveReqVO);
  } catch (error) {
    ElMessage.error(
      error instanceof Error
        ? error.message
        : $t('page.system.notice.invalidConfig'),
    );
    return undefined;
  }
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const seq = openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (!isCurrent()) return;
    if (
      mode.value === 'edit' &&
      (!detailReady.value || targetId.value === null)
    ) {
      ElMessage.error(
        loadError.value === ''
          ? $t('page.system.common.notReady', [$t('page.system.notice.entity')])
          : loadError.value,
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    modalApi.lock();
    try {
      const values = await formApi.getValues();
      if (!isCurrent()) return;
      const data = normalizeSaveData(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );
      if (!data) {
        return;
      }

      await (mode.value === 'edit'
        ? updateNotice(data, operation.config)
        : createNotice(data, operation.config));
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } catch (error) {
      if (!isCurrent()) return;
      notifySystemError(error, $t('page.system.notice.saveFailed'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    const seq = ++openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetState();
      modalApi.unlock();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemNoticeApi.NoticeRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingDetailId', [
        $t('page.system.notice.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getNotice(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertNoticeDetail(detail, targetId.value);
      await formApi.setValues(detail);
      if (!isCurrent()) {
        return;
      }
      detailReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) {
        return;
      }
      detailReady.value = false;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.common.loadFailed', [
              $t('page.system.notice.entity'),
            ]);
      const resolved = getErrorMessage(error, fallback).trim();
      loadError.value = resolved.length > 0 ? resolved : fallback;
      modalApi.setState({ confirmDisabled: true });
      notifyError(error, loadError.value);
    } finally {
      if (seq === openSeq) {
        modalApi.unlock();
      }
    }
  },
});
</script>

<template>
  <Modal class="w-[760px]" :title="title">
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <Form class="mx-4" />
  </Modal>
</template>
