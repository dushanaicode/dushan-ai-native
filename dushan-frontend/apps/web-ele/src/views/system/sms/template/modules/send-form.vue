<script lang="ts" setup>
import type { VbenFormSchema } from '#/adapter/form';
import type { SystemSmsTemplateApi } from '#/api/system/sms/template';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { getSmsTemplate, sendSms } from '#/api/system/sms/template';
import { useSessionOperation } from '#/services/session/operation';

import { useSendSmsFormSchema } from '../data';

defineOptions({ name: 'SystemSmsTemplateSendForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const formData = ref<SystemSmsTemplateApi.SmsTemplateRespVO>();
const loadError = ref('');

function buildFormSchema(params?: string[]): VbenFormSchema[] {
  const schema = useSendSmsFormSchema();
  if (Array.isArray(params)) {
    for (const param of params) {
      schema.push({
        component: 'Input',
        componentProps: {
          clearable: true,
          placeholder: $t('page.system.smsTemplate.paramPlaceholder', [param]),
        },
        fieldName: `param_${param}`,
        formItemClass: 'col-span-2',
        label: param,
        rules: 'required',
      });
    }
  }
  return schema;
}

function collectTemplateParams(
  template: SystemSmsTemplateApi.SmsTemplateRespVO,
  values: Record<string, any>,
) {
  const params: Record<string, any> = {};
  if (Array.isArray(template.params)) {
    for (const param of template.params) {
      params[param] = values[`param_${param}`];
    }
  }
  return params;
}

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 100,
  },
  layout: 'horizontal',
  showDefaultActions: false,
});

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    const template = formData.value;
    if (!template) {
      ElMessage.error(
        loadError.value || $t('page.system.smsTemplate.notLoaded'),
      );
      return;
    }
    if (
      typeof template.code !== 'string' ||
      template.code.trim().length === 0
    ) {
      ElMessage.error($t('page.system.smsTemplate.missingCode'));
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
      await sendSms(
        {
          mobile: values.mobile,
          templateCode: template.code,
          templateParams: collectTemplateParams(template, values),
        },
        operation.config,
      );
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('page.system.smsTemplate.submitted'));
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
      | SystemSmsTemplateApi.SmsTemplateRespVO
      | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.system.smsTemplate.missingTestId');
      ElMessage.error(loadError.value);
      return;
    }

    modalApi.lock();
    try {
      const loaded = await getSmsTemplate(data.id);
      if (!isCurrent()) return;
      if (
        typeof loaded !== 'object' ||
        loaded === null ||
        Array.isArray(loaded) ||
        typeof loaded.code !== 'string' ||
        loaded.code.trim().length === 0
      ) {
        loadError.value = $t('page.system.smsTemplate.missingTestCode');
        ElMessage.error(loadError.value);
        return;
      }
      formData.value = loaded;
      await formApi.setState({
        schema: buildFormSchema(loaded.params),
      });
      if (!isCurrent()) return;
      await formApi.setValues({
        content: loaded.content,
        mobile: '',
      });
      if (!isCurrent()) return;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) return;
      loadError.value = getErrorMessage(
        error,
        $t('page.system.smsTemplate.loadTestFailed'),
      );
      notifyError(error, loadError.value);
    } finally {
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal class="w-1/2" :title="$t('page.system.smsTemplate.testTitle')">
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
