<script lang="ts" setup>
import type { SystemSocialClientApi } from '#/api/system/social/client';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createSocialClient,
  getSocialClient,
  updateSocialClient,
} from '#/api/system/social/client';
import { SystemUserSocialTypeEnum, UserTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemSocialClientForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

interface SocialClientFormValues extends Omit<
  SystemSocialClientApi.SocialClientSaveReqVO,
  'authConfig'
> {
  authConfigJson?: string;
}

type SocialClientSavePayload = SystemSocialClientApi.SocialClientSaveReqVO;

/** 新建时给出后端契约要求的字段骨架，避免填成旧的驼峰字段被拒绝。 */
const AUTH_CONFIG_TEMPLATE = JSON.stringify(
  {
    credentials: {},
    options: {},
    pkce: false,
    redirect_uri: null,
    scopes: [],
  },
  null,
  2,
);

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.socialClient.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.socialClient.entity')]),
);

function formatAuthConfig(
  authConfig?: SystemSocialClientApi.SocialClientAuthConfig,
) {
  if (!authConfig || Object.keys(authConfig).length === 0) {
    return '{}';
  }
  return JSON.stringify(authConfig, null, 2);
}

function parseAuthConfig(
  rawValue?: string,
): SystemSocialClientApi.SocialClientAuthConfig {
  const value = typeof rawValue === 'string' ? rawValue.trim() : '';
  if (!value) {
    throw new Error($t('page.system.socialClient.configRequired'));
  }

  const parsed: unknown = JSON.parse(value);
  if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
    throw new Error($t('page.system.socialClient.configObject'));
  }

  return parsed as SystemSocialClientApi.SocialClientAuthConfig;
}

function buildSaveData(
  values: SocialClientFormValues,
  isUpdate: boolean,
): SocialClientSavePayload {
  const {
    authConfigJson,
    clientSecret: rawClientSecret,
    id: _id,
    ...rest
  } = values;
  const authConfig = parseAuthConfig(authConfigJson);
  const isWechatEnterprise =
    rest.socialType === SystemUserSocialTypeEnum.WECHAT_ENTERPRISE.type ||
    rest.socialType === SystemUserSocialTypeEnum.WECHAT_ENTERPRISE_v2.type;
  const clientSecret =
    typeof rawClientSecret === 'string' ? rawClientSecret.trim() : '';
  if (!clientSecret && !isUpdate) {
    throw new Error($t('page.system.socialClient.secretPlaceholder'));
  }

  return {
    ...rest,
    agentId: isWechatEnterprise ? rest.agentId : undefined,
    authConfig,
    ...(clientSecret ? { clientSecret } : {}),
  };
}

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 120,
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
  modalApi.setState({ confirmDisabled: false });
}

function assertSocialClientDetail(
  detail: unknown,
  expectedId: string,
): asserts detail is SystemSocialClientApi.SocialClientRespVO {
  if (typeof detail !== 'object' || detail === null || Array.isArray(detail)) {
    throw new Error(
      $t('page.system.common.incomplete', [
        $t('page.system.socialClient.entity'),
      ]),
    );
  }
  const record = detail as Record<string, unknown>;
  if (
    typeof record.id !== 'string' ||
    record.id !== expectedId ||
    typeof record.name !== 'string' ||
    record.name.trim().length === 0 ||
    typeof record.clientId !== 'string' ||
    record.clientId.trim().length === 0 ||
    typeof record.socialType !== 'number' ||
    !Number.isInteger(record.socialType) ||
    typeof record.userType !== 'number' ||
    !Number.isInteger(record.userType) ||
    typeof record.status !== 'number' ||
    !Number.isInteger(record.status)
  ) {
    throw new Error(
      $t('page.system.common.missingFields', [
        $t('page.system.socialClient.entity'),
      ]),
    );
  }
  if (
    record.authConfig !== undefined &&
    record.authConfig !== null &&
    (typeof record.authConfig !== 'object' || Array.isArray(record.authConfig))
  ) {
    throw new Error($t('page.system.socialClient.invalidConfig'));
  }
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
          ? $t('page.system.common.notReady', [
              $t('page.system.socialClient.entity'),
            ])
          : loadError.value,
      );
      return;
    }

    const { valid } = await formApi.validate();
    if (!valid || !isCurrent()) {
      return;
    }

    const values = (await formApi.getValues()) as SocialClientFormValues;
    if (!isCurrent()) return;
    const isUpdate = mode.value === 'edit';
    let data: SocialClientSavePayload;
    try {
      data = buildSaveData(values, isUpdate);
    } catch (error) {
      ElMessage.error((error as Error).message);
      return;
    }

    modalApi.lock();
    try {
      await (isUpdate
        ? updateSocialClient({ ...data, id: targetId.value! }, operation.config)
        : createSocialClient(data, operation.config));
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
      await formApi.reset();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemSocialClientApi.SocialClientRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.reset();
      if (!isCurrent()) return;
      await formApi.setValues({
        authConfigJson: AUTH_CONFIG_TEMPLATE,
        status: SwitchStatus.DISABLED,
        userType: UserTypeEnum.ADMIN,
      });
      return;
    }

    mode.value = 'edit';
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      loadError.value = $t('page.system.common.missingEntityId', [
        $t('page.system.socialClient.entity'),
      ]);
      ElMessage.error(loadError.value);
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.reset();
      if (!isCurrent()) return;
      const detail = await getSocialClient(targetId.value);
      if (!isCurrent()) {
        return;
      }
      assertSocialClientDetail(detail, targetId.value);
      await formApi.setValues({
        ...detail,
        authConfigJson: formatAuthConfig(detail.authConfig),
        clientSecret: '',
      });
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
              $t('page.system.socialClient.entity'),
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
  <Modal class="w-1/2" :title="title">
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
