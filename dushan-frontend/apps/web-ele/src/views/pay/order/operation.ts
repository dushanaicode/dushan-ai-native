import { ref } from 'vue';

import { useAccess } from '@vben/access';
import { confirm } from '@vben/common-ui';

import { BusinessError } from '#/api/business-error';
import { SYSTEM_ERROR_CODES } from '#/api/system/error-codes';
import { useSessionOperation } from '#/services/session/operation';

export function isConflict(error: unknown) {
  return error instanceof BusinessError && error.code === 1_006_001_001;
}

export function needsVerification(error: unknown) {
  if (!(error instanceof BusinessError)) return true;
  return [1_012_000, 1_012_017, 1_012_027, 1_006_001_003].includes(error.code);
}

export function usePayAccess(query: string) {
  const { hasAccessByCodes } = useAccess();
  return (...actions: string[]) =>
    [query, ...actions].every((code) => hasAccessByCodes([code]));
}

export function usePayOperation(query: string, refresh: () => void) {
  const operation = useSessionOperation();
  const hasAccess = usePayAccess(query);
  const denied = ref(false);
  const can = (...actions: string[]) => !denied.value && hasAccess(...actions);
  let busy = false;

  function onQueryError(error: unknown): never {
    // 权限变更可能早于菜单刷新。查询被拒时立即卸载当前页的旧数据和弹窗。
    if (
      operation.isCurrent() &&
      error instanceof BusinessError &&
      (error.code === SYSTEM_ERROR_CODES.SECURITY_DENIED || error.code === 403)
    ) {
      denied.value = true;
    }
    throw error;
  }

  async function run(actions: string[], work: () => Promise<void>) {
    if (busy || !operation.isCurrent() || !can(...actions)) return;
    busy = true;
    try {
      await work();
    } catch (error) {
      if (actions.length === 0) onQueryError(error);
      if (
        operation.isCurrent() &&
        (isConflict(error) || needsVerification(error))
      ) {
        refresh();
      }
      throw error;
    } finally {
      busy = false;
    }
  }
  return { ...operation, can, onQueryError, run };
}

export function confirmed(content: string) {
  return confirm({ content }).then(
    () => true,
    () => false,
  );
}
