import type { NativeRequestConfig } from '#/api/response';
import type { OrderDetail, RefundDetail } from '#/api/trade';

import {
  computed,
  onDeactivated,
  onScopeDispose,
  ref,
  shallowRef,
  watch,
} from 'vue';

import { useAccess } from '@vben/access';

import { BusinessError } from '#/api/business-error';
import { SYSTEM_ERROR_CODES } from '#/api/system/error-codes';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';

import { isConflict, needsVerification } from '../pay/order/operation';

type Permission = (...codes: string[]) => boolean;
export type OrderAction =
  | 'cancel'
  | 'claim'
  | 'complete'
  | 'handover'
  | 'release'
  | 'ship';
export type RefundAction = 'approve' | 'reject' | 'resume' | 'retry';

export function orderActions(
  row: OrderDetail,
  userId: string,
  can: Permission,
) {
  const actions: OrderAction[] = [];
  if (!can('trade:order:query') || row.reviewRequired) return actions;
  if (
    row.state === 'WAIT_PAY' &&
    row.payState === 'OPEN' &&
    row.canCancel &&
    can('trade:order:cancel', 'pay:order:query', 'pay:order:close')
  )
    actions.push('cancel');
  if (
    row.payState !== 'PAID' ||
    row.refundState === 'REQUESTED' ||
    row.refundState === 'APPROVED'
  )
    return actions;
  const express = row.fulfillmentType === 'EXPRESS';
  const deliver = express ? 'trade:order:ship' : 'trade:order:complete';
  if (
    row.state === 'TO_FULFILL' &&
    row.canClaim &&
    can('trade:order:claim', deliver)
  )
    actions.push('claim');
  if (row.state !== 'FULFILLING' || row.claimedBy === null) return actions;
  if (row.claimedBy === userId) {
    if (express && row.canShip && can(deliver)) actions.push('ship');
    if (!express && row.canComplete && can(deliver)) actions.push('complete');
    if (row.canRelease && can('trade:order:release')) actions.push('release');
  } else if (
    row.canRelease &&
    can(
      'trade:order:release',
      'trade:order:handover',
      'trade:order:claim',
      deliver,
    )
  )
    actions.push('handover');
  return actions;
}

export function refundActions(row: RefundDetail, can: Permission) {
  const actions: RefundAction[] = [];
  if (!can('trade:order:query', 'trade:refund:query', 'trade:refund:review'))
    return actions;
  const payout =
    can('pay:order:query', 'pay:refund:query', 'pay:refund:create') &&
    !row.reviewRequired &&
    row.payState === 'PAID';
  if (row.state === 'REQUESTED' && row.payRefundState === null) {
    if (payout && row.canApprove) actions.push('approve');
    if (row.canReject) actions.push('reject');
  }
  if (row.state === 'APPROVED' && payout) {
    if (row.canResume && row.payRefundState === null) actions.push('resume');
    if (
      row.canRetry &&
      row.payRefundState === 'FAILED' &&
      row.payRefundVersion !== null &&
      can('pay:refund:retry')
    )
      actions.push('retry');
  }
  return actions;
}

export function useTradeDetail<T extends { id: string }, A extends string>(
  permissions: string[],
  get: (id: string, config: NativeRequestConfig) => Promise<T>,
  available: (row: T, userId: string, can: Permission) => A[],
  refresh: () => void,
) {
  const session = useSessionOperation();
  const { hasAccessByCodes } = useAccess();
  const can: Permission = (...codes) =>
    codes.every((code) => hasAccessByCodes([code]));
  const denied = ref(false);
  const userId = session.config.__session.userId;
  const readable = computed(
    () => userId !== null && !denied.value && can(...permissions),
  );
  const detail = shallowRef<T>();
  const action = shallowRef<A>();
  const busy = ref(false);
  const warning = ref('');
  const actions = computed(() =>
    detail.value && readable.value && userId !== null && !warning.value
      ? available(detail.value, userId, can)
      : [],
  );
  let reading: AbortController | undefined;
  function close() {
    reading?.abort();
    reading = undefined;
    session.changeTarget();
    detail.value = undefined;
    action.value = undefined;
    warning.value = '';
    busy.value = false;
  }
  const unsubscribe = getSession().subscribe((next, previous) => {
    if (next.generation !== previous.generation) {
      denied.value = true;
      close();
    }
  });
  onScopeDispose(() => {
    unsubscribe();
    reading?.abort();
  });
  onDeactivated(close);
  watch(readable, (ok) => {
    if (!ok) close();
  });
  watch(actions, (list) => {
    if (action.value && !list.includes(action.value)) action.value = undefined;
  });
  function onError(error: unknown): never {
    if (
      session.isCurrent() &&
      error instanceof BusinessError &&
      (error.code === 403 || error.code === SYSTEM_ERROR_CODES.SECURITY_DENIED)
    ) {
      denied.value = true;
      close();
    }
    throw error;
  }
  async function show(id: string) {
    if (busy.value || !readable.value || !session.isCurrent()) return;
    close();
    const active = session.bindTarget();
    reading = new AbortController();
    const { signal } = reading;
    busy.value = true;
    try {
      const row = await get(id, { ...session.config, signal });
      if (active() && readable.value) detail.value = row;
    } catch (error) {
      if (!signal.aborted) onError(error);
    } finally {
      if (active()) {
        reading = undefined;
        busy.value = false;
      }
    }
  }
  async function submit(
    send: (row: T, selected: A, config: NativeRequestConfig) => Promise<T>,
  ) {
    const row = detail.value;
    const selected = action.value;
    if (
      !row ||
      !selected ||
      busy.value ||
      !session.isCurrent() ||
      !actions.value.includes(selected)
    )
      return;
    const active = session.bindTarget();
    busy.value = true;
    try {
      const result = await send(row, selected, session.config);
      if (!active() || !readable.value) return;
      action.value = undefined;
      detail.value = result;
      refresh();
    } catch (error) {
      if (!active()) return;
      if (
        isConflict(error) ||
        (error instanceof BusinessError && error.code === 1_008_001_001)
      ) {
        warning.value = $t('pay.conflict');
      } else if (
        needsVerification(error) ||
        (error instanceof BusinessError && error.code === 1_012_002) ||
        (error instanceof BusinessError && error.code === 1_008_001_003)
      ) {
        warning.value = $t('trade.verify');
      } else {
        onError(error);
      }
      // 旧快照只作核对，不能按原表单重发。重新查询后再按当前状态决定动作。
      action.value = undefined;
      refresh();
    } finally {
      if (active()) busy.value = false;
    }
  }
  return {
    action,
    actions,
    busy,
    can,
    close,
    config: session.config,
    detail,
    onError,
    readable,
    show,
    submit,
    warning,
  };
}
