<script setup lang="ts">
import { computed, ref, watch } from 'vue';

import { VbenLoading } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElButton, ElEmpty } from 'element-plus';

const props = withDefaults(
  defineProps<{
    allow?: string;
    allowFullscreen?: boolean;
    emptyText?: string;
    errorText?: string;
    height?: number | string;
    loadingText?: string;
    referrerPolicy?: ReferrerPolicy;
    sandbox?: string;
    showLoading?: boolean;
    src?: string;
    title?: string;
    width?: number | string;
  }>(),
  {
    src: '',
    title: 'iframe',
    width: '100%',
    height: '100%',
    showLoading: true,
    referrerPolicy: 'no-referrer',
    loadingText: undefined,
    errorText: undefined,
    emptyText: undefined,
    sandbox: undefined,
    allow: undefined,
  },
);
const emit = defineEmits<{
  error: [event: Event];
  load: [event: Event];
  reload: [];
}>();
const loading = ref(false);
const failed = ref(false);
const revision = ref(0);
const href = computed(() => {
  if (!props.src) return '';
  const url = new URL(props.src, window.location.origin);
  if (
    !['http:', 'https:'].includes(url.protocol) ||
    url.username ||
    url.password
  )
    throw new TypeError('内嵌地址必须是HTTP(S) URL');
  return url.href;
});
watch(
  href,
  () => {
    loading.value = !!href.value;
    failed.value = false;
  },
  { immediate: true },
);
function reload() {
  revision.value += 1;
  loading.value = true;
  failed.value = false;
  emit('reload');
}
function loaded(event: Event) {
  loading.value = false;
  failed.value = false;
  emit('load', event);
}
function error(event: Event) {
  loading.value = false;
  failed.value = true;
  emit('error', event);
}
defineExpose({ reload });
</script>

<template>
  <div
    class="relative min-h-0 overflow-hidden rounded-md border"
    :style="{
      width: typeof width === 'number' ? `${width}px` : width,
      height: typeof height === 'number' ? `${height}px` : height,
    }"
  >
    <ElEmpty
      v-if="!href"
      :description="emptyText ?? $t('utils.iframe.empty')"
    />
    <template v-else>
      <iframe
        :key="`${href}-${revision}`"
        :src="href"
        :title="title"
        :sandbox="sandbox"
        :allow="allow"
        :allowfullscreen="allowFullscreen"
        :referrerpolicy="referrerPolicy"
        class="h-full w-full border-0"
        @load="loaded"
        @error="error"
      ></iframe>
      <VbenLoading
        v-if="showLoading && loading"
        spinning
        role="status"
        :text="loadingText ?? $t('utils.iframe.loading')"
      />
      <ElEmpty
        v-if="failed"
        :description="errorText ?? $t('utils.iframe.failed')"
        class="bg-background absolute inset-0"
      >
        <ElButton @click="reload">
          <span>{{ $t('utils.iframe.reload') }}</span>
        </ElButton>
      </ElEmpty>
    </template>
  </div>
</template>
