<script lang="ts">
import { useUserStore } from '@vben/stores';

import { getActivePinia } from 'pinia';

import { SessionChangedError } from '#/services/session/coordinator';
import { getSession } from '#/services/session/runtime';

interface OperatorIdentity {
  generation: string;
  userId: string;
}

interface PendingAdjustment {
  bizId: string;
  changePoint: number;
  id: string;
  notice: string;
  status: 'unknown' | 'unsettled';
}

interface AdjustmentKeyRecord {
  bizId: string;
  pending: null | PendingAdjustment;
}

// 仅在当前页面生命周期内按“操作者 + 会员”保存调账业务键，不落持久存储。
const pendingAdjustmentKeys = new Map<string, AdjustmentKeyRecord>();

function captureOperator() {
  const pinia = getActivePinia();
  const session = getSession();
  if (!pinia || !session) return null;

  // 读取会话可能同步清空旧用户，须在读取后再取得操作者。
  let snapshot;
  try {
    snapshot = session.capture();
  } catch (error) {
    if (error instanceof SessionChangedError) return null;
    throw error;
  }
  const { userInfo } = useUserStore(pinia);
  if (
    userInfo === null ||
    typeof userInfo.userId !== 'string' ||
    userInfo.userId.trim().length === 0 ||
    typeof snapshot.token !== 'string' ||
    snapshot.token.trim().length === 0 ||
    typeof snapshot.generation !== 'string' ||
    snapshot.generation.trim().length === 0
  ) {
    return null;
  }
  return {
    identity: {
      generation: snapshot.generation,
      userId: userInfo.userId.trim(),
    },
    snapshot,
  };
}

function buildAdjustmentScopeKey(
  operatorScope: string,
  memberId: string,
): string {
  return `${operatorScope}\0${memberId}`;
}
</script>

<script lang="ts" setup>
import type { MemberUserApi } from '#/api/member/user';

import { onUnmounted, ref } from 'vue';

import { useVbenModal } from '@vben/common-ui';

import { ElAlert, ElButton, ElMessage } from 'element-plus';

import { useVbenForm } from '#/adapter/form';
import { BusinessError, isDemoDenied } from '#/api/business-error';
import {
  getMemberUser,
  getMemberUserPointAdjustment,
  updateMemberUserPoint,
} from '#/api/member/user';
import { $t } from '#/locales';
import { createRandomId } from '#/utils/random-id';

import { usePointFormSchema } from '../data';

interface PointFormValues {
  changePoint: number;
  currentPoint: string;
  id: string;
  nickname: string;
}

defineOptions({ name: 'MemberUserPointForm' });

const emit = defineEmits<{ success: [] }>();
let loadController: AbortController | null = null;
let reconcileController: AbortController | null = null;
let openGeneration = 0;
let activeOperator: null | OperatorIdentity = null;
let activeScopeKey = '';

const MAX_INT32 = 2_147_483_647;

const DEFINITE_PRE_WRITE_BUSINESS_CODES = new Set([
  400, 401, 403, 404, 405, 413, 422, 502, 901, 1_003_001_000, 1_003_001_004,
  1_003_001_005, 1_003_008_000,
]);

const DEFINITE_PRE_WRITE_HTTP_STATUSES = new Set([
  400, 401, 403, 404, 405, 413, 422,
]);

const loadError = ref('');
const loadedUserId = ref('');
const currentBizId = ref('');
const pendingAdjustment = ref<null | PendingAdjustment>(null);
const reconcileNotice = ref('');
const reconcileStatus = ref<'idle' | 'unknown' | 'unsettled'>('idle');
const reconcileLoading = ref(false);
const submitting = ref(false);

const [Form, formApi] = useVbenForm({
  commonConfig: {
    componentProps: { class: 'w-full' },
    labelWidth: 90,
  },
  layout: 'horizontal',
  schema: usePointFormSchema(),
  showDefaultActions: false,
});

function createAdjustmentBizId(): string {
  return `adj-${createRandomId()}`;
}

function isDefinitePreWriteRejection(error: unknown): boolean {
  if (error instanceof BusinessError) {
    return DEFINITE_PRE_WRITE_BUSINESS_CODES.has(error.code);
  }
  if (typeof error === 'object' && error !== null && 'response' in error) {
    const response = (error as { response?: { status?: number } }).response;
    if (response && typeof response.status === 'number') {
      return DEFINITE_PRE_WRITE_HTTP_STATUSES.has(response.status);
    }
  }
  return false;
}

function abortRequests() {
  if (loadController !== null) {
    loadController.abort();
    loadController = null;
  }
  if (reconcileController !== null) {
    reconcileController.abort();
    reconcileController = null;
  }
}

