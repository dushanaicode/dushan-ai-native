// cspell:words skus
import type { NativeRequestConfig } from '#/api/response';

import { onScopeDispose, ref } from 'vue';

import { useAccess } from '@vben/access';
import { confirm } from '@vben/common-ui';

import { ElMessage } from 'element-plus';

import { BusinessError } from '#/api/business-error';
import { SYSTEM_ERROR_CODES } from '#/api/system/error-codes';
import { $t } from '#/locales';
import { useSessionOperation } from '#/services/session/operation';
import { getSession } from '#/services/session/runtime';

export const editorQueries = [
  'product:category:query',
  'product:brand:query',
  'product:property:query',
];

export function confirmed(content: string) {
  return confirm({ content }).then(
    () => true,
    () => false,
  );
}

export function useProductOperation() {
  const session = useSessionOperation();
  const { hasAccessByCodes } = useAccess();
  const problem = ref('');
  const denied = ref(false);
  const blocked = ref(false);
  const busy = ref(false);
  let controller = new AbortController();
  const unsubscribe = getSession().subscribe((next, previous) => {
    if (next.generation !== previous.generation) {
      denied.value = true;
      controller.abort();
    }
  });
  onScopeDispose(() => {
    unsubscribe();
    controller.abort();
  });

  function changeTarget() {
    session.changeTarget();
    controller.abort();
    controller = new AbortController();
    problem.value = '';
    blocked.value = false;
  }
  function can(...codes: string[]) {
    return (
      !denied.value &&
      session.isCurrent() &&
      codes.every((code) => hasAccessByCodes([code]))
    );
  }
  function config(): NativeRequestConfig {
    return { ...session.config, signal: controller.signal };
  }
  async function read<T>(request: () => Promise<T>) {
    const active = session.bindTarget();
    problem.value = '';
    try {
      const result = await request();
      if (!active()) throw new DOMException('', 'AbortError');
      return result;
    } catch (error) {
      if (active()) {
        if (
          error instanceof BusinessError &&
          (error.code === SYSTEM_ERROR_CODES.SECURITY_DENIED ||
            error.code === 403)
        )
          denied.value = true;
        else problem.value = $t('product.loadFailed');
      }
      throw error;
    }
  }
  async function save(
    codes: string[],
    request: (options: NativeRequestConfig) => Promise<unknown>,
    refresh: () => void,
    setField?: (field: string, message: string) => void,
  ) {
    if (busy.value || blocked.value || !can(...codes)) return false;
    const active = session.bindTarget();
    busy.value = true;
    problem.value = '';
    try {
      await request({
        ...config(),
        allowAuthReplay: false,
        errorMessageMode: 'form',
      });
      if (!active() || !can(...codes)) return false;
      ElMessage.success($t('product.saved'));
      refresh();
      return true;
    } catch (error) {
      if (!active()) return false;
      if (error instanceof BusinessError && error.code === 1_012_017) {
        blocked.value = true;
        problem.value = $t('product.afterCommit');
        ElMessage.warning(problem.value);
        refresh();
        return true;
      }
      if (
        !(error instanceof BusinessError) ||
        [1_012_000, 1_012_002, 1_012_027].includes(error.code)
      ) {
        problem.value = $t('product.unknown');
        blocked.value = true;
      } else if (error.code === 1_007_001_001) {
        problem.value = $t('product.conflict');
        blocked.value = true;
      } else if (
        error.code === SYSTEM_ERROR_CODES.SECURITY_DENIED ||
        error.code === 403
      ) {
        problem.value = $t('product.denied');
        blocked.value = true;
      } else if (error.code === 422 && error.details?.fields?.length) {
        problem.value = error.details.fields
          .map(({ field, message }) => {
            const item = /^(skus|values|imageUrls)\[(\d+)\](?:\.(\w+))?/.exec(
              field,
            );
            if (item) {
              const [, collection, index, key] = item;
              let label = $t('product.values');
              if (collection === 'skus') {
                label =
                  key &&
                  [
                    'barcode',
                    'costPriceFen',
                    'imageUrl',
                    'marketPriceFen',
                    'priceFen',
                    'stock',
                  ].includes(key)
                    ? $t(`product.${key.replace(/(Fen|Url)$/, '')}`)
                    : $t('product.specs');
              }
              if (collection === 'imageUrls') label = $t('product.images');
              return $t('product.rowError', [
                Number(index) + 1,
                `${label} · ${message}`,
              ]);
            }
            if (setField) setField(field, message);
            return message;
          })
          .join(' / ');
      } else {
        problem.value = error.message;
      }
      return false;
    } finally {
      busy.value = false;
    }
  }
  return {
    bindTarget: session.bindTarget,
    changeTarget,
    config,
    can,
    read,
    save,
    busy,
    blocked,
    problem,
  };
}
