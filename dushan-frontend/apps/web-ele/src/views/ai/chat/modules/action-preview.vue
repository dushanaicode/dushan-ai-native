<script lang="ts" setup>
import type { AiChatApi } from '#/api/ai/chat';

import { computed, h } from 'vue';

import { ElAlert, ElCollapse, ElCollapseItem, ElTag } from 'element-plus';

import { useDescription } from '#/components';
import { $t } from '#/locales';

type Field = AiChatApi.Proposal['preview'][number];
const props = defineProps<{
  action: AiChatApi.Action;
  technical: boolean;
}>();
const [Descriptions] = useDescription({
  componentProps: {
    bordered: true,
    column: 1,
    labelStyle: { width: '120px' },
  },
});

function displayValue(field: Field): string {
  // Decode string literals only. Numeric literals keep their exact digits.
  if (field.valueText !== null) return field.valueText;
  return field.value.startsWith('"') ? JSON.parse(field.value) : field.value;
}

const visibleLimit = 20;

function marker(label: string) {
  return h(ElTag, { type: 'info' }, () => h('em', { class: 'italic' }, label));
}

function isStructured(field: Field) {
  return field.value.startsWith('{') || field.value.startsWith('[{');
}

function newValue(field: Field) {
  if (field.value === 'null')
    return marker($t(field.unchanged ? 'ai.notSet' : 'ai.clearValue'));
  if (field.value === '""') return marker($t('ai.emptyText'));
  return h('span', { class: 'whitespace-pre-wrap' }, displayValue(field));
}

function businessFields(unchanged: boolean) {
  return props.action.preview
    .filter((field) => !field.technical && field.unchanged === unchanged)
    .map((field) => ({
      label: field.label,
      content: () => {
        const next = newValue(field);
        if (unchanged || field.currentText === null) return next;
        return h('span', { class: 'whitespace-pre-wrap' }, [
          field.currentText === ''
            ? marker($t('ai.emptyText'))
            : field.currentText,
          ' → ',
          next,
        ]);
      },
    }));
}

const changes = computed(() => businessFields(false));
const unchangedWrites = computed(() => businessFields(true));
const technicalSchema = computed(() =>
  props.action.preview.map((field) => ({
    label: field.label,
    content: () => [
      h('code', { class: 'text-muted-foreground block' }, field.field),
      field.technical ? newValue(field) : null,
      isStructured(field)
        ? h('code', { class: 'whitespace-pre-wrap break-all' }, field.value)
        : null,
      ...field.references.map(({ id, name }) =>
        h('div', [
          name,
          h('code', { class: 'text-muted-foreground ml-2' }, id),
        ]),
      ),
    ],
  })),
);
</script>

<template>
  <div
    v-if="action.targets.length > 0"
    class="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-base font-semibold"
  >
    <span>{{ $t('ai.changeTargets') }}</span>
    <span
      v-for="(target, index) in action.targets.slice(0, visibleLimit)"
      :key="index"
      class="text-primary"
    >
      <template v-if="target.name !== null">
        <span>{{ target.name }}</span>
        <code class="text-muted-foreground ml-2 text-sm font-normal">{{
          target.id
        }}</code>
      </template>
      <template v-else>{{ target.id }}</template>
    </span>
    <span v-if="action.targetCount > visibleLimit">
      {{ $t('ai.targetTotal', [action.targetCount - visibleLimit]) }}
    </span>
  </div>
  <ElAlert
    v-if="action.targets.some((target) => target.name === null)"
    :title="$t('ai.missingTargetName')"
    type="warning"
    show-icon
    :closable="false"
  />
  <slot></slot>
  <template v-if="changes.length > 0">
    <h4 class="font-semibold">{{ $t('ai.willChange') }}</h4>
    <Descriptions :schema="changes" />
  </template>
  <template v-if="unchangedWrites.length > 0">
    <h4 class="font-semibold">{{ $t('ai.unchangedWrites') }}</h4>
    <ElAlert
      :title="$t('ai.overwriteWarning')"
      type="warning"
      show-icon
      :closable="false"
    />
    <Descriptions :schema="unchangedWrites" />
  </template>
  <ElCollapse v-if="technical">
    <ElCollapseItem :title="$t('ai.technical')">
      <code>{{ action.routeKey }}</code>
      <div v-for="(target, index) in action.targets" :key="index">
        {{ target.label }} {{ target.name }}
        <code class="text-muted-foreground">{{ target.id }}</code>
      </div>
      <Descriptions :schema="technicalSchema" />
    </ElCollapseItem>
  </ElCollapse>
</template>