function resetViewState() {
  loadError.value = '';
  loadedUserId.value = '';
  activeOperator = null;
  activeScopeKey = '';
  currentBizId.value = '';
  pendingAdjustment.value = null;
  reconcileNotice.value = '';
  reconcileStatus.value = 'idle';
  reconcileLoading.value = false;
  submitting.value = false;
}

function invalidateOperator() {
  resetViewState();
  loadError.value = $t('page.member.user.invalidSession');
  modalApi.setState({ confirmDisabled: true });
}

function sessionFor(identity: OperatorIdentity, generation: number) {
  const current = captureOperator();
  if (
    current === null ||
    current.identity.userId !== identity.userId ||
    current.identity.generation !== identity.generation
  ) {
    if (generation === openGeneration) invalidateOperator();
    return null;
  }
  return current.snapshot;
}

function currentSession(generation: number) {
  if (generation !== openGeneration || activeOperator === null) return null;
  return sessionFor(activeOperator, generation);
}

function businessCode(error: unknown): string {
  return error instanceof BusinessError
    ? $t('page.member.user.businessCode', [error.code])
    : '';
}

function releaseStoredAdjustmentKey(scopeKey: string, bizId: string) {
  const existing = pendingAdjustmentKeys.get(scopeKey);
  if (existing !== undefined && existing.bizId === bizId) {
    pendingAdjustmentKeys.delete(scopeKey);
  }
}

function storePendingAdjustment(scopeKey: string, pending: PendingAdjustment) {
  pendingAdjustmentKeys.set(scopeKey, {
    bizId: pending.bizId,
    pending,
  });
}

async function handleReconcileAdjustment() {
  if (submitting.value) return;
  const pending = pendingAdjustment.value;
  if (!pending) return;
  const generation = openGeneration;
  const operator = activeOperator;
  const session = currentSession(generation);
  if (operator === null || session === null) return;
  const scopeKey = activeScopeKey;
  if (reconcileController !== null) {
    reconcileController.abort();
  }
  const controller = new AbortController();
  reconcileController = controller;
  reconcileLoading.value = true;
  try {
    const result = await getMemberUserPointAdjustment(
      { bizId: pending.bizId, userId: pending.id },
      {
        __session: session,
        errorMessageMode: 'form',
        signal: controller.signal,
      },
    );
    if (controller.signal.aborted || currentSession(generation) === null)
      return;

    if (result.settled === true) {
      if (
        result.bizId !== pending.bizId ||
        result.userId !== pending.id ||
        result.point !== pending.changePoint ||
        !Number.isInteger(result.totalPoint)
      ) {
        const mismatchNotice = $t('page.member.user.mismatchedRecord');
        const nextPending: PendingAdjustment = {
          ...pending,
          notice: mismatchNotice,
          status: 'unknown',
        };
        storePendingAdjustment(scopeKey, nextPending);
        pendingAdjustment.value = nextPending;
        reconcileStatus.value = 'unknown';
        reconcileNotice.value = mismatchNotice;
        return;
      }
      releaseStoredAdjustmentKey(scopeKey, pending.bizId);
      pendingAdjustment.value = null;
      reconcileNotice.value = '';
      reconcileStatus.value = 'idle';
      currentBizId.value = '';
      await modalApi.close();
      if (sessionFor(operator, generation) === null) return;
      emit('success');
      ElMessage.success(
        $t('page.member.user.adjusted', [result.point, result.totalPoint]),
      );
      return;
    }

    if (result.bizId !== pending.bizId) {
      const mismatchNotice = $t('page.member.user.mismatchedKey');
      const nextPending: PendingAdjustment = {
        ...pending,
        notice: mismatchNotice,
        status: 'unknown',
      };
      storePendingAdjustment(scopeKey, nextPending);
      pendingAdjustment.value = nextPending;
      reconcileStatus.value = 'unknown';
      reconcileNotice.value = mismatchNotice;
      return;
    }

    const unsettledNotice = $t('page.member.user.notPosted');
    const nextPending: PendingAdjustment = {
      ...pending,
      notice: unsettledNotice,
      status: 'unsettled',
    };
    storePendingAdjustment(scopeKey, nextPending);
    pendingAdjustment.value = nextPending;
    reconcileStatus.value = 'unsettled';
    reconcileNotice.value = unsettledNotice;
  } catch (error) {
    if (controller.signal.aborted || currentSession(generation) === null)
      return;
    const errorNotice = $t('page.member.user.checkFailed', [
      businessCode(error),
    ]);
    const nextPending: PendingAdjustment = {
      ...pending,
      notice: errorNotice,
      status: 'unknown',
    };
    storePendingAdjustment(scopeKey, nextPending);
    pendingAdjustment.value = nextPending;
    reconcileStatus.value = 'unknown';
    reconcileNotice.value = errorNotice;
  } finally {
    if (reconcileController === controller) {
      reconcileController = null;
    }
    if (generation === openGeneration) {
      reconcileLoading.value = false;
    }
  }
}

