<script lang="ts" setup>
import type { Property } from '#/api/product/property';

import { computed, ref, shallowRef } from 'vue';

import { ElOption, ElPagination, ElSelect } from 'element-plus';

import { getBrandPage } from '#/api/product/brand';
import { getPropertyPage } from '#/api/product/property';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';

import { useProductOperation } from '../../operation';

const props = defineProps<{
  enabledOnly?: boolean;
  initial?: { id: string; name: string };
  kind: 'brand' | 'property';
}>();
const emit = defineEmits<{ choose: [item: Property] }>();
const model = defineModel<string>();
const { can, config, read, changeTarget, bindTarget, problem } =
  useProductOperation();
const loading = ref(false);
const list = shallowRef<{ id: string; name: string }[]>([]);
const properties = shallowRef<Property[]>([]);
const picked = shallowRef(props.initial);
const page = ref(1);
const total = ref(0);
const search = ref('');
const options = computed(() => {
  const selected = picked.value;
  return selected &&
    selected.id === model.value &&
    !list.value.some((item) => item.id === selected.id)
    ? [selected, ...list.value]
    : list.value;
});
async function load(keyword: string, current: number) {
  changeTarget();
  const active = bindTarget();
  if (!can('product:' + props.kind + ':query')) return;
  search.value = keyword;
  page.value = current;
  loading.value = true;
  list.value = [];
  total.value = 0;
  try {
    const params = {
      page: current,
      pageSize: 10,
      ...(keyword === '' ? {} : { name: keyword }),
    };
    if (props.kind === 'property') {
      const result = await read(() => getPropertyPage(params, config()));
      if (!active()) return;
      properties.value = result.items;
      list.value = result.items;
      total.value = result.total;
    } else {
      const result = await read(() =>
        getBrandPage(
          props.enabledOnly
            ? { ...params, status: SwitchStatus.ENABLED }
            : params,
          config(),
        ),
      );
      if (!active()) return;
      list.value = result.items;
      total.value = result.total;
    }
  } catch (error) {
    if (active() && !problem.value && can('product:' + props.kind + ':query'))
      throw error;
  } finally {
    if (active()) loading.value = false;
  }
}
function choose(id: string | undefined) {
  if (props.kind === 'property') {
    emit('choose', properties.value.find((item) => item.id === id)!);
  } else {
    picked.value = options.value.find((item) => item.id === id);
    model.value = id;
  }
}
</script>
<template>
  <ElSelect
    v-if="can(`product:${kind}:query`)"
    :model-value="model"
    filterable
    remote
    :clearable="kind === 'brand'"
    :placeholder="
      $t(kind === 'brand' ? 'product.brandName' : 'product.chooseProperty')
    "
    :loading="loading"
    :remote-method="(text: string) => load(text, 1)"
    @update:model-value="choose"
  >
    <ElOption
      v-for="option in options"
      :key="option.id"
      :value="option.id"
      :label="option.name"
    />
    <template #empty>
      <p class="p-3 text-center text-sm">
        {{ problem ? problem : $t('product.empty') }}
      </p>
    </template>
    <template #footer>
      <ElPagination
        v-if="total > 10"
        size="small"
        layout="prev, slot, next"
        :current-page="page"
        :total="total"
        :page-size="10"
        @current-change="(next) => load(search, next)"
      >
        {{ page }} / {{ Math.ceil(total / 10) }}
      </ElPagination>
    </template>
  </ElSelect>
  <span v-else>{{ $t('product.denied') }}</span>
</template>
