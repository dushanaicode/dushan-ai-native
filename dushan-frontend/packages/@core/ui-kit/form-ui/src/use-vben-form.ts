import type {
  BaseFormComponentType,
  ExtendedFormApi,
  FormValues,
  VbenFormProps,
} from './types';

import { defineComponent, h, isReactive, onBeforeUnmount, watch } from 'vue';

import { useStore } from '@vben-core/shared/store';

import { FormApi } from './form-api';
import VbenUseForm from './vben-use-form.vue';

export function useVbenForm<
  T extends BaseFormComponentType = BaseFormComponentType,
  P extends Record<string, any> = Record<never, never>,
>(
  options: VbenFormProps<T, P>,
): readonly [
  ReturnType<typeof createFormComponent>,
  ExtendedFormApi<FormValues, T, P>,
];
export function useVbenForm<
  TValues extends FormValues,
  T extends BaseFormComponentType,
  P extends Record<string, any>,
  TSubmitValues extends FormValues = TValues,
>(
  options: VbenFormProps<T, P, TValues, TSubmitValues>,
): readonly [
  ReturnType<typeof createFormComponent>,
  ExtendedFormApi<TValues, T, P, TSubmitValues>,
];
export function useVbenForm(options: VbenFormProps<any, any, any, any>) {
  const IS_REACTIVE = isReactive(options);
  const api = new FormApi<any, any, any, any>(options);
  const extendedApi = api as ExtendedFormApi<any, any, any, any>;
  extendedApi.useStore = (selector) => {
    return useStore(api.store, selector);
  };

  const Form = createFormComponent(extendedApi);
  // Add reactivity support
  if (IS_REACTIVE) {
    watch(
      () => options.schema,
      () => {
        api.setState({ schema: options.schema });
      },
      { immediate: true },
    );
  }

  return [Form, extendedApi] as const;
}

function createFormComponent(api: ExtendedFormApi) {
  return defineComponent(
    (props: VbenFormProps, { attrs, slots }) => {
      onBeforeUnmount(() => {
        api.unmount();
      });
      api.setState({ ...props, ...attrs });
      return () => h(VbenUseForm, { ...props, ...attrs, formApi: api }, slots);
    },
    {
      name: 'VbenUseForm',
      inheritAttrs: false,
    },
  );
}
