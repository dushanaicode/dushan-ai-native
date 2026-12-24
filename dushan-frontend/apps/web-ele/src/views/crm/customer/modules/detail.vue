<script lang="ts" setup>
import type { Target } from '../data';

import type { Detail } from '#/api/crm/customer';
import type { FollowUp } from '#/api/crm/follow-up';

import { onScopeDispose, ref, shallowRef } from 'vue';

import { confirm, useVbenModal } from '@vben/common-ui';
import { formatDateTime } from '@vben/utils';

import {
  ElAlert,
  ElButton,
  ElEmpty,
  ElMessage,
  ElPagination,
  ElTable,
  ElTableColumn,
  ElTimeline,
  ElTimelineItem,
} from 'element-plus';

import { TableAction } from '#/adapter/vxe-table';
import { convertCustomer, getCustomer } from '#/api/crm/customer';
import { getFollowUpPage } from '#/api/crm/follow-up';
import { useDescription } from '#/components';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useCrmAccess, useDetailSchema } from '../data';
import FormModal from './form.vue';

defineOptions({ name: 'CrmDetail' });
const emit = defineEmits<{ updated: [] }>();
const can = useCrmAccess();
const operation = useSessionOperation();
const record = shallowRef<Detail>();
const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: window.matchMedia('(min-width: 640px)').matches ? 2 : 1,
    labelStyle: { width: '120px' },
  },
  data: record,
  schema: useDetailSchema(),
});
const history = ref<FollowUp[]>([]);
const total = ref(0);
const page = ref(1);
const failed = ref(false);
const busy = ref(false);
const converting = ref(false);
const [Editor, editor] = useVbenModal({
  connectedComponent: FormModal,
  destroyOnClose: true,
});
function edit(target: Target) {
  editor.setData(target).open();
}
let reading: AbortController | undefined;
onScopeDispose(() => reading?.abort());

async function load(id: string, currentPage = 1) {
  operation.changeTarget();
  const active = operation.bindTarget();
  if (!active()) return;
  reading?.abort();
  reading = new AbortController();
  const config = { ...operation.config, signal: reading.signal };
  busy.value = true;
  failed.value = false;
  record.value = undefined;
  try {
    const [item, log] = await Promise.all([
      getCustomer(id, config),
      getFollowUpPage(
        { customerId: id, page: currentPage, pageSize: 5 },
        config,
      ),
    ]);
    if (!active()) return;
    record.value = item;
    history.value = log.items;
    total.value = log.total;
    page.value = currentPage;
  } catch {
    if (active()) failed.value = true;
  } finally {
    if (active()) {
      reading = undefined;
      busy.value = false;
    }
  }
}

function refresh(id: string) {
  if (!operation.isCurrent() || record.value?.id !== id) return;
  emit('updated');
  void load(id);
}

