<script lang="ts" setup>
import type { UploadFile, UploadRawFile } from 'element-plus';

import type { SystemUserApi } from '#/api/system/user';

import { ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { downloadFileFromBlobPart } from '@vben/utils';

import { ElAlert, ElButton, ElMessage, ElSwitch, ElUpload } from 'element-plus';

import { importUser, importUserTemplate } from '#/api/system/user';
import { useSessionOperation } from '#/services/session/operation';

const emit = defineEmits<{
  success: [];
}>();

const operation = useSessionOperation();

const uploadRef = ref<InstanceType<typeof ElUpload>>();
const file = ref<UploadRawFile>();
const updateSupport = ref(false);
const importResult = ref<SystemUserApi.UserImportRespVO>();

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const isCurrent = operation.bindTarget();
    if (!isCurrent()) return;
    if (importResult.value) {
      modalApi.close();
      return;
    }

    if (!file.value) {
      ElMessage.warning($t('page.system.user.selectFile'));
      return;
    }

    modalApi.lock();
    try {
      const result = await importUser(
        file.value,
        updateSupport.value,
        operation.config,
      );
      if (!isCurrent()) return;
      importResult.value = result;
      ElMessage.success($t('page.system.user.importComplete'));
      emit('success');
    } finally {
      modalApi.unlock();
    }
  },
  onOpenChange(isOpen) {
    operation.changeTarget();
    if (!isOpen) {
      file.value = undefined;
      updateSupport.value = false;
      importResult.value = undefined;
      uploadRef.value?.clearFiles();
    }
  },
});

function onChange(upload: UploadFile) {
  const rawFile = upload.raw;
  if (!rawFile) return;
  const isExcel = rawFile.name.toLowerCase().endsWith('.xlsx');
  const isLt10M = rawFile.size / 1024 / 1024 < 10;

  if (!isExcel) {
    ElMessage.error($t('page.system.user.xlsxOnly'));
    file.value = undefined;
    uploadRef.value?.clearFiles();
    return;
  }
  if (!isLt10M) {
    ElMessage.error($t('ui.formRules.sizeLimit', [10]));
    file.value = undefined;
    uploadRef.value?.clearFiles();
    return;
  }

  file.value = rawFile;
}

function onExceed(files: File[]) {
  const upload = uploadRef.value;
  const rawFile = files[0] as undefined | UploadRawFile;
  if (!upload || !rawFile) {
    file.value = undefined;
    if (upload) {
      upload.clearFiles();
    }
    ElMessage.error($t('page.system.user.replaceFailed'));
    return;
  }
  file.value = undefined;
  upload.clearFiles();
  rawFile.uid = Date.now();
  upload.handleStart(rawFile);
}

function onRemove() {
  file.value = undefined;
}

async function downloadTemplate() {
  const data = await importUserTemplate();
  downloadFileFromBlobPart({
    fileName: $t('page.system.user.templateFileName'),
    source: data,
  });
}

function formatFailureNames(failureUsernames?: Record<string, string>) {
  if (!failureUsernames) return [];
  return Object.entries(failureUsernames).map(([username, message]) => {
    return $t('page.system.user.importFailure', [username, message]);
  });
}
</script>

<template>
  <Modal
    :confirm-text="
      importResult
        ? $t('ui.widgets.search.close')
        : $t('page.system.user.confirmImport')
    "
    :show-cancel-button="!importResult"
    class="w-1/2"
    :title="$t('page.system.user.importTitle')"
  >
    <div v-if="!importResult" class="space-y-4">
      <ElUpload
        ref="uploadRef"
        :auto-upload="false"
        :limit="1"
        accept=".xlsx"
        drag
        @change="onChange"
        @exceed="onExceed"
        @remove="onRemove"
      >
        <div class="flex flex-col items-center gap-2 py-6">
          <span class="text-base">{{ $t('page.system.user.dropFile') }}</span>
          <span class="text-sm text-gray-500">
            {{ $t('page.system.user.fileHint') }}
          </span>
        </div>
      </ElUpload>

      <div class="flex items-center justify-between">
        <div class="flex items-center gap-2">
          <span>{{ $t('page.system.user.updateExisting') }}</span>
          <ElSwitch v-model="updateSupport" />
        </div>
        <ElButton link type="primary" @click="downloadTemplate">
          {{ $t('page.system.user.downloadTemplate') }}
        </ElButton>
      </div>
    </div>

    <div v-else class="space-y-4">
      <ElAlert
        :closable="false"
        :title="
          $t('page.system.user.importSummary', [
            importResult.createUsernames.length,
            importResult.updateUsernames.length,
            Object.keys(importResult.failureUsernames).length,
          ])
        "
        show-icon
        type="success"
      />

      <ElAlert
        v-if="importResult.createUsernames.length > 0"
        :closable="false"
        :title="
          $t('page.system.user.created', [
            importResult.createUsernames.join($t('page.system.user.separator')),
          ])
        "
        type="success"
      />
      <ElAlert
        v-if="importResult.updateUsernames.length > 0"
        :closable="false"
        :title="
          $t('page.system.user.updated', [
            importResult.updateUsernames.join($t('page.system.user.separator')),
          ])
        "
        type="success"
      />
      <ElAlert
        v-for="item in formatFailureNames(importResult.failureUsernames)"
        :key="item"
        :closable="false"
        :title="item"
        type="error"
      />
    </div>
  </Modal>
</template>
