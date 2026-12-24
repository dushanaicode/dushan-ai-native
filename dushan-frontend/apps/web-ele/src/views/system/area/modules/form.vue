<script lang="ts" setup>
import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getAreaByIp } from '#/api/system/area';

import { isIpNotInitializedError, useFormSchema } from '../data';

defineOptions({ name: 'SystemAreaIpQueryForm' });

const disabledMessage = ref('');

const [Form, formApi] = useVbenForm({
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
});

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const { valid } = await formApi.validate();
    if (!valid) {
      return;
    }

    modalApi.lock();
    const data = await formApi.getValues();
    disabledMessage.value = '';

    try {
      await formApi.setFieldValue('result', '');
      const result = await getAreaByIp(data.ip);
      await formApi.setFieldValue('result', result);
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } catch (error) {
      if (isIpNotInitializedError(error)) {
        disabledMessage.value = $t('page.system.area.disabled');
        return;
      }
      throw error;
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    disabledMessage.value = '';
    if (!isOpen) {
      await formApi.resetForm();
    }
  },
});
</script>

<template>
  <Modal class="w-1/3" :title="$t('page.system.area.lookup')">
    <ElAlert
      v-if="disabledMessage"
      class="mx-4 mb-4"
      :closable="false"
      show-icon
      :title="disabledMessage"
      type="warning"
    />
    <Form class="mx-4" />
  </Modal>
</template>
