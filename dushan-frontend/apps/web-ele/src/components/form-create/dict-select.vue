<script setup lang="ts">
import { computed } from 'vue';

import { ElOption, ElSelect } from 'element-plus';

import { $t } from '#/locales';
import { useDictionary } from '#/services/dictionary/context';

defineOptions({ name: 'NativeDictSelect' });
const props = withDefaults(
  defineProps<{
    dictType?: string;
    multiple?: boolean;
    valueType?: 'number' | 'string';
  }>(),
  {
    dictType: '',
    valueType: 'string',
    multiple: false,
  },
);
const model = defineModel<(number | string)[] | number | string>();
const dictionary = useDictionary();
const hasDictType = computed(() => props.dictType.trim().length > 0);
const options = computed(() => {
  const dictType = props.dictType.trim();
  if (!dictType) {
    return [];
  }
  return dictionary.getDictOptions(dictType, props.valueType);
});
</script>

<template>
  <ElSelect
    v-model="model"
    :disabled="!hasDictType"
    :multiple="multiple"
    :placeholder="
      hasDictType ? undefined : $t('utils.formCreate.dictTypeRequired')
    "
    clearable
    filterable
    class="w-full"
  >
    <ElOption
      v-for="option in options"
      :key="String(option.value)"
      :value="option.value"
      :label="option.label"
    />
  </ElSelect>
</template>
