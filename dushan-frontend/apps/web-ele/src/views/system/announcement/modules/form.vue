<script lang="ts" setup>
import type { SystemAnnouncementApi } from '#/api/system/announcement';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  ANNOUNCEMENT_STATUS_DRAFT,
  ANNOUNCEMENT_STATUS_WAIT_PUBLISH,
  createAnnouncement,
  getAnnouncement,
  notifySystemError,
  updateAnnouncement,
} from '#/api/system/announcement';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemAnnouncementForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
const withdrawNotice = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.announcement.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.announcement.entity')]),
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
  withdrawNotice.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function assertEditableAnnouncementDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemAnnouncementApi.AnnouncementRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [
        $t('page.system.announcement.entity'),
      ]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.title !== 'string' ||
    record.title.trim().length === 0 ||
    typeof record.content !== 'string' ||
    typeof record.category !== 'number' ||
    !Number.isInteger(record.category) ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status) ||
    typeof record.publisher !== 'string'
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [
        $t('page.system.announcement.entity'),
      ]),
    );
  }
  if (
    record.status !== ANNOUNCEMENT_STATUS_DRAFT &&
    record.status !== ANNOUNCEMENT_STATUS_WAIT_PUBLISH
  ) {
    throw new Error($t('page.system.announcement.cannotEdit'));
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
          ? $t('page.system.common.notReady', [
              $t('page.system.announcement.entity'),
            ])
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
      const data =
        (await formApi.getValues()) as SystemAnnouncementApi.AnnouncementSaveReqVO;
      if (!isCurrent()) return;
      const draftPayload: SystemAnnouncementApi.AnnouncementSaveReqVO = {
        ...data,
        status: ANNOUNCEMENT_STATUS_DRAFT,
      };
      await (mode.value === 'edit'
        ? updateAnnouncement(
            {
              ...draftPayload,
              id: targetId.value!,
              expireTime:
                draftPayload.expireTime === ''
                  ? null
                  : (draftPayload.expireTime ?? null),
              publishTime:
                draftPayload.publishTime === ''
                  ? null
                  : (draftPayload.publishTime ?? null),
            },
            operation.config,
          )
        : createAnnouncement(draftPayload, operation.config));
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } catch (error) {
      if (!isCurrent()) return;
      notifySystemError(error, $t('page.system.announcement.saveFailed'));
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
      | Partial<SystemAnnouncementApi.AnnouncementRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    withdrawNotice.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingDetailId', [
        $t('page.system.announcement.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      const detail = await getAnnouncement(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertEditableAnnouncementDetail(detail, targetId.value);
      withdrawNotice.value =
        detail.status === ANNOUNCEMENT_STATUS_WAIT_PUBLISH
          ? $t('page.system.announcement.draftWarning')
          : '';
      await formApi.setValues({
        ...detail,
        status: ANNOUNCEMENT_STATUS_DRAFT,
      });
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
      withdrawNotice.value = '';
      await formApi.resetForm();
      if (!isCurrent()) return;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.common.loadFailed', [
              $t('page.system.announcement.entity'),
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
    <ElAlert
      v-else-if="withdrawNotice"
      :closable="false"
      :title="withdrawNotice"
      class="mx-4 mb-3"
      show-icon
      type="info"
    />
    <Form class="mx-4" />
  </Modal>
</template>
