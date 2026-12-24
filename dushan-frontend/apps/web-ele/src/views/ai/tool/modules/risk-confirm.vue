<script lang="ts" setup>
import type { Review } from '../data';

import { computed, h, ref, watch } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton, ElCheckbox } from 'element-plus';

import { useDescription } from '#/components';
import { $t } from '#/locales';

import { fieldLabel, policy, reason, routeName } from '../data';

const props = defineProps<{ busy: boolean; draft: Review }>();
const emit = defineEmits<{
  openChange: [open: boolean];
  save: [acknowledged: string[]];
}>();
const checked = ref<string[]>([]);
const count = computed(() => props.draft.risks.length);
const [Modal, modal] = useVbenModal({
  openAutoFocus: true,
  onOpenChange(open) {
    emit('openChange', open);
    checked.value = [];
  },
  onBeforeClose: () => !props.busy,
});
watch(
  () => props.draft,
  () => {
    checked.value = [];
  },
  { flush: 'sync' },
);
defineExpose({ open: () => modal.open(), close: () => modal.close() });
const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: 1,
    labelStyle: { width: '126px' },
  },
});
function useDetailSchema(row: Review['risks'][number]) {
  const grant = props.draft.grants.find((g) => g.routeKey === row.routeKey)!;
  return [
    {
      label: $t('ai.route'),
      content: () => h('div', [h('code', row.routeKey), h('div', policy(row))]),
    },
    {
      label: $t('ai.advice'),
      content: () => h('span', { class: 'text-destructive' }, reason(row)),
    },
    {
      label: $t('ai.fields'),
      content: grant.resultFields.map((field) => fieldLabel(field)).join(', '),
    },
  ];
}
const changes = computed(() =>
  props.draft.changes.map((item) => ({
    label:
      item.write && item.kind === 'remove'
        ? `${$t('ai.remove')} ${$t('ai.writeRemoved')}`
        : $t(`ai.${item.kind}`),
    content: () =>
      h('div', [
        h('code', item.key),
        h('div', { class: 'text-muted-foreground text-xs' }, [
          item.before.length > 0
            ? item.before.map((field) => fieldLabel(field)).join(', ')
            : '—',
          ' → ',
          item.after.length > 0
            ? item.after.map((field) => fieldLabel(field)).join(', ')
            : '—',
        ]),
      ]),
  })),
);
</script>

<template>
  <Modal
    class="w-[min(720px,calc(100vw-2rem))]"
    :show-cancel-button="false"
    :show-confirm-button="false"
    :title="count ? $t('ai.riskTitle', [count]) : $t('ai.review')"
  >
    <div class="flex flex-col gap-3 wrap-anywhere">
      <ElAlert
        v-if="count"
        type="error"
        show-icon
        :closable="false"
        :title="$t('ai.riskTitle', [count])"
        :description="$t('ai.riskExplain')"
      />
      <ElAlert
        v-if="draft.grants.length === 0"
        type="error"
        :closable="false"
        :title="$t('ai.clearWarning')"
      />

      <section
        v-for="row in draft.risks"
        :key="row.routeKey"
        class="flex flex-col gap-2"
      >
        <span class="text-base font-medium">
          {{ routeName(row) }} ·
          {{
            $t(
              `ai.${
                draft.changes.find((c) => c.key === row.routeKey)?.kind ??
                'unchanged'
              }`,
            )
          }}
        </span>
        <Descriptions :schema="useDetailSchema(row)" />
        <ElCheckbox
          :model-value="checked.includes(row.routeKey)"
          @change="
            checked = $event
              ? [...checked, row.routeKey]
              : checked.filter((key) => key !== row.routeKey)
          "
          :disabled="busy"
        >
          {{ $t('ai.ack') }}
        </ElCheckbox>
      </section>
      <h3 class="text-base font-medium">
        {{ $t('ai.diff', [draft.changes.length]) }}
      </h3>
      <Descriptions :schema="changes" />
    </div>
    <template #footer>
      <ElButton :disabled="busy" @click="modal.close()">
        {{ $t('ai.cancel') }}
      </ElButton>
      <ElButton
        :type="count || draft.grants.length === 0 ? 'danger' : 'primary'"
        :disabled="checked.length !== count || draft.changes.length === 0"
        :loading="busy"
        @click="emit('save', [...checked])"
      >
        {{ count ? $t('ai.saveRisk', [count]) : $t('ai.save') }}
      </ElButton>
    </template>
  </Modal>
</template>
