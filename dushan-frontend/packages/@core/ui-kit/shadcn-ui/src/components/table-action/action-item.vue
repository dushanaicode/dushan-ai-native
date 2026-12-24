<script setup lang="ts">
import type { ActionItem } from './types';

import { computed, ref } from 'vue';

import { useSimpleLocale } from '@vben-core/composables';
import { cn } from '@vben-core/shared/utils';

import { Popover, PopoverContent, PopoverTrigger } from '../../ui';
import { VbenButton } from '../button';
import { VbenIcon } from '../icon';
import { resolveActionHandler } from './handler';

const props = defineProps<{ action: ActionItem }>();
const { $t } = useSimpleLocale();

const open = ref(false);
const actionHandler = computed(() => resolveActionHandler(props.action));
const confirmTitle = computed(() =>
  props.action.popConfirm && props.action.popConfirm.title !== undefined
    ? props.action.popConfirm.title
    : $t.value('confirmTitle'),
);
const cancelText = computed(() =>
  props.action.popConfirm && props.action.popConfirm.cancelText !== undefined
    ? props.action.popConfirm.cancelText
    : $t.value('cancel'),
);
const okText = computed(() =>
  props.action.popConfirm && props.action.popConfirm.okText !== undefined
    ? props.action.popConfirm.okText
    : $t.value('confirm'),
);

const buttonClass = computed(() =>
  cn(
    'gap-1',
    props.action.danger && 'text-destructive hover:text-destructive',
    props.action.class,
  ),
);

const variant = computed(() => props.action.variant ?? 'link');
const size = computed(() => props.action.size ?? 'default');

function onClick() {
  if (props.action.disabled || props.action.loading) return;
  actionHandler.value();
}

function onConfirm() {
  open.value = false;
  actionHandler.value();
}

function onCancel() {
  open.value = false;
}
</script>

<template>
  <!-- 气泡确认 -->
  <Popover v-if="action.popConfirm" v-model:open="open">
    <PopoverTrigger as-child>
      <VbenButton
        :class="buttonClass"
        :disabled="action.disabled"
        :loading="action.loading"
        :size="size"
        class="p-2"
        :variant="variant"
      >
        <VbenIcon :icon="action.icon" v-if="action.icon" class="size-4" />
        <span v-if="action.text">{{ action.text }}</span>
      </VbenButton>
    </PopoverTrigger>
    <PopoverContent class="z-popup w-60" side="top">
      <div class="text-foreground mb-3 text-sm">
        {{ confirmTitle }}
      </div>
      <div class="flex justify-end gap-2">
        <VbenButton size="default" variant="outline" @click="onCancel">
          {{ cancelText }}
        </VbenButton>
        <VbenButton
          :variant="action.danger ? 'destructive' : 'default'"
          size="default"
          class="p-2"
          @click="onConfirm"
        >
          {{ okText }}
        </VbenButton>
      </div>
    </PopoverContent>
  </Popover>

  <!-- 普通按钮 -->
  <VbenButton
    v-else
    :class="buttonClass"
    :disabled="action.disabled"
    :loading="action.loading"
    :size="size"
    class="p-2"
    :variant="variant"
    @click="onClick"
  >
    <VbenIcon :icon="action.icon" v-if="action.icon" class="size-4" />
    <span v-if="action.text">{{ action.text }}</span>
  </VbenButton>
</template>
