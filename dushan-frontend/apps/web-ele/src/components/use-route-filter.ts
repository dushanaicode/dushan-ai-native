import type { useVbenVxeGrid } from '#/adapter/vxe-table';

import { onActivated, onDeactivated, onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';

// 首页复用已打开的列表页签。带筛选条件时由页面或表单触发首查，避免先请求全量列表。
export function useRouteFilter(
  grid: () => Pick<
    ReturnType<typeof useVbenVxeGrid>[1],
    'formApi' | 'isMountedState'
  >,
  field: string,
  values: readonly (boolean | string)[],
  apply?: () => Promise<void> | void,
): { autoLoad: boolean } {
  const route = useRoute();
  const path = route.path;
  const filter = () =>
    values.find((value) => String(value) === route.query[field]);
  const active = ref(false);
  function activate() {
    active.value = true;
  }
  onMounted(activate);
  onActivated(activate);
  onDeactivated(() => {
    active.value = false;
  });
  watch(
    [active, filter],
    async ([visible, value], [wasVisible]) => {
      if (!visible || route.path !== path) return;
      // 无有效参数时保留缓存。原有表单在当前页移除筛选时恢复默认列表。
      if (!wasVisible && value === undefined) return;
      const api = grid();
      if (!api.isMountedState()) return;
      if (apply) {
        if (value !== undefined) await apply();
        return;
      }
      await api.formApi.resetForm();
      if (value !== undefined) await api.formApi.setFieldValue(field, value);
      await api.formApi.submitForm();
    },
    { flush: 'post' },
  );
  return { autoLoad: filter() === undefined };
}
