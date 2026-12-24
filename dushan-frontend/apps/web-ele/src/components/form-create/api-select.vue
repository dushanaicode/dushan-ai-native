<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';

import { z } from '@vben/common-ui';

import { ElOption, ElSelect } from 'element-plus';

import { notifyError } from '#/api/error-feedback';
import { requestClient } from '#/api/request';
import { $t } from '#/locales';

defineOptions({ name: 'NativeApiSelect' });
const props = withDefaults(
  defineProps<{
    apiPath?: string;
    labelField?: string;
    multiple?: boolean;
    valueField?: string;
  }>(),
  {
    apiPath: '',
    labelField: 'name',
    valueField: 'id',
    multiple: false,
  },
);
const model = defineModel<(number | string)[] | number | string>();
const options = ref<{ label: string; value: number | string }[]>([]);
const loading = ref(false);
const hasApiPath = computed(() => props.apiPath.trim().length > 0);
let controller: AbortController | undefined;
watch(
  () => [props.apiPath, props.labelField, props.valueField],
  async () => {
    if (controller) {
      controller.abort();
    }
    const request = new AbortController();
    controller = request;
    options.value = [];
    const apiPath = props.apiPath.trim();
    if (!apiPath) {
      loading.value = false;
      return;
    }
    loading.value = true;
    try {
      if (!/^\/(?:system|infra)\/[\w/-]+$/.test(apiPath))
        throw new Error($t('infraTools.invalidApi'));
      const rows = z
        .array(z.record(z.string(), z.unknown()))
        .parse(await requestClient.get(apiPath, { signal: request.signal }));
      request.signal.throwIfAborted();
      options.value = rows.map((row) => ({
        label: z.string().parse(row[props.labelField]),
        value: z.union([z.string(), z.number()]).parse(row[props.valueField]),
      }));
    } catch (error) {
      if (!request.signal.aborted) notifyError(error);
    } finally {
      if (controller === request) loading.value = false;
    }
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  if (controller) {
    controller.abort();
  }
});
</script>

<template>
  <ElSelect
    v-model="model"
    :disabled="!hasApiPath"
    :multiple="multiple"
    :loading="loading"
    :placeholder="
      hasApiPath ? undefined : $t('utils.formCreate.apiPathRequired')
    "
    filterable
    clearable
    class="w-full"
  >
    <ElOption
      v-for="option in options"
      :key="option.value"
      :value="option.value"
      :label="option.label"
    />
  </ElSelect>
</template>