async function convert() {
  const item = record.value;
  const active = operation.bindTarget();
  if (
    !item ||
    item.stage !== 'LEAD' ||
    !active() ||
    converting.value ||
    !can('customer:convert')
  )
    return;
  converting.value = true;
  try {
    const names = item.contacts.map((contact) => contact.name).join(', ');
    const confirmed = await confirm({
      content: $t('crm.convertPrompt', [
        item.name,
        names === '' ? $t('crm.none') : names,
      ]),
    }).then(
      () => true,
      () => false,
    );
    if (!active() || !confirmed) return;
    modal.lock();
    await convertCustomer(
      { id: item.id, version: item.version },
      operation.config,
    );
    if (!active()) return;
    ElMessage.success($t('crm.success'));
    refresh(item.id);
  } finally {
    modal.unlock();
    converting.value = false;
  }
}
const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  async onOpenChange(open) {
    operation.changeTarget();
    if (!open) {
      reading?.abort();
      reading = undefined;
      busy.value = false;
      record.value = undefined;
      return;
    }
    const { id, convertNow } = modal.getData<{
      convertNow: boolean;
      id: string;
    }>();
    await load(id);
    if (convertNow && record.value?.id === id) await convert();
  },
});
function reload() {
  void load(modal.getData<{ id: string }>().id);
}
</script>
<template>
  <Modal
    :loading="busy"
    :title="$t('crm.details')"
    class="w-[min(900px,calc(100vw-2rem))]"
    :show-confirm-button="false"
    :show-cancel-button="false"
  >
    <Editor @success="refresh" />
    <div class="space-y-5">
      <div v-if="failed" class="flex flex-col items-start gap-3">
        <ElAlert type="error" :closable="false" :title="$t('crm.failure')" />
        <ElButton @click="reload">{{ $t('crm.retry') }}</ElButton>
      </div>
      <p v-else-if="busy">{{ $t('crm.load') }}</p>
      <template v-else-if="record">
        <Descriptions />
        <div class="flex items-center justify-between border-t pt-4">
          <h3 class="text-base font-medium">{{ $t('crm.contacts') }}</h3>
          <TableAction
            v-if="can('contact:create')"
            :actions="[
              {
                label: $t('crm.newContact'),
                auth: ['crm:contact:create'],
                type: 'primary',
                onClick: () => edit({ kind: 'newContact', record: record! }),
              },
            ]"
          />
        </div>
        <ElTable
          :data="record.contacts"
          :empty-text="$t('crm.noRecords')"
          max-height="210"
        >
          <ElTableColumn prop="name" :label="$t('crm.contactName')" />
          <ElTableColumn prop="contactMethod" :label="$t('crm.method')" />
          <ElTableColumn v-if="can('contact:update')" width="160" align="right">
            <template #default="{ row }">
              <TableAction
                v-if="record"
                :actions="[
                  {
                    type: 'text',
                    label: $t('crm.editContact'),
                    auth: ['crm:contact:update'],
                    onClick: () =>
                      edit({
                        kind: 'editContact',
                        record: record!,
                        contact: row,
                      }),
                  },
                ]"
              />
            </template>
          </ElTableColumn>
        </ElTable>
        <h3 class="text-base font-medium">{{ $t('crm.history') }}</h3>
        <ElEmpty
          v-if="history.length === 0"
          :image-size="48"
          :description="$t('crm.noRecords')"
        />
        <ElTimeline v-else>
          <ElTimelineItem
            v-for="note in history"
            :key="note.id"
            :timestamp="formatDateTime(note.createTime)"
            placement="top"
          >
            <p class="mb-1 whitespace-pre-wrap break-all">{{ note.content }}</p>
            <p class="text-muted-foreground text-sm">
              {{ $t('crm.appointment') }}
              {{
                note.nextFollowDate === null
                  ? $t('crm.stop')
                  : note.nextFollowDate
              }}
            </p>
          </ElTimelineItem>
        </ElTimeline>
        <ElPagination
          v-if="total > 5"
          :current-page="page"
          :total="total"
          :page-size="5"
          layout="prev,pager,next"
          @current-change="load(record.id, $event)"
        />
      </template>
    </div>
    <template #footer>
      <div
        v-if="record"
        class="flex flex-wrap justify-end gap-2 [&_.el-button]:ml-0"
      >
        <ElButton @click="reload">{{ $t('crm.retry') }}</ElButton>
        <ElButton
          v-if="can('follow-up:create')"
          type="primary"
          @click="edit({ kind: 'follow', record })"
        >
          {{ $t('crm.follow') }}
        </ElButton>
        <ElButton
          v-if="record.stage === 'LEAD' && can('customer:convert')"
          :loading="converting"
          @click="convert"
        >
          {{ $t('crm.convert') }}
        </ElButton>
        <ElButton
          v-if="record.stage === 'CUSTOMER' && can('receivable:create')"
          @click="edit({ kind: 'register', record })"
        >
          {{ $t('crm.register') }}
        </ElButton>
        <ElButton
          v-if="can('customer:update')"
          @click="edit({ kind: 'edit', record })"
        >
          {{ $t('crm.edit') }}
        </ElButton>
      </div>
    </template>
  </Modal>
</template>
