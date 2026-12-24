<script setup lang="ts">
import type { TipTapPreviewProps } from './types';

import { computed, watch } from 'vue';

import { cn } from '@vben-core/shared/utils';

import { EditorContent, useEditor } from '@tiptap/vue-3';

import { createDefaultTiptapExtensions } from './extensions';

import './style.css';
const props = withDefaults(defineProps<TipTapPreviewProps>(), {
  content: '',
  minHeight: 160,
  safe: true,
});
const contentMinHeight = computed(() =>
  typeof props.minHeight === 'number'
    ? `${props.minHeight}px`
    : props.minHeight,
);
const previewClass = computed(() =>
  cn(
    'vben-tiptap-content',
    'bg-transparent p-0 leading-7 text-foreground',
    props.class,
  ),
);
// useEditor 在组件卸载时销毁 editor。
const editor = useEditor({
  content: props.content,
  editable: false,
  extensions: createDefaultTiptapExtensions({ placeholder: false }),
});
watch(
  () => props.content,
  (content) => {
    editor.value?.commands.setContent(content, { emitUpdate: false });
  },
);
</script>

<template>
  <EditorContent
    v-if="safe"
    :editor="editor"
    :class="previewClass"
    :style="{ minHeight: contentMinHeight }"
  />
  <!-- eslint-disable vue/no-v-html -->
  <div
    v-else
    :class="previewClass"
    :style="{ minHeight: contentMinHeight }"
    v-html="content"
  ></div>
</template>
