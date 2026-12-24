<script setup lang="ts">
import type { Category } from '#/api/product/category';

import { computed, onMounted, ref, shallowRef } from 'vue';

import { ElButton, ElTreeSelect } from 'element-plus';

import { getCategoryList } from '#/api/product/category';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';

import { useProductOperation } from '../../operation';

const props = defineProps<{
  editing: boolean;
  initial?: { id: string; name: string };
}>();
const model = defineModel<string>();
const { can, config, read, problem } = useProductOperation();
const categories = shallowRef<Category[]>([]);
const loading = ref(false);
const tree = computed(() => {
  const visible = categories.value.filter(
    (row) => !props.editing || row.status === SwitchStatus.ENABLED,
  );
  return visible
    .filter((row) => row.parentId === '0')
    .map((parent) => ({
      value: parent.id,
      label: parent.name,
      disabled: props.editing,
      children: visible
        .filter((row) => row.parentId === parent.id)
        .map((row) => ({ value: row.id, label: row.name })),
    }));
});
async function load() {
  if (!can('product:category:query')) return;
  loading.value = true;
  try {
    categories.value = await read(() => getCategoryList(config()));
  } catch (error) {
    if (!problem.value && can('product:category:query')) throw error;
  } finally {
    loading.value = false;
  }
}
onMounted(load);
</script>
<template>
  <ElButton v-if="problem" text type="danger" @click="load">
    {{ problem }}
  </ElButton>
  <ElTreeSelect
    v-else-if="can('product:category:query')"
    v-model="model"
    :check-strictly="!editing"
    :clearable="!editing"
    :data="tree"
    :cache-data="initial ? [{ value: initial.id, label: initial.name }] : []"
    :loading="loading"
    :no-data-text="$t('product.empty')"
    filterable
    default-expand-all
  />
  <span v-else>{{ $t('product.denied') }}</span>
</template>
