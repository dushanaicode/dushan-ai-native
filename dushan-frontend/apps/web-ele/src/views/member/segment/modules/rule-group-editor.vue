<script lang="ts" setup>
import type {
  SegmentConditionDraft,
  SegmentOperator,
  SegmentRuleGroupDraft,
} from '../rule-schema';

import { computed } from 'vue';

import {
  ElButton,
  ElDatePicker,
  ElInput,
  ElInputNumber,
  ElOption,
  ElOptionGroup,
  ElRadioButton,
  ElRadioGroup,
  ElSelect,
} from 'element-plus';

import { DICT_TYPE } from '#/constants/dict-types';
import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';

import {
  createDefaultCondition,
  createEmptyRuleGroup,
  defaultValueFor,
  getAllowedOperators,
  getSegmentFieldMeta,
  isListOperator,
  isNullOperator,
  MAX_RULE_DEPTH,
  SEGMENT_FIELDS,
  SEGMENT_OPERATOR_LABELS,
} from '../rule-schema';

export interface SegmentReferenceOptions {
  groups: Array<{ label: string; value: string }>;
  levels: Array<{ label: string; value: string }>;
  tags: Array<{ label: string; value: string }>;
}

defineOptions({ name: 'MemberSegmentRuleGroupEditor' });

const props = withDefaults(
  defineProps<{
    depth?: number;
    references: SegmentReferenceOptions;
  }>(),
  { depth: 0 },
);

const emit = defineEmits<{ remove: [] }>();
const group = defineModel<SegmentRuleGroupDraft>('group', { required: true });

const dictionary = useDictionary();

const fieldGroups = computed(() => {
  const grouped = new Map<string, (typeof SEGMENT_FIELDS)[number][]>();
  for (const meta of SEGMENT_FIELDS) {
    const bucket = grouped.get(meta.group);
    if (bucket) {
      bucket.push(meta);
    } else {
      grouped.set(meta.group, [meta]);
    }
  }
  return [...grouped.entries()].map(([label, items]) => ({ items, label }));
});

const statusOptions = computed(() =>
  dictionary.getDictOptions(DICT_TYPE.COMMON_STATUS, 'number'),
);
const sexOptions = computed(() =>
  dictionary.getDictOptions(DICT_TYPE.SYSTEM_USER_SEX, 'number'),
);
const terminalOptions = computed(() =>
  dictionary.getDictOptions(DICT_TYPE.TERMINAL, 'number'),
);

function getNumericSelectOptions(field: string) {
  if (field === 'status') return statusOptions.value;
  if (field === 'sex') return sexOptions.value;
  if (field === 'register_terminal') return terminalOptions.value;
  return null;
}

function getIdSelectOptions(field: string) {
  if (field === 'level_id') return props.references.levels;
  if (field === 'group_id') return props.references.groups;
  if (field === 'tag_ids') return props.references.tags;
  return [];
}

function addCondition() {
  group.value.conditions.push(createDefaultCondition());
}

function removeCondition(index: number) {
  group.value.conditions.splice(index, 1);
}

function addSubGroup() {
  if (props.depth >= MAX_RULE_DEPTH) return;
  const subGroup = createEmptyRuleGroup(
    group.value.logicalOperator === 'and' ? 'or' : 'and',
  );
  subGroup.conditions.push(createDefaultCondition());
  group.value.groups.push(subGroup);
}

function removeSubGroup(index: number) {
  group.value.groups.splice(index, 1);
}

function updateSubGroup(index: number, next: SegmentRuleGroupDraft) {
  group.value.groups[index] = next;
}

function onFieldChange(cond: SegmentConditionDraft, nextField: string) {
  cond.field = nextField;
  const allowed = getAllowedOperators(nextField);
  const nextOperator = allowed.includes(cond.operator)
    ? cond.operator
    : allowed[0];
  cond.operator = nextOperator;
  cond.value = defaultValueFor(nextField, nextOperator);
}

