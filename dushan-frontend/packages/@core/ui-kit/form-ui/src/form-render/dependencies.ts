import type {
  ExtendedFormApi,
  FormActions,
  FormDependenciesResolvedState,
  FormItemDependencies,
  FormValues,
} from '../types';

import { computed, isRef, onScopeDispose, shallowRef, watch } from 'vue';

import {
  cloneDeep,
  get,
  isBoolean,
  isEqual,
  isFunction,
} from '@vben-core/shared/utils';

import { useFormValues } from 'vee-validate';

import { resolveFieldNamePath } from '../field-name';
import { injectFormProps } from '../use-form-context';
import { injectRenderFormProps } from './context';

/**
 * 解析Nested Objects对应的字段值
 * @param values 表单值
 * @param fieldName 字段名
 */
function resolveValueByFieldName(
  values: Record<string, any>,
  fieldName: string,
) {
  // vee-validate：[] 表示禁用嵌套
  const { rawKey } = resolveFieldNamePath(fieldName);
  if (rawKey) {
    return values[rawKey];
  }

  return get(values, fieldName);
}
async function resolveLegacyDependencies(
  dependencies: FormItemDependencies,
  actions: FormActions,
  controller: ExtendedFormApi,
  values: FormValues,
): Promise<FormDependenciesResolvedState> {
  const patch: FormDependenciesResolvedState = {};
  const {
    componentProps,
    disabled,
    if: whenIf,
    required,
    rules,
    show,
    trigger,
  } = dependencies;

  if (isFunction(whenIf)) {
    patch.if = !!(await whenIf(values, actions, controller));
  } else if (isBoolean(whenIf)) {
    patch.if = whenIf;
  }
  if (patch.if === false) {
    return patch;
  }

  if (isFunction(show)) {
    patch.show = !!(await show(values, actions, controller));
  } else if (isBoolean(show)) {
    patch.show = show;
  }

  if (isFunction(componentProps)) {
    patch.componentProps = await componentProps(values, actions, controller);
  }
  if (isFunction(rules)) {
    patch.rules = await rules(values, actions, controller);
  }
  if (isFunction(disabled)) {
    patch.disabled = !!(await disabled(values, actions, controller));
  } else if (isBoolean(disabled)) {
    patch.disabled = disabled;
  }
  if (isFunction(required)) {
    patch.required = !!(await required(values, actions, controller));
  }
  if (isFunction(trigger)) {
    await trigger(values, actions, controller);
  }

  return patch;
}

export default function useDependencies(
  getDependencies: () => FormItemDependencies | undefined,
) {
  const values = useFormValues();

  const [extendApi] = injectFormProps();
  const formRenderProps = injectRenderFormProps();

  const formApi = formRenderProps.form;

  if (!formApi) {
    throw new Error('Form api is required in useDependencies');
  }

  if (!values) {
    throw new Error('useDependencies should be used within <VbenForm>');
  }

  // 在 dependencies 里提供访问extendApi的能力
  const getController = (): ExtendedFormApi => {
    const controller = isRef(extendApi)
      ? extendApi.value.formApi
      : extendApi.formApi;

    if (!controller) {
      throw new Error('formApi is required in useDependencies');
    }

    return controller;
  };

  const state = shallowRef<FormDependenciesResolvedState>({});
  let previousDependencies: FormItemDependencies | undefined;
  let previousTriggerValues: any[] | undefined;
  let evaluation = 0;

  const triggerFieldValues = computed(() => {
    // 该字段可能会被多个字段触发
    const triggerFields = getDependencies()?.triggerFields ?? [];
    return triggerFields.map((dep) => {
      return resolveValueByFieldName(values.value, dep);
    });
  });

  watch(
    [triggerFieldValues, getDependencies],
    async ([currentValues, dependencies]) => {
      if (!dependencies?.triggerFields.length) {
        evaluation++;
        previousDependencies = undefined;
        previousTriggerValues = undefined;
        state.value = {};
        return;
      }
      if (
        dependencies === previousDependencies &&
        isEqual(currentValues, previousTriggerValues)
      )
        return;
      previousDependencies = dependencies;
      previousTriggerValues = cloneDeep(currentValues);
      const id = ++evaluation;
      const valuesNow = values.value;
      const controller = getController();
      const patch = dependencies.resolve
        ? await dependencies.resolve({
            actions: formApi,
            controller,
            values: valuesNow,
          })
        : await resolveLegacyDependencies(
            dependencies,
            formApi,
            controller,
            valuesNow,
          );
      if (id === evaluation) state.value = patch ?? {};
    },
    { deep: true, immediate: true },
  );

  onScopeDispose(() => {
    evaluation++;
  });
  return {
    dynamicComponentProps: computed(() => state.value.componentProps ?? {}),
    dynamicRules: computed(() => state.value.rules),
    dynamicRulesResolved: computed(() => Reflect.has(state.value, 'rules')),
    isDisabled: computed(() => state.value.disabled ?? false),
    isIf: computed(() => state.value.if ?? true),
    isRequired: computed(() => state.value.required ?? false),
    isShow: computed(() => state.value.show ?? true),
  };
}
