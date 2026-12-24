<script lang="ts" setup>
import type { SystemOAuth2ClientApi } from '#/api/system/oauth2/client';

import { computed, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError } from '#/api/business-error';
import { getErrorMessage, notifyError } from '#/api/error-feedback';
import {
  createOAuth2Client,
  getOAuth2Client,
  updateOAuth2Client,
} from '#/api/system/oauth2/client';
import { UserTypeEnum } from '#/constants/enums';
import { SwitchStatus } from '#/constants/status';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';

import { useFormSchema } from '../data';

defineOptions({ name: 'SystemOAuth2ClientForm' });

const emit = defineEmits(['success']);

const operation = useSessionOperation();

const mode = ref<'create' | 'edit'>('create');
const targetId = ref<null | string>(null);
const credentialRevision = ref<null | number>(null);
const detailReady = ref(true);
const loadError = ref('');
let openSeq = 0;

type OAuth2ClientFormValues = SystemOAuth2ClientApi.OAuth2ClientSaveReqVO;

const title = computed(() =>
  mode.value === 'edit'
    ? $t('ui.actionTitle.edit', [$t('page.system.oauth2.entity')])
    : $t('ui.actionTitle.create', [$t('page.system.oauth2.entity')]),
);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: {
      class: 'w-full',
    },
    formItemClass: 'col-span-1',
    labelWidth: 140,
  },
  layout: 'horizontal',
  schema: useFormSchema(),
  showDefaultActions: false,
});

function resolveAlertMessage(error: unknown, fallback: string): string {
  const resolved = getErrorMessage(error, fallback).trim();
  return resolved.length > 0 ? resolved : fallback;
}

function lockWithError(message: string, error?: unknown) {
  detailReady.value = false;
  loadError.value = message;
  modalApi.setState({ confirmDisabled: true });
  if (error === undefined) {
    ElMessage.error(message);
  } else {
    notifyError(error, message);
  }
}

function resetState() {
  mode.value = 'create';
  targetId.value = null;
  credentialRevision.value = null;
  detailReady.value = true;
  loadError.value = '';
  modalApi.setState({ confirmDisabled: false });
}

function isValidUserType(value: unknown): value is number {
  return (
    value === UserTypeEnum.MEMBER ||
    value === UserTypeEnum.ADMIN ||
    value === UserTypeEnum.CLIENT
  );
}

function isStringArray(value: unknown): value is string[] {
  return (
    Array.isArray(value) && value.every((item) => typeof item === 'string')
  );
}

function buildUpdatePayload(
  values: Record<string, unknown>,
  id: string,
  revision: number,
  rotatedSecret: string,
): SystemOAuth2ClientApi.OAuth2ClientUpdateReqVO {
  if (!isValidUserType(values.userType)) {
    throw new Error($t('page.system.oauth2.invalidSubjectData'));
  }
  if (
    !isStringArray(values.redirectUris) ||
    !isStringArray(values.authorizedGrantTypes) ||
    !isStringArray(values.scopes) ||
    !isStringArray(values.autoApproveScopes) ||
    !isStringArray(values.authorities) ||
    !isStringArray(values.resourceIds)
  ) {
    throw new Error($t('page.system.oauth2.missingGrants'));
  }

  const description =
    values.description === undefined
      ? null
      : (values.description as null | string);
  const additionalInformation =
    values.additionalInformation === undefined
      ? null
      : (values.additionalInformation as null | string);

  const payload: SystemOAuth2ClientApi.OAuth2ClientUpdateReqVO = {
    accessTokenValiditySeconds: values.accessTokenValiditySeconds as number,
    additionalInformation,
    authorities: values.authorities,
    authorizedGrantTypes: values.authorizedGrantTypes,
    autoApproveScopes: values.autoApproveScopes,
    clientId: values.clientId as string,
    credentialRevision: revision,
    description,
    id,
    logo: values.logo as string,
    name: values.name as string,
    redirectUris: values.redirectUris,
    refreshTokenValiditySeconds: values.refreshTokenValiditySeconds as number,
    resourceIds: values.resourceIds,
    scopes: values.scopes,
    status: values.status as number,
    userType: values.userType,
  };
  if (rotatedSecret.length > 0) {
    payload.secret = rotatedSecret;
  }
  return payload;
}