function onOperatorChange(
  cond: SegmentConditionDraft,
  nextOperator: SegmentOperator,
) {
  const prevNullCheck = isNullOperator(cond.operator);
  const prevList = isListOperator(cond.operator);
  cond.operator = nextOperator;
  if (
    prevNullCheck !== isNullOperator(nextOperator) ||
    prevList !== isListOperator(nextOperator)
  ) {
    cond.value = defaultValueFor(cond.field, nextOperator);
  }
}

function getFieldKind(field: string) {
  return getSegmentFieldMeta(field).kind;
}
</script>

<template>
  <div
    class="border-border bg-card/50 flex flex-col gap-3 rounded-md border p-3"
  >
    <div class="flex flex-wrap items-center justify-between gap-2">
      <div class="flex items-center gap-2">
        <span class="text-muted-foreground text-xs font-medium">
          {{
            depth === 0
              ? $t('page.member.rule.root')
              : $t('page.member.rule.subgroup', [depth])
          }}
        </span>
        <ElRadioGroup v-model="group.logicalOperator" size="small">
          <ElRadioButton value="and">
            {{ $t('page.member.rule.and') }}
          </ElRadioButton>
          <ElRadioButton value="or">
            {{ $t('page.member.rule.or') }}
          </ElRadioButton>
        </ElRadioGroup>
      </div>

      <div class="flex flex-wrap items-center gap-2">
        <ElButton size="small" type="primary" plain @click="addCondition">
          {{ $t('page.member.rule.addCondition') }}
        </ElButton>
        <ElButton
          :disabled="depth >= MAX_RULE_DEPTH"
          size="small"
          plain
          @click="addSubGroup"
        >
          {{ $t('page.member.rule.addGroup') }}
        </ElButton>
        <ElButton
          v-if="depth > 0"
          size="small"
          type="danger"
          plain
          @click="emit('remove')"
        >
          {{ $t('page.member.rule.deleteGroup') }}
        </ElButton>
      </div>
    </div>

    <div
      v-if="group.conditions.length === 0 && group.groups.length === 0"
      class="text-muted-foreground rounded border border-dashed px-3 py-2 text-xs"
    >
      {{ $t('page.member.rule.empty') }}
    </div>

    <div
      v-for="(cond, index) in group.conditions"
      :key="cond.uid"
      class="grid grid-cols-1 items-center gap-2 md:grid-cols-[180px_140px_minmax(0,1fr)_auto]"
    >
      <ElSelect
        :model-value="cond.field"
        filterable
        :placeholder="$t('page.member.rule.field')"
        size="small"
        @update:model-value="onFieldChange(cond, $event)"
      >
        <ElOptionGroup
          v-for="section in fieldGroups"
          :key="section.label"
          :label="$t(section.label)"
        >
          <ElOption
            v-for="item in section.items"
            :key="item.field"
            :label="$t(item.label)"
            :value="item.field"
          />
        </ElOptionGroup>
      </ElSelect>

      <ElSelect
        :model-value="cond.operator"
        :placeholder="$t('page.member.rule.operator')"
        size="small"
        @update:model-value="onOperatorChange(cond, $event)"
      >
        <ElOption
          v-for="op in getAllowedOperators(cond.field)"
          :key="op"
          :label="$t(SEGMENT_OPERATOR_LABELS[op])"
          :value="op"
        />
      </ElSelect>

      <div class="min-w-0">
        <span
          v-if="isNullOperator(cond.operator)"
          class="text-muted-foreground text-xs"
        >
          {{ $t('page.member.rule.noValue') }}
        </span>

        <template v-else-if="getFieldKind(cond.field) === 'number'">
          <ElSelect
            v-if="getNumericSelectOptions(cond.field)"
            v-model="cond.value"
            :multiple="isListOperator(cond.operator)"
            class="w-full"
            clearable
            collapse-tags
            :placeholder="$t('page.member.rule.value')"
            size="small"
          >
            <ElOption
              v-for="opt in getNumericSelectOptions(cond.field)"
              :key="String(opt.value)"
              :label="opt.label"
              :value="opt.value"
            />
          </ElSelect>
          <ElSelect
            v-else-if="isListOperator(cond.operator)"
            v-model="cond.value"
            allow-create
            class="w-full"
            default-first-option
            filterable
            multiple
            :placeholder="$t('page.member.rule.addInteger')"
            size="small"
          />
          <ElInputNumber
            v-else
            v-model="cond.value as number | undefined"
            class="w-full"
            controls-position="right"
            :placeholder="$t('page.member.rule.integer')"
            :precision="0"
            size="small"
          />
        </template>

        <template v-else-if="getFieldKind(cond.field) === 'id'">
          <ElSelect
            v-if="
              cond.field !== 'area_id' &&
              getIdSelectOptions(cond.field).length > 0
            "
            v-model="cond.value"
            :multiple="isListOperator(cond.operator)"
            class="w-full"
            clearable
            collapse-tags
            filterable
            :placeholder="$t('page.member.rule.select')"
            size="small"
          >
            <ElOption
              v-for="opt in getIdSelectOptions(cond.field)"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </ElSelect>
          <ElSelect
            v-else-if="isListOperator(cond.operator)"
            v-model="cond.value"
            allow-create
            class="w-full"
            default-first-option
            filterable
            multiple
            :placeholder="$t('page.member.rule.addId')"
            size="small"
          />
          <ElInput
            v-else
            v-model="cond.value as string"
            clearable
            inputmode="numeric"
            :placeholder="$t('page.member.rule.id')"
            size="small"
          />
        </template>

        <template v-else-if="getFieldKind(cond.field) === 'array'">
          <ElSelect
            v-model="cond.value"
            :allow-create="getIdSelectOptions(cond.field).length === 0"
            :multiple="isListOperator(cond.operator)"
            class="w-full"
            clearable
            collapse-tags
            default-first-option
            filterable
            :placeholder="$t('page.member.rule.selectTag')"
            size="small"
          >
            <ElOption
              v-for="opt in getIdSelectOptions(cond.field)"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </ElSelect>
        </template>

        <template v-else-if="getFieldKind(cond.field) === 'date'">
          <ElDatePicker
            v-model="cond.value as string | undefined"
            class="w-full"
            clearable
            format="YYYY-MM-DD"
            :placeholder="$t('page.member.user.birthdayPlaceholder')"
            size="small"
            type="date"
            value-format="YYYY-MM-DD"
          />
        </template>

        <template v-else-if="getFieldKind(cond.field) === 'datetime'">
          <ElDatePicker
            v-model="cond.value as string | undefined"
            class="w-full"
            clearable
            format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('page.member.rule.dateTime')"
            size="small"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
          />
        </template>

        <template v-else>
          <ElSelect
            v-if="isListOperator(cond.operator)"
            v-model="cond.value"
            allow-create
            class="w-full"
            default-first-option
            filterable
            multiple
            :placeholder="$t('page.member.rule.addText')"
            size="small"
          />
          <ElInput
            v-else
            v-model="cond.value as string"
            clearable
            :placeholder="$t('page.member.rule.text')"
            size="small"
          />
        </template>
      </div>

      <ElButton size="small" type="danger" text @click="removeCondition(index)">
        {{ $t('page.member.rule.remove') }}
      </ElButton>
    </div>

    <div v-if="group.groups.length > 0" class="flex flex-col gap-3 pl-4">
      <MemberSegmentRuleGroupEditor
        v-for="(child, childIndex) in group.groups"
        :key="child.uid"
        :depth="depth + 1"
        :group="child"
        :references="references"
        @remove="removeSubGroup(childIndex)"
        @update:group="(next) => updateSubGroup(childIndex, next)"
      />
    </div>
  </div>
</template>
