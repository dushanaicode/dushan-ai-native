import type { ZodTypeAny } from 'zod';

import type { ComputedRef } from 'vue';

import type { ExtendedFormApi, FormActions, VbenFormProps } from './types';

import { computed, unref, useSlots } from 'vue';

import { createContext } from '@vben-core/shadcn-ui';
import { isString, mergeWithArrayOverride, set } from '@vben-core/shared/utils';

import { useForm } from 'vee-validate';
import {
  ZodArray,
  ZodBoolean,
  ZodDefault,
  ZodEffects,
  ZodIntersection,
  ZodNumber,
  ZodObject,
  ZodOptional,
  ZodString,
  ZodUnion,
} from 'zod';

type ExtendFormProps = VbenFormProps & { formApi?: ExtendedFormApi };

export const [injectFormProps, provideFormProps] =
  createContext<[ComputedRef<ExtendFormProps> | ExtendFormProps, FormActions]>(
    'VbenFormProps',
  );

export const [injectComponentRefMap, provideComponentRefMap] =
  createContext<Map<string, unknown>>('ComponentRefMap');

export function useFormInitial(
  props: ComputedRef<VbenFormProps> | VbenFormProps,
) {
  const slots = useSlots();
  const initialValues = generateInitialValues();

  const form = useForm({
    ...(Object.keys(initialValues)?.length ? { initialValues } : {}),
  });

  const delegatedSlots = computed(() => {
    const resultSlots: string[] = [];

    for (const key of Object.keys(slots)) {
      if (key !== 'default') {
        resultSlots.push(key);
      }
    }
    return resultSlots;
  });

  function generateInitialValues() {
    const initialValues: Record<string, any> = {};
    const zodDefaults: Record<string, any> = {};

    (unref(props).schema || []).forEach((item) => {
      if (Reflect.has(item, 'defaultValue')) {
        set(initialValues, item.fieldName, item.defaultValue);
      } else if (item.rules && !isString(item.rules)) {
        // 检查规则是否适合提取默认值
        const customDefaultValue = getCustomDefaultValue(item.rules);
        if (customDefaultValue !== undefined) {
          initialValues[item.fieldName] = customDefaultValue;
        }
        const schemaDefaultValue = extractZodRuleDefault(item.rules);
        if (schemaDefaultValue !== undefined) {
          set(zodDefaults, item.fieldName, schemaDefaultValue);
        }
      }
    });

    return mergeWithArrayOverride(initialValues, zodDefaults);
  }

  function extractZodRuleDefault(rule: ZodTypeAny): unknown {
    if (rule instanceof ZodDefault) {
      return rule._def.defaultValue();
    }
    if (rule instanceof ZodOptional) {
      const inner = rule.unwrap();
      return inner instanceof ZodDefault
        ? inner._def.defaultValue()
        : undefined;
    }
    if (rule instanceof ZodEffects) {
      return extractZodRuleDefault(rule._def.schema);
    }
    if (rule instanceof ZodString) {
      return '';
    }
    if (rule instanceof ZodNumber) {
      return 0;
    }
    if (rule instanceof ZodBoolean) {
      return false;
    }
    if (rule instanceof ZodArray) {
      return [];
    }
    if (rule instanceof ZodObject) {
      const result: Record<string, unknown> = {};
      for (const [key, fieldRule] of Object.entries(
        rule.shape as Record<string, ZodTypeAny>,
      )) {
        const value = extractZodRuleDefault(fieldRule);
        if (value !== undefined) {
          result[key] = value;
        }
      }
      return result;
    }
    if (rule instanceof ZodIntersection) {
      const left = extractZodRuleDefault(rule._def.left);
      const right = extractZodRuleDefault(rule._def.right);
      if (
        left !== null &&
        typeof left === 'object' &&
        !Array.isArray(left) &&
        right !== null &&
        typeof right === 'object' &&
        !Array.isArray(right)
      ) {
        return { ...left, ...right };
      }
      return left !== undefined ? left : right;
    }
    if (rule instanceof ZodUnion) {
      for (const option of rule._def.options as ZodTypeAny[]) {
        const value = extractZodRuleDefault(option);
        if (value !== undefined) {
          return value;
        }
      }
      return undefined;
    }
    return undefined;
  }
  // 自定义默认值提取逻辑
  function getCustomDefaultValue(rule: any): any {
    if (rule instanceof ZodString) {
      return ''; // 默认为空字符串
    } else if (rule instanceof ZodNumber) {
      return null; // 默认为 null（避免显示 0）
    } else if (rule instanceof ZodObject) {
      // 递归提取嵌套对象的默认值
      const defaultValues: Record<string, any> = {};
      for (const [key, valueSchema] of Object.entries(rule.shape)) {
        defaultValues[key] = getCustomDefaultValue(valueSchema);
      }
      return defaultValues;
    } else if (rule instanceof ZodIntersection) {
      // 对于交集类型，从schema 提取默认值
      const leftDefaultValue = getCustomDefaultValue(rule._def.left);
      const rightDefaultValue = getCustomDefaultValue(rule._def.right);

      // 如果左右两边都能提取默认值，合并它们
      if (
        typeof leftDefaultValue === 'object' &&
        typeof rightDefaultValue === 'object'
      ) {
        return { ...leftDefaultValue, ...rightDefaultValue };
      }

      // 否则优先使用左边的默认值
      return leftDefaultValue ?? rightDefaultValue;
    } else {
      return undefined; // 其他类型不提供默认值
    }
  }

  return {
    delegatedSlots,
    form,
  };
}