const [Modal, modalApi] = useVbenModal({
  async onConfirm() {
    const seq = openSeq;
    const isCurrent = () => seq === openSeq && operation.isCurrent();
    if (!isCurrent()) return;
    if (
      mode.value === 'edit' &&
      (!detailReady.value ||
        targetId.value === null ||
        credentialRevision.value === null)
    ) {
      ElMessage.error(
        loadError.value === ''
          ? $t('page.system.common.notReady', [$t('page.system.oauth2.entity')])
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
      const rawValues = (await formApi.getValues()) as Record<string, unknown>;
      if (!isCurrent()) return;
      const secret = rawValues.secret;
      const rotatedSecret = typeof secret === 'string' ? secret.trim() : '';

      if (mode.value === 'edit') {
        const updatePayload = buildUpdatePayload(
          rawValues,
          targetId.value!,
          credentialRevision.value!,
          rotatedSecret,
        );
        await updateOAuth2Client(updatePayload, operation.config);
        if (!isCurrent()) return;
      } else {
        if (rotatedSecret.length === 0) {
          ElMessage.error($t('page.system.oauth2.secretRequired'));
          return;
        }
        const values = rawValues as unknown as OAuth2ClientFormValues;
        const { id: _id, secret: _secret, ...clientFields } = values;
        await createOAuth2Client(
          {
            ...clientFields,
            secret: rotatedSecret,
          },
          operation.config,
        );
        if (!isCurrent()) return;
      }
      await modalApi.close();
      if (!operation.isCurrent()) return;
      emit('success');
      ElMessage.success($t('ui.actionMessage.operationSuccess'));
    } catch (error) {
      if (!isCurrent()) return;
      if (error instanceof BusinessError && error.code === 409) {
        lockWithError(
          resolveAlertMessage(error, $t('page.system.oauth2.changed')),
          error,
        );
        return;
      }
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.oauth2.saveFailed');
      notifyError(error, fallback);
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
      await formApi.resetForm();
      return;
    }

    const data = modalApi.getData() as
      | null
      | Partial<SystemOAuth2ClientApi.OAuth2ClientRespVO>
      | undefined;
    if (data === null || data === undefined || Object.keys(data).length === 0) {
      resetState();
      await formApi.resetForm();
      if (!isCurrent()) return;
      await formApi.setValues({
        accessTokenValiditySeconds: 1800,
        authorities: [],
        authorizedGrantTypes: [],
        autoApproveScopes: [],
        redirectUris: [],
        refreshTokenValiditySeconds: 2_592_000,
        resourceIds: [],
        scopes: [],
        status: SwitchStatus.ENABLED,
        userType: UserTypeEnum.ADMIN,
      });
      return;
    }

    mode.value = 'edit';
    credentialRevision.value = null;
    detailReady.value = false;
    loadError.value = '';
    modalApi.setState({ confirmDisabled: true });

    if (typeof data.id !== 'string' || data.id.trim().length === 0) {
      targetId.value = null;
      lockWithError($t('page.system.oauth2.missingId'));
      return;
    }

    targetId.value = data.id.trim();
    modalApi.lock();
    try {
      await formApi.resetForm();
      if (!isCurrent()) return;
      const detail = await getOAuth2Client(targetId.value);
      if (!isCurrent()) {
        return;
      }
      credentialRevision.value = detail.credentialRevision;
      await formApi.setValues({
        accessTokenValiditySeconds: detail.accessTokenValiditySeconds,
        additionalInformation: detail.additionalInformation,
        authorities: [...detail.authorities],
        authorizedGrantTypes: [...detail.authorizedGrantTypes],
        autoApproveScopes: [...detail.autoApproveScopes],
        clientId: detail.clientId,
        description: detail.description,
        id: detail.id,
        logo: detail.logo,
        name: detail.name,
        redirectUris: [...detail.redirectUris],
        refreshTokenValiditySeconds: detail.refreshTokenValiditySeconds,
        resourceIds: [...detail.resourceIds],
        scopes: [...detail.scopes],
        secret: '',
        status: detail.status,
        userType: detail.userType,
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
      const fallback =
        error instanceof Error
          ? error.message
          : $t('page.system.oauth2.loadFailed');
      lockWithError(resolveAlertMessage(error, fallback), error);
    } finally {
      if (seq === openSeq) {
        modalApi.unlock();
      }
    }
  },
});
</script>

<template>
  <Modal class="w-2/3" :title="title">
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