onUnmounted(() => {
  openGeneration += 1;
  abortRequests();
});

const [Modal, modalApi] = useVbenModal({
  confirmDisabled: true,
  async onConfirm() {
    if (submitting.value) return;
    if (reconcileLoading.value) {
      ElMessage.warning($t('page.member.user.checkingAdjustment'));
      return;
    }

    if (loadError.value.length > 0 || loadedUserId.value.length === 0) {
      ElMessage.error(
        loadError.value.length > 0
          ? loadError.value
          : $t('page.member.user.pointsNotReady'),
      );
      return;
    }

    const generation = openGeneration;
    const operator = activeOperator;
    if (operator === null || currentSession(generation) === null) return;
    const scopeKey = activeScopeKey;
    const { valid } = await formApi.validate();
    if (!valid || currentSession(generation) === null) return;

    const values = (await formApi.getValues()) as PointFormValues;
    const session = currentSession(generation);
    if (session === null) return;
    if (values.id !== loadedUserId.value) {
      ElMessage.error($t('page.member.user.invalidId'));
      return;
    }
    if (
      !Number.isInteger(values.changePoint) ||
      values.changePoint === 0 ||
      Math.abs(values.changePoint) > MAX_INT32
    ) {
      ElMessage.error($t('page.member.user.invalidDelta'));
      return;
    }

    if (submitting.value || reconcileLoading.value) {
      if (reconcileLoading.value) {
        ElMessage.warning($t('page.member.user.checkingAdjustment'));
      }
      return;
    }

    const storedRecord = pendingAdjustmentKeys.get(scopeKey);
    let pending: null | PendingAdjustment = null;
    if (pendingAdjustment.value !== null) {
      pending = pendingAdjustment.value;
    } else if (storedRecord !== undefined) {
      pending = storedRecord.pending;
    }
    if (
      pending !== null &&
      (pending.id !== values.id || pending.changePoint !== values.changePoint)
    ) {
      ElMessage.warning($t('page.member.user.lockedAmount'));
      return;
    }

    let bizId: string;
    if (pending !== null) {
      bizId = pending.bizId;
    } else if (storedRecord !== undefined) {
      bizId = storedRecord.bizId;
    } else if (currentBizId.value.length > 0) {
      bizId = currentBizId.value;
    } else {
      bizId = createAdjustmentBizId();
    }
    currentBizId.value = bizId;
    const hadPriorPending = pending !== null;
    const inFlightPending: PendingAdjustment = {
      bizId,
      id: values.id,
      notice: $t('page.member.user.unconfirmedRequest', [
        bizId,
        values.changePoint,
      ]),
      changePoint: values.changePoint,
      status: 'unknown',
    };
    storePendingAdjustment(scopeKey, inFlightPending);

    submitting.value = true;
    modalApi.lock();
    try {
      await updateMemberUserPoint(
        { bizId, id: values.id, changePoint: values.changePoint },
        { __session: session, errorMessageMode: 'form' },
      );
      if (sessionFor(operator, generation) === null) return;
      releaseStoredAdjustmentKey(scopeKey, bizId);
      if (generation === openGeneration) {
        pendingAdjustment.value = null;
        reconcileNotice.value = '';
        reconcileStatus.value = 'idle';
        currentBizId.value = '';
        await modalApi.close();
        if (sessionFor(operator, generation) === null) return;
        emit('success');
        ElMessage.success($t('ui.actionMessage.operationSuccess'));
      }
    } catch (error) {
      if (sessionFor(operator, generation) === null) return;
      if (!hadPriorPending && isDefinitePreWriteRejection(error)) {
        releaseStoredAdjustmentKey(scopeKey, bizId);
        if (generation !== openGeneration) return;
        const nextBizId = createAdjustmentBizId();
        pendingAdjustmentKeys.set(scopeKey, {
          bizId: nextBizId,
          pending: null,
        });
        pendingAdjustment.value = null;
        reconcileNotice.value = '';
        reconcileStatus.value = 'idle';
        currentBizId.value = nextBizId;
        if (error instanceof BusinessError && !isDemoDenied(error)) {
          ElMessage.error(
            $t('page.member.user.notExecuted', [businessCode(error)]),
          );
        }
      } else if (generation === openGeneration) {
        const failureNotice =
          error instanceof BusinessError && error.code === 409
            ? $t('page.member.user.conflict')
            : $t('page.member.user.unconfirmed', [businessCode(error)]);
        const nextPending: PendingAdjustment = {
          bizId,
          id: values.id,
          notice: failureNotice,
          changePoint: values.changePoint,
          status: 'unknown',
        };
        storePendingAdjustment(scopeKey, nextPending);
        pendingAdjustment.value = nextPending;
        reconcileStatus.value = 'unknown';
        reconcileNotice.value = failureNotice;
      }
    } finally {
      if (generation === openGeneration) {
        submitting.value = false;
      }
      modalApi.unlock();
    }
  },
  async onOpenChange(isOpen) {
    openGeneration += 1;
    const generation = openGeneration;
    abortRequests();
    resetViewState();
    if (!isOpen) {
      modalApi.setState({ confirmDisabled: true });
      return;
    }

    const data = modalApi.getData() as MemberUserApi.UserRespVO | undefined;
    if (!data || typeof data.id !== 'string' || data.id.trim().length === 0) {
      loadError.value = $t('page.member.user.pointsMissingId');
      modalApi.setState({ confirmDisabled: true });
      ElMessage.error(loadError.value);
      return;
    }

    const operator = captureOperator();
    if (operator === null) {
      invalidateOperator();
      return;
    }
    activeOperator = operator.identity;
    const currentController = new AbortController();
    loadController = currentController;
    modalApi.setState({ confirmDisabled: true });
    modalApi.lock();
    try {
      const detail = await getMemberUser(data.id.trim(), {
        __session: operator.snapshot,
        errorMessageMode: 'form',
        signal: currentController.signal,
      });
      if (
        currentController.signal.aborted ||
        currentSession(generation) === null
      ) {
        return;
      }
      await formApi.resetForm();
      if (
        currentController.signal.aborted ||
        currentSession(generation) === null
      ) {
        return;
      }
      const scopeKey = buildAdjustmentScopeKey(
        operator.identity.userId,
        detail.id,
      );
      let storedRecord = pendingAdjustmentKeys.get(scopeKey);
      if (storedRecord === undefined) {
        storedRecord = {
          bizId: createAdjustmentBizId(),
          pending: null,
        };
        pendingAdjustmentKeys.set(scopeKey, storedRecord);
      }

      activeScopeKey = scopeKey;
      loadedUserId.value = detail.id;
      currentBizId.value = storedRecord.bizId;
      if (storedRecord.pending !== null) {
        pendingAdjustment.value = storedRecord.pending;
        reconcileStatus.value = storedRecord.pending.status;
        reconcileNotice.value = storedRecord.pending.notice;
      }

      const initialValues: Partial<PointFormValues> = {
        currentPoint: String(detail.point),
        id: detail.id,
        nickname: detail.nickname ?? detail.username ?? detail.id,
      };
      if (storedRecord.pending !== null) {
        initialValues.changePoint = storedRecord.pending.changePoint;
      }
      await formApi.setValues(initialValues);
      if (
        currentController.signal.aborted ||
        currentSession(generation) === null
      ) {
        return;
      }
      modalApi.setState({ confirmDisabled: false });
    } catch {
      if (
        currentController.signal.aborted ||
        currentSession(generation) === null
      ) {
        return;
      }
      loadError.value = $t('page.member.user.loadError');
      modalApi.setState({ confirmDisabled: true });
    } finally {
      if (loadController === currentController) {
        loadController = null;
      }
      modalApi.unlock();
    }
  },
});
</script>

<template>
  <Modal
    :title="$t('page.member.user.pointsTitle')"
    class="w-[min(560px,calc(100vw-2rem))]"
  >
    <div class="mx-4 flex flex-col gap-3">
      <ElAlert
        v-if="loadError"
        :closable="false"
        :title="loadError"
        show-icon
        type="error"
      />
      <ElAlert
        v-if="pendingAdjustment"
        :closable="false"
        :title="
          $t('page.member.user.pending', [
            pendingAdjustment.bizId,
            pendingAdjustment.changePoint,
          ])
        "
        show-icon
        :type="reconcileStatus === 'unsettled' ? 'info' : 'warning'"
      >
        <template #default>
          <p class="m-0">{{ reconcileNotice }}</p>
          <div class="mt-2 flex flex-wrap gap-2">
            <ElButton
              :disabled="submitting"
              :loading="reconcileLoading"
              size="small"
              type="primary"
              @click="handleReconcileAdjustment"
            >
              {{ $t('page.member.user.checkAdjustment') }}
            </ElButton>
          </div>
        </template>
      </ElAlert>
      <Form />
    </div>
  </Modal>
</template>
