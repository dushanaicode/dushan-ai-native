<script lang="ts" setup>
import type { SystemMailTemplateApi } from '#/api/system/mail/template';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createMailTemplate,
  getMailTemplate,
  updateMailTemplate,
} from '#/api/system/mail/template';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemMailTemplateForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.mailTemplate.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.mailTemplate.entity')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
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

function normalizeParams(params?: string | string[]) {
  if (Array.isArray(params)) {
    return params.filter(Boolean);
  }
  if (typeof params !== 'string') {
    return [];
  }

  return params
    .split('\n')
    .map((item) => item.trim())
    .filter(Boolean);
}

function getFormValues(
  values: Record<string, any>,
  editTargetId: null | string,
): SystemMailTemplateApi.MailTemplateSaveReqVO {
  const empty = editTargetId === null ? undefined : null;
  return {
    accountId: values.accountId,
    code: values.code,
    content: values.content,
    id: editTargetId === null ? undefined : editTargetId,
    name: values.name,
    nickname: values.nickname,
    params: normalizeParams(values.params),
    remark:
      typeof values.remark === 'string' && values.remark.length > 0
        ? values.remark
        : empty,
    status: values.status,
    title: values.title,
  };
}

function assertMailTemplateDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemMailTemplateApi.MailTemplateRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [
        $t('page.system.mailTemplate.entity'),
      ]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.code !== 'string' ||
    record.code.trim().length === 0 ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.accountId !== 'string' ||
    record.accountId.trim().length === 0 ||
    typeof record.title !== 'string' ||
    typeof record.content !== 'string' ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [
        $t('page.system.mailTemplate.entity'),
      ]),
    );
  }
  if (
    record.params !== undefined &&
    record.params !== null &&
    !Array.isArray(record.params)
  ) {
    throw new Error($t('page.system.mailTemplate.invalidParams'));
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
              $t('page.system.mailTemplate.entity'),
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
      const values = await formApi.getValues();
      if (!isCurrent()) return;
      const data = getFormValues(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );

      await (mode.value === 'edit'
        ? updateMailTemplate(data, operation.config)
        : createMailTemplate(data, operation.config));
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
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemMailTemplateApi.MailTemplateRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues({
        params: '',
      });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingEntityId', [
        $t('page.system.mailTemplate.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getMailTemplate(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertMailTemplateDetail(detail, targetId.value);
      await formApi.setValues({
        ...detail,
        params: Array.isArray(detail.params) ? detail.params.join('\n') : '',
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
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.common.loadFailed', [
              $t('page.system.mailTemplate.entity'),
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
  <Modal class="w-1/2" :title="title">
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
