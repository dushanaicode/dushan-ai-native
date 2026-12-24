import { onScopeDispose, reactive, ref } from 'vue';

import { useAccess } from '@vben/access';
import { confirm } from '@vben/common-ui';

import { BusinessError } from '#/api/business-error';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';

export const ledger = ['crm:customer:query', 'crm:receivable:query'];

// 同一会话可从应收单和个人列表打开同一申请。只记待核实例和原步骤，终止操作没有办理步骤。
let pending:
  | undefined
  | { generation: string; steps: Map<string, null | number> };

export function useApprovalSession() {
  const operation = useSessionOperation();
  const { generation } = operation.config.__session;
  if (!pending || pending.generation !== generation) {
    pending = { generation, steps: reactive(new Map<string, null | number>()) };
  }
  const { hasAccessByCodes } = useAccess();
  const controller = new AbortController();
  const active = ref(operation.isCurrent());
  const stop = getSession().subscribe((next, previous) => {
    if (next.generation !== previous.generation) {
      active.value = false;
      controller.abort();
    }
  });
  onScopeDispose(() => {
    controller.abort();
    stop();
  });

  return {
    ...operation,
    pending: pending.steps,
    config: { ...operation.config, signal: controller.signal },
    can: (...codes: string[]) =>
      active.value && codes.every((code) => hasAccessByCodes([code])),
  };
}

export function confirmed(content: string) {
  return confirm({ content }).then(
    () => true,
    () => false,
  );
}

// 与应收写入相同，断网、提交异常和提交后处理失败均需查证。
export function needsVerification(error: unknown) {
  return (
    !(error instanceof BusinessError) ||
    [1_012_000, 1_012_002, 1_012_017, 1_012_027].includes(error.code)
  );
}

export function validReason(value: string) {
  return value.length > 0 && [...value].length <= 500;
}
