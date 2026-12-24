<script lang="ts" setup>
import type { SystemMailTemplateApi } from '#/api/system/mail/template';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { getMailTemplate, sendMail } from '#/api/system/mail/template';
import { useSessionOperation } from '#/services/session/operation';

import { useSendMailFormSchema } from '../data';

defineOptions({ name: 'SystemMailTemplateSendForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const formData = ref<SystemMailTemplateApi.MailTemplateRespVO>();
const loadError = ref('');

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 90,
  },
  layout: 'horizontal',
  showDefaultActions: false,
});

function parseEmails(text?: string): string[] {
  return (text ?? '')
    .split(/[\n,，]/)
    .map((email) => email.trim())
    .filter(Boolean);
}

function buildFormSchema(template: SystemMailTemplateApi.MailTemplateRespVO) {
  const schema = useSendMailFormSchema();
  const params = Array.isArray(template.params) ? template.params : [];
  for (const param of params) {
    schema.push({
      component: 'Input',
      componentProps: {
        placeholder: $t('page.system.mailTemplate.paramPlaceholder', [param]),
      },
      fieldName: `param_${param}`,
      label: $t('page.system.mailTemplate.param', [param]),
      rules: 'required',
    });
  }
  return schema;
}

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    const template = formData.value;
    if (!template) {
      ElMessage.error(
        loadError.value || $t('page.system.mailTemplate.notLoaded'),
      );
      return;
    }
    if (
      typeof template.code !== 'string' ||
      template.code.trim().length === 0
    ) {
      ElMessage.error($t('page.system.mailTemplate.missingCode'));
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    const values = await formApi.getValues();
    if (!isCurrent()) return;
    const toMails = parseEmails(values.toMails);
    if (toMails.length === 0) {
      ElMessage.error(
        $t('ui.formRules.required', [$t('page.system.mailLog.to')]),
      );
      return;
    }

    modalApi.lock();
    const templateParams: Record<string, any> = {};
    const params = Array.isArray(template.params) ? template.params : [];
    for (const param of params) {
      templateParams[param] = values[`param_${param}`];
    }

    try {
      await sendMail(
        {
          bccMails: parseEmails(values.bccMails),
          ccMails: parseEmails(values.ccMails),
          templateCode: template.code,
          templateParams,
          toMails,
        },
        operation.config,
      );
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('page.system.mailTemplate.submitted'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    operation.changeTarget();
    const isCurrent = operation.bindTarget();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      formData.value = undefined;
      loadError.value = '';
      modalApi.setState({ confirmDisabled: true });
      return;
    }

    formData.value = undefined;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    const data = modalApi.getData() as
      | SystemMailTemplateApi.MailTemplateRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.system.mailTemplate.missingTestId');
      ElMessage.error(loadError.value);
      return;
    }

    modalApi.lock();
    try {
      const loaded = await getMailTemplate(data.id);
      if (!isCurrent()) return;
      if (
        typeof loaded !== 'object' ||
        loaded === null ||
        Array.isArray(loaded) ||
        typeof loaded.code !== 'string' ||
        loaded.code.trim().length === 0
      ) {
        loadError.value = $t('page.system.mailTemplate.missingTestCode');
        ElMessage.error(loadError.value);
        return;
      }
      formData.value = loaded;
      formApi.setState({ schema: buildFormSchema(loaded) });
      await formApi.setValues({
        bccMails: '',
        ccMails: '',
        content: loaded.content,
        toMails: '',
      });
      if (!isCurrent()) return;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      loadError.value = getErrorMessage(
        error,
        $t('page.system.mailTemplate.loadTestFailed'),
      );
      notifyError(error, loadError.value);
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal class="w-1/2" :title="$t('page.system.mailTemplate.testTitle')">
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
