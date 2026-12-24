<script lang="ts" setup>
import type { DeptTreeNode } from '../data';

import type { SystemDeptApi } from '#/api/system/dept';

import { computed, onMounted, ref, watch } from 'vue';

import { IconifyIcon } from '@vben/icons';
import { $t } from '@vben/locales';

import { ElAlert, ElButton, ElCard, ElInput, ElTree } from 'element-plus';

import { getSimpleDeptList } from '#/api/system/dept';

import { buildDeptTree } from '../data';

const emit = defineEmits<{
  select: [dept?: SystemDeptApi.DeptSimpleRespVO];
}>();

const filterText = ref('');
const treeRef = ref<InstanceType<typeof ElTree>>();
const loading = ref(false);
const loadError = ref('');
const deptList = ref<DeptTreeNode[]>([]);

const treeProps = {
  children: 'children',
  label: 'name',
};

const emptyText = computed(() =>
  loading.value
    ? $t('page.system.user.loadingDepts')
    : $t('page.system.user.noDepts'),
);

function filterNode(value: string, data: Record<string, unknown>) {
  if (!value) return true;
  const node = data as unknown as DeptTreeNode;
  return node.name.includes(value);
}

async function loadDeptTree() {
  loading.value = true;
  loadError.value = '';
  try {
    deptList.value = buildDeptTree(await getSimpleDeptList());
  } catch (error) {
    deptList.value = [];
    loadError.value =
      error instanceof Error && error.message.trim().length > 0
        ? error.message
        : $t('page.system.user.deptLoadFailed');
  } finally {
    loading.value = false;
  }
}

function onNodeClick(data: DeptTreeNode) {
  emit('select', data);
}

function onSelectAll() {
  treeRef.value?.setCurrentKey(undefined);
  emit('select');
}

onMounted(loadDeptTree);

watch(filterText, (value) => {
  // eslint-disable-next-line unicorn/no-array-callback-reference -- ElTree.filter 接收搜索词。
  treeRef.value?.filter(value);
});
</script>

<template>
  <ElCard class="h-full" shadow="never">
    <template #header>
      <div class="flex items-center justify-between">
        <span class="text-base font-medium">{{
          $t('page.system.dept.entity')
        }}</span>
        <ElButton link type="primary" @click="onSelectAll">
          {{ $t('page.system.user.all') }}
        </ElButton>
      </div>
    </template>

    <ElInput
      v-model="filterText"
      class="mb-3"
      clearable
      :placeholder="$t('ui.formRules.required', [$t('page.system.dept.name')])"
    >
      <template #prefix>
        <IconifyIcon class="size-4" icon="lucide:search" />
      </template>
    </ElInput>

    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mb-3"
      show-icon
      type="error"
    >
      <template #default>
        <ElButton :loading="loading" link type="primary" @click="loadDeptTree">
          {{ $t('socialLogin.retry') }}
        </ElButton>
      </template>
    </ElAlert>

    <ElTree
      ref="treeRef"
      :data="deptList"
      :empty-text="emptyText"
      :expand-on-click-node="false"
      :filter-node-method="filterNode"
      :props="treeProps"
      default-expand-all
      node-key="id"
      @node-click="onNodeClick"
    />
  </ElCard>
</template>
