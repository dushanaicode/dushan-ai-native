<script lang="ts" setup>
import type { SystemMenuApi } from '#/api/system/menu';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';
import { $t } from '@vben/locales';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import { createMenu, getMenu, updateMenu } from '#/api/system/menu';
import { SwitchStatus } from '#/constants/status';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemMenuForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const VALID_MENU_KINDS = new Set<SystemMenuApi.MenuKind>([
  'action',
  'group',
  'iframe',
  'link',
  'page',
]);

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
const loadedAlwaysShow = ref<boolean | undefined>(undefined);
const loadedDataPermission = ref<boolean | undefined>(undefined);
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.menu.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.menu.entity')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-2',
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
});

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  detailReady.value = true;
  loadError.value = '';
  loadedAlwaysShow.value = undefined;
  loadedDataPermission.value = undefined;
  modalApi.setState({ confirmDisabled: false });
}

function isCreatePrefill(
  data: Partial<SystemMenuApi.MenuRespVO & SystemMenuApi.MenuSaveReqVO>,
): boolean {
  if ('id' in data) {
    return false;
  }
  const keys = Object.keys(data);
  return keys.every((key) => key === 'kind' || key === 'parentId');
}

function getCreateValues(
  prefill?: Pick<Partial<SystemMenuApi.MenuSaveReqVO>, 'kind' | 'parentId'>,
) {
  return {
    alwaysShow: true,
    component: undefined,
    componentName: undefined,
    dataPermission: undefined,
    icon: undefined,
    id: undefined,
    keepAlive: true,
    kind: prefill && prefill.kind ? prefill.kind : ('group' as const),
    name: undefined,
    parentId: prefill && prefill.parentId ? prefill.parentId : '0',
    path: undefined,
    permission: undefined,
    sort: 0,
    status: SwitchStatus.ENABLED,
    url: undefined,
    visible: true,
  };
}

function decodeEditMenuDetail(detail: unknown, expectedId: string) {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [$t('page.system.menu.entity')]),
    );
  }
  const record = detail as Partial<SystemMenuApi.MenuRespVO>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    !record.kind ||
    !VALID_MENU_KINDS.has(record.kind) ||
    typeof record.parentId !== 'string' ||
    record.parentId.length === 0 ||
    typeof record.sort !== 'number' ||
    !Number.isFinite(record.sort) ||
    typeof record.status !== 'number' ||
    !Number.isFinite(record.status) ||
    typeof record.visible !== 'boolean'
  ) {
    throw new Error($t('page.system.menu.missingFields'));
  }
  if (
    record.kind === 'page' &&
    (typeof record.alwaysShow !== 'boolean' ||
      typeof record.keepAlive !== 'boolean')
  ) {
    throw new Error($t('page.system.menu.missingSettings'));
  }

  return {
    alwaysShow: record.alwaysShow,
    component: record.component,
    componentName: record.componentName,
    dataPermission: record.dataPermission,
    icon: record.icon,
    id: record.id,
    keepAlive: record.keepAlive,
    kind: record.kind,
    name: record.name,
    parentId: record.parentId,
    path: record.path,
    permission: record.permission,
    sort: record.sort,
    status: record.status,
    url: record.url,
    visible: record.visible,
  };
}

