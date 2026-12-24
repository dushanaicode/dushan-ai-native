<script setup lang="ts">
import type { Target } from '../data';

import type { Entry } from '#/api/crm/receivable';

import { nextTick, ref, shallowRef } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElCheckbox, ElDatePicker, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { createContact, updateContact } from '#/api/crm/contact';
import { createCustomer, updateCustomer } from '#/api/crm/customer';
import { createFollowUp } from '#/api/crm/follow-up';
import {
  createReceivable,
  getReceivablePage,
  parseFen,
} from '#/api/crm/receivable';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { formSchema, needsVerification } from '../data';

defineOptions({ name: 'CrmForm' });
const emit = defineEmits<{ success: [id: string] }>();
const operation = useSessionOperation();
const target = shallowRef<Target>();
const day = ref<null | string>(null);
const stop = ref(false);
const busy = ref(false);
const uncertain = shallowRef<Entry>();
const problem = ref('');
let entryNo: string;
const [Form, formApi] = useVbenForm({
  commonConfig: { componentProps: { class: 'w-full' }, labelWidth: 145 },
  layout: 'horizontal',
  schema: [],
  showDefaultActions: false,
});

async function save(current: Target, active: () => boolean) {
  const config = operation.config;
  if (uncertain.value) {
    // 只核对这次表单的原单，不按客户和金额猜测是否登记成功。
    const original = uncertain.value;
    const result = await getReceivablePage(
      { entryNo: original.entryNo, page: 1, pageSize: 1 },
      config,
    );
    if (!active()) return;
    const [row] = result.items;
    if (!row) {
      uncertain.value = undefined;
      problem.value = $t('crm.notFound');
      return;
    }
    if (
      row.customerId !== original.customerId ||
      row.amountFen !== original.amountFen ||
      row.dueDate !== original.dueDate ||
      row.title !== original.title
    ) {
      problem.value = $t('crm.entryConflict');
      return;
    }
    return original.customerId;
  }
  const { valid } = await formApi.validate();
  if (!valid || !active()) return;
  const values = await formApi.getValues<{
    amount: string;
    contactMethod: string;
    content: string;
    name: string;
    source?: null | string;
    title: string;
  }>();
  if (!active()) return;
  problem.value = $t('crm.required');
  if (current.kind === 'newLead' || current.kind === 'edit') {
    const name = values.name.trim();
    if (!name) return;
    const source = values.source?.trim();
    const data = {
      name,
      source: source === undefined || source === '' ? null : source,
    };
    problem.value = '';
    if (current.kind === 'newLead') {
      try {
        return await createCustomer(data, config);
      } catch (error) {
        if (!needsVerification(error)) throw error;
        if (active()) {
          problem.value = $t('crm.leadUnknown');
          modalApi.setState({ confirmDisabled: true });
        }
        return;
      }
    }
    const { id, version } = current.record;
    await updateCustomer({ ...data, id, version }, config);
    return id;
  }
  const { id: customerId, version } = current.record;
  if (current.kind === 'newContact' || current.kind === 'editContact') {
    const name = values.name.trim();
    const contactMethod = values.contactMethod.trim();
    if (!name || !contactMethod) return;
    problem.value = '';
    const data = { customerId, version, name, contactMethod };
    await (current.kind === 'editContact'
      ? updateContact({ ...data, id: current.contact.id }, config)
      : createContact(data, config));
  } else if (current.kind === 'follow') {
    const content = values.content.trim();
    if (!content || (!stop.value && !day.value)) return;
    problem.value = '';
    await createFollowUp(
      {
        content,
        customerId,
        version,
        nextFollowDate: stop.value ? null : day.value,
      },
      config,
    );
  } else {
    const title = values.title.trim();
    const amountFen = parseFen(values.amount.trim());
    if (amountFen === null) {
      problem.value = $t('crm.amountError');
      return;
    }
    if (!title || !day.value) return;
    const entry = { customerId, title, amountFen, dueDate: day.value, entryNo };
    problem.value = '';
    try {
      await createReceivable(entry, config);
    } catch (error) {
      if (error instanceof BusinessError) throw error;
      if (active()) {
        uncertain.value = entry;
        problem.value = $t('crm.unknown');
      }
      return;
    }
  }
  return customerId;
}

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    const current = target.value;
    const active = operation.bindTarget();
    if (
      !active() ||
      busy.value ||
      !current ||
      modalApi.store.state.confirmDisabled
    )
      return;
    busy.value = true;
    modalApi.lock();
    try {
      const id = await save(current, active);
      if (!id || !active()) return;
      emit('success', id);
      ElMessage.success($t('crm.success'));
      await modalApi.close();
    } catch (error) {
      if (!active()) return;
      if (error instanceof BusinessError && error.code === 1_004_001_001) {
        problem.value = $t('crm.conflict');
        modalApi.setState({ confirmDisabled: true });
      } else {
        throw error;
      }
    } finally {
      busy.value = false;
      modalApi.unlock();
    }
  },
  async onOpenChange(open) {
    operation.changeTarget();
    const active = operation.bindTarget();
    modalApi.setState({ confirmDisabled: true });
    target.value = undefined;
    problem.value = '';
    uncertain.value = undefined;
    if (!open || !active()) return;
    const current = modalApi.getData<Target>();
    target.value = current;
    if (current.kind === 'register') entryNo = crypto.randomUUID();
    stop.value = false;
    day.value = null;
    formApi.setState({ schema: formSchema(current.kind) });
    await nextTick();
    if (!active()) return;
    await formApi.resetForm();
    if (!active()) return;
    if (current.kind === 'edit') {
      const { name, source } = current.record;
      await formApi.setValues({ name, source });
    }
    if (current.kind === 'editContact')
      await formApi.setValues(current.contact);
    if (active()) modalApi.setState({ confirmDisabled: false });
  },
});
</script>
<template>
  <Modal
    :title="target ? $t(`crm.${target.kind}`) : ''"
    :confirm-text="uncertain ? $t('crm.check') : $t('common.confirm')"
  >
    <div class="mx-4 flex flex-col gap-3 pb-4">
      <p
        v-if="target && target.kind !== 'newLead'"
        class="truncate font-medium"
      >
        {{ target.record.name }}
      </p>
      <ElAlert
        v-if="problem"
        :closable="false"
        show-icon
        :title="problem"
        type="warning"
      />
      <p v-if="uncertain">{{ uncertain.entryNo }}</p>
      <div :inert="!!uncertain">
        <Form />
        <template
          v-if="
            target && (target.kind === 'follow' || target.kind === 'register')
          "
        >
          <div class="flex flex-wrap items-center gap-2">
            <span class="w-[136px] text-right">{{
              $t(target.kind === 'follow' ? 'crm.next' : 'crm.date')
            }}</span>
            <ElDatePicker
              v-model="day"
              type="date"
              format="YYYY-MM-DD"
              value-format="YYYY-MM-DD"
              :disabled="stop"
              placeholder="YYYY-MM-DD"
            />
          </div>
          <ElCheckbox
            v-if="target.kind === 'follow'"
            v-model="stop"
            class="ml-36"
          >
            {{ $t('crm.stop') }}
          </ElCheckbox>
        </template>
      </div>
    </div>
  </Modal>
</template>
