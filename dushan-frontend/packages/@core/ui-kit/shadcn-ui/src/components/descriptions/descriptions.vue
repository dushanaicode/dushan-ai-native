<script setup lang="ts">
import type { CSSProperties } from 'vue';

import type { DescriptionsProps } from './types';

import { computed, useSlots } from 'vue';

import { cn } from '@vben-core/shared/utils';

import DescriptionsRow from './descriptions-row.vue';
import {
  calcRows,
  normalizeItems,
  resolveColumn,
  useScreens,
} from './use-descriptions';

defineOptions({ name: 'VbenDescriptions' });

const props = withDefaults(defineProps<DescriptionsProps>(), {
  bordered: false,
  class: undefined,
  colon: true,
  column: undefined,
  contentStyle: undefined,
  extra: undefined,
  items: () => [],
  labelStyle: undefined,
  layout: 'horizontal',
  size: 'middle',
  title: undefined,
});

const slots = useSlots();
const screens = useScreens();

const mergedColumn = computed(() => resolveColumn(props.column, screens.value));
const mergedItems = computed(() => normalizeItems(props.items, screens.value));
const rows = computed(() => calcRows(mergedItems.value, mergedColumn.value));

const isHorizontalBordered = computed(
  () => props.bordered && props.layout !== 'vertical',
);

function normalizeWidth(width: CSSProperties['width']): string | undefined {
  if (width === undefined || width === '') return undefined;
  return typeof width === 'number' ? `${width}px` : width;
}

const labelColWidths = computed<Array<string | undefined>>(() => {
  if (!isHorizontalBordered.value) return [];
  const defaultWidth = normalizeWidth(props.labelStyle?.width);
  const widths: Array<string | undefined> = Array.from(
    { length: mergedColumn.value },
    () => defaultWidth,
  );
  for (const row of rows.value) {
    let colOffset = 0;
    for (const item of row) {
      const itemWidth = normalizeWidth(item.labelStyle?.width);
      if (
        itemWidth !== undefined &&
        colOffset < mergedColumn.value &&
        widths[colOffset] === defaultWidth
      ) {
        widths[colOffset] = itemWidth;
      }
      colOffset += item.span ?? 1;
    }
  }
  return widths;
});

const hasLabelWidth = computed(() =>
  labelColWidths.value.some((width) => width !== undefined),
);

const hasHeader = computed(
  () => !!props.title || !!props.extra || !!slots.title || !!slots.extra,
);

const tableClass = computed(() =>
  cn(
    'w-full border-collapse text-sm',
    hasLabelWidth.value ? 'table-fixed' : 'table-auto',
    // 非边框模式下，去掉最后一行的底部间距
    !props.bordered && '[&>tbody>tr:last-child>td]:pb-0',
  ),
);
</script>

<template>
  <div :class="cn('min-w-0', props.class)">
    <div v-if="hasHeader" class="mb-5 flex items-center justify-between gap-4">
      <div class="text-base font-semibold text-foreground">
        <slot name="title">{{ title }}</slot>
      </div>
      <div class="text-foreground">
        <slot name="extra">{{ extra }}</slot>
      </div>
    </div>

    <table :class="tableClass">
      <colgroup v-if="hasLabelWidth">
        <template
          v-for="(labelWidth, colIndex) in labelColWidths"
          :key="colIndex"
        >
          <col :style="labelWidth ? { width: labelWidth } : undefined" />
          <col />
        </template>
      </colgroup>
      <tbody>
        <DescriptionsRow
          v-for="(row, index) in rows"
          :key="index"
          :row="row"
          :vertical="layout === 'vertical'"
          :bordered="bordered"
          :colon="colon"
          :label-no-wrap="isHorizontalBordered && !hasLabelWidth"
          :size="size"
          :label-style="labelStyle"
          :content-style="contentStyle"
        />
      </tbody>
    </table>
  </div>
</template>
