<script setup lang="ts">
import type { FilePorts, FileValue } from '#/components';

import { reactive, ref, watchEffect } from 'vue';

import { ElButton, ElImage, ElTag } from 'element-plus';

import { ImageUpload } from '#/components';
import { fileIds } from '#/components/upload/files';
import { $t } from '#/locales';
import { createFilePorts } from '#/services/file/ports';

const { multiple = false } = defineProps<{ multiple?: boolean }>();
const value = defineModel<FileValue>();
const blocked = defineModel<boolean>('blocked', { required: true });
const pending = ref(0);
// 队列串行上传。选择校验失败时没有文件标识，只能明确放弃。
const failures = reactive(new Set<string | undefined>());
let completedFile: string | undefined;
watchEffect(
  () => {
    blocked.value = pending.value > 0 || failures.size > 0;
  },
  { flush: 'sync' },
);
const source = createFilePorts('public-image');
const ports: FilePorts = {
  resolve: source.resolve,
  async upload(file, context) {
    pending.value++;
    try {
      if (file.size === 0) throw new RangeError($t('product.imagesLimit'));
      return await source.upload(file, context);
    } finally {
      if (context.signal.aborted) {
        pending.value--;
      } else {
        completedFile = JSON.stringify([
          file.name,
          file.type,
          file.size,
          file.lastModified,
        ]);
      }
    }
  },
};
function finish(failed: boolean) {
  if (failed) failures.add(completedFile);
  else if (completedFile !== undefined) failures.delete(completedFile);
  if (completedFile !== undefined) {
    completedFile = undefined;
    pending.value--;
  }
}
function move(index: number, delta: number) {
  const urls = fileIds(value.value);
  urls.splice(index + delta, 0, ...urls.splice(index, 1));
  value.value = urls;
}
function remove(url: string) {
  value.value = multiple
    ? fileIds(value.value).filter((item) => item !== url)
    : undefined;
}
</script>
<template>
  <div class="flex flex-wrap items-center gap-2">
    <div
      v-for="(url, index) of fileIds(value)"
      :key="url"
      class="flex items-center gap-1"
    >
      <ElTag v-if="multiple && index === 0" type="success">
        {{ $t('product.cover') }}
      </ElTag>
      <ElImage
        :src="url"
        class="size-12 rounded"
        fit="cover"
        :preview-src-list="[url]"
        preview-teleported
      />
      <template v-if="multiple">
        <ElButton
          size="small"
          :aria-label="$t('product.previous')"
          :disabled="pending > 0 || index === 0"
          @click="move(index, -1)"
        >
          ←
        </ElButton>
        <ElButton
          size="small"
          :aria-label="$t('product.next')"
          :disabled="pending > 0 || index === fileIds(value).length - 1"
          @click="move(index, 1)"
        >
          →
        </ElButton>
      </template>
      <ElButton text type="danger" :disabled="pending > 0" @click="remove(url)">
        {{ $t('product.remove') }}
      </ElButton>
    </div>
    <ImageUpload
      v-model="value"
      :ports="ports"
      :disabled="pending > 0"
      accept="image/png,image/jpeg,image/gif,image/webp"
      :max-size="2"
      :multiple="multiple"
      :max-number="multiple ? 9 : 1"
      :show-description="false"
      :show-file-list="false"
      @change="finish(false)"
      @error="finish(true)"
    />
    <ElButton
      v-if="failures.size > 0"
      text
      :disabled="pending > 0"
      @click="failures.clear()"
    >
      {{ $t('product.discardUpload') }}
    </ElButton>
  </div>
</template>