function normalizeMenuData(
  values: SystemMenuApi.MenuSaveReqVO,
  editTargetId: null | string,
): SystemMenuApi.MenuSaveReqVO | undefined {
  if (!VALID_MENU_KINDS.has(values.kind)) {
    ElMessage.error($t('page.system.menu.invalidKind'));
    return undefined;
  }
  if (typeof values.parentId !== 'string' || values.parentId.length === 0) {
    ElMessage.error(
      $t('ui.formRules.selectRequired', [$t('page.system.menu.parent')]),
    );
    return undefined;
  }

  const isDirOrMenu = values.kind === 'group' || values.kind === 'page';
  const isMenu = values.kind === 'page';
  const isButton = values.kind === 'action';
  const isExternal = values.kind === 'link' || values.kind === 'iframe';
  const hasRoute = isDirOrMenu || isExternal;

  if (isMenu && typeof values.alwaysShow !== 'boolean') {
    ElMessage.error($t('page.system.menu.alwaysRequired'));
    return undefined;
  }
  if (isMenu && typeof values.keepAlive !== 'boolean') {
    ElMessage.error($t('page.system.menu.cacheRequired'));
    return undefined;
  }
  if (hasRoute && typeof values.visible !== 'boolean') {
    ElMessage.error($t('page.system.menu.visibilityRequired'));
    return undefined;
  }

  const empty = editTargetId === null ? undefined : null;
  const emptyText = editTargetId === null ? undefined : '';
  const permission =
    (isMenu || isButton) &&
    typeof values.permission === 'string' &&
    values.permission.length > 0
      ? values.permission
      : undefined;

  return {
    alwaysShow: isMenu ? values.alwaysShow : loadedAlwaysShow.value,
    component: isMenu ? (values.component ?? empty) : undefined,
    componentName: isMenu ? (values.componentName ?? empty) : undefined,
    dataPermission: loadedDataPermission.value,
    icon: hasRoute ? (values.icon ?? emptyText) : undefined,
    id: editTargetId === null ? undefined : editTargetId,
    keepAlive: isMenu ? values.keepAlive : true,
    kind: values.kind,
    name: values.name,
    parentId: values.parentId,
    path: hasRoute ? values.path : undefined,
    permission: isMenu || isButton ? (permission ?? emptyText) : undefined,
    sort: values.sort,
    status: values.status,
    url: isExternal ? values.url : undefined,
    visible: hasRoute ? values.visible : true,
  };
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const seq = openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (!isCurrent()) return;
    if (
      mode.value === 'edit' &&
      (!detailReady.value || targetId.value === null)
    ) {
      ElMessage.error(
        loadError.value === ''
          ? $t('page.system.common.notReady', [$t('page.system.menu.entity')])
          : loadError.value,
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    modalApi.lock();
    try {
      const values = (await formApi.getValues()) as SystemMenuApi.MenuSaveReqVO;
      if (!isCurrent()) return;
      const data = normalizeMenuData(
        values,
        mode.value === 'edit' ? targetId.value : null,
      );
      if (!data) {
        return;
      }

      await (mode.value === 'edit'
        ? updateMenu(data, operation.config)
        : createMenu(data, operation.config));
      if (!isCurrent()) return;
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } finally {
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen: boolean) {
    const seq = ++openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (isOpen && !isCurrent()) return;
    if (!isOpen) {
      resetState();
      modalApi.unlock();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemMenuApi.MenuRespVO & SystemMenuApi.MenuSaveReqVO>
      | undefined;

    if (data === null || data === undefined || isCreatePrefill(data)) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues(
        getCreateValues(data === null || data === undefined ? undefined : data),
      );
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    loadedAlwaysShow.value = undefined;
    loadedDataPermission.value = undefined;
    modalApi.setState({ confirmDisabled: true });

    const rawId = data.id;
    if (typeof rawId !== 'string' || rawId.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingDetailId', [
        $t('page.system.menu.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    const editId = rawId.trim();
    targetId.value = editId;
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getMenu(editId);
      if (!isCurrent()) {
        return;
      }
      const decoded = decodeEditMenuDetail(detail, editId);
      loadedAlwaysShow.value = decoded.alwaysShow;
      loadedDataPermission.value = decoded.dataPermission;
      await formApi.setValues(decoded);
      if (!isCurrent()) {
        return;
      }
      detailReady.value = true;
      modalApi.setState({ confirmDisabled: false });
    } catch (error) {
      if (!isCurrent()) {
        return;
      }
      detailReady.value = false;
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.common.loadFailed', [
              $t('page.system.menu.entity'),
            ]);
      const resolved = getErrorMessage(error, fallback).trim();
      loadError.value = resolved.length > 0 ? resolved : fallback;
      modalApi.setState({ confirmDisabled: true });
      notifyError(error, loadError.value);
    } finally {
      if (seq === openSeq) {
        modalApi.unlock();
      }
    }
  },
});
</script>

<template>
  <Modal :title="title">
    <ElAlert
      v-if="loadError"
      :closable="false"
      :title="loadError"
      class="mx-4 mb-3"
      show-icon
      type="error"
    />
    <Form class="mx-4" />
  </Modal>
</template>
