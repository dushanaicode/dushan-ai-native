<script lang="ts" setup>
import type { SystemSmsChannelApi } from '#/api/system/sms/channel';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createSmsChannel,
  getSmsChannel,
  updateSmsChannel,
} from '#/api/system/sms/channel';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemSmsChannelForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const getTitle = computed(() => {
  return mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.smsChannel.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.smsChannel.entity')]);
});

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 100,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
});

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  detailReady.value = true;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function assertSmsChannelDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemSmsChannelApi.SmsChannelRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [
        $t('page.system.smsChannel.entity'),
      ]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.signature !== 'string' ||
    record.signature.trim().length === 0 ||
    typeof record.code !== 'string' ||
    record.code.trim().length === 0 ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [
        $t('page.system.smsChannel.entity'),
      ]),
    );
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
              $t('page.system.smsChannel.entity'),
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
        (await formApi.getValues()) as SystemSmsChannelApi.SmsChannelSaveReqVO;
      if (!isCurrent()) return;
      if (mode.value === 'edit') {
        if (!data.apiKey) delete data.apiKey;
        if (!data.apiSecret) delete data.apiSecret;
      }
      await (mode.value === 'edit'
        ? updateSmsChannel(
            {
              ...data,
              id: targetId.value!,
              callbackUrl:
                data.callbackUrl === '' ? null : (data.callbackUrl ?? null),
              remark: data.remark ?? null,
            },
            operation.config,
          )
        : createSmsChannel(data, operation.config));
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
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
      await formApi.reset();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemSmsChannelApi.SmsChannelRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.reset();
      if (!isCurrent()) return;
      await formApi.setValues({ status: SwitchStatus.ENABLED });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingEntityId', [
        $t('page.system.smsChannel.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.reset();
      if (!isCurrent()) return;
      const detail = await getSmsChannel(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertSmsChannelDetail(detail, targetId.value);
      await formApi.setValues({ ...detail, apiKey: '', apiSecret: '' });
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
              $t('page.system.smsChannel.entity'),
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
  <Modal class="w-1/2" :title="getTitle">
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
