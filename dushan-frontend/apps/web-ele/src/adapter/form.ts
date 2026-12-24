import type {
  VbenFormProps as FormProps,
  VbenFormSchema as FormSchema,
  FormValues,
} from '@vben/common-ui';

import type { NativeRequestConfig } from '../api/response';
import type { ComponentPropsMap, ComponentType } from './component';

import { setupVbenForm, useVbenForm as useForm, z } from '@vben/common-ui';
import { $t, $te } from '@vben/locales';

import { ElMessage } from 'element-plus';

import { formRules } from './form-rules';
import { FormSubmission } from './form-submission';

const formErrorMap: z.ZodErrorMap = (issue, ctx) => {
  switch (issue.code) {
    case z.ZodIssueCode.custom: {
      return {
        message:
          ctx.defaultError === 'Invalid input'
            ? $t('utils.zod.invalid')
            : ctx.defaultError,
      };
    }
    case z.ZodIssueCode.invalid_enum_value: {
      return { message: $t('utils.zod.invalidOption') };
    }
    case z.ZodIssueCode.invalid_literal: {
      return { message: $t('utils.zod.literal') };
    }
    case z.ZodIssueCode.invalid_string: {
      if (typeof issue.validation === 'object') {
        if ('includes' in issue.validation) {
          return {
            message: $t('utils.zod.includes', [issue.validation.includes]),
          };
        }
        if ('startsWith' in issue.validation) {
          return {
            message: $t('utils.zod.startsWith', [issue.validation.startsWith]),
          };
        }
        if ('endsWith' in issue.validation) {
          return {
            message: $t('utils.zod.endsWith', [issue.validation.endsWith]),
          };
        }
      }
      switch (issue.validation) {
        case 'date': {
          return { message: $t('utils.zod.date') };
        }
        case 'datetime': {
          return { message: $t('utils.zod.datetime') };
        }
        case 'email': {
          return { message: $t('utils.zod.email') };
        }
        case 'ip': {
          return { message: $t('utils.zod.ip') };
        }
        case 'time': {
          return { message: $t('utils.zod.time') };
        }
        case 'url': {
          return { message: $t('utils.zod.url') };
        }
        case 'uuid': {
          return { message: $t('utils.zod.uuid') };
        }
        default: {
          return { message: $t('utils.zod.format') };
        }
      }
    }
    case z.ZodIssueCode.too_small: {
      switch (issue.type) {
        case 'array':
        case 'set': {
          if (issue.exact)
            return {
              message: $t('utils.zod.exactItems', Number(issue.minimum)),
            };
          return {
            message: issue.inclusive
              ? $t('utils.zod.minItems', Number(issue.minimum))
              : $t('utils.zod.moreItems', Number(issue.minimum)),
          };
        }
        case 'bigint':
        case 'number': {
          if (issue.exact)
            return { message: $t('utils.zod.equal', [String(issue.minimum)]) };
          return {
            message: issue.inclusive
              ? $t('utils.zod.minimum', [String(issue.minimum)])
              : $t('utils.zod.greater', [String(issue.minimum)]),
          };
        }
        case 'date': {
          if (issue.exact) return { message: $t('utils.zod.dateMismatch') };
          return {
            message: issue.inclusive
              ? $t('utils.zod.minDate')
              : $t('utils.zod.afterDate'),
          };
        }
        case 'string': {
          if (issue.exact)
            return {
              message: $t('utils.zod.exactLength', Number(issue.minimum)),
            };
          if (issue.inclusive && issue.minimum === 1) {
            return { message: $t('utils.zod.empty') };
          }
          return {
            message: issue.inclusive
              ? $t('utils.zod.minLength', Number(issue.minimum))
              : $t('utils.zod.longer', Number(issue.minimum)),
          };
        }
        default: {
          return { message: $t('utils.zod.tooSmall') };
        }
      }
    }
    case z.ZodIssueCode.too_big: {
      switch (issue.type) {
        case 'array':
        case 'set': {
          if (issue.exact)
            return {
              message: $t('utils.zod.exactItems', Number(issue.maximum)),
            };
          return {
            message: issue.inclusive
              ? $t('utils.zod.maxItems', Number(issue.maximum))
              : $t('utils.zod.fewerItems', Number(issue.maximum)),
          };
        }
        case 'bigint':
        case 'number': {
          if (issue.exact)
            return { message: $t('utils.zod.equal', [String(issue.maximum)]) };
          return {
            message: issue.inclusive
              ? $t('utils.zod.maximum', [String(issue.maximum)])
              : $t('utils.zod.less', [String(issue.maximum)]),
          };
        }
        case 'date': {
          if (issue.exact) return { message: $t('utils.zod.dateMismatch') };
          return {
            message: issue.inclusive
              ? $t('utils.zod.maxDate')
              : $t('utils.zod.beforeDate'),
          };
        }
        case 'string': {
          if (issue.exact)
            return {
              message: $t('utils.zod.exactLength', Number(issue.maximum)),
            };
          return {
            message: issue.inclusive
              ? $t('utils.zod.maxLength', Number(issue.maximum))
              : $t('utils.zod.shorter', Number(issue.maximum)),
          };
        }
        default: {
          return { message: $t('utils.zod.tooBig') };
        }
      }
    }
    case z.ZodIssueCode.invalid_date: {
      return { message: $t('utils.zod.date') };
    }
    case z.ZodIssueCode.invalid_type: {
      if (issue.received === 'undefined' || issue.received === 'null') {
        return { message: $t('utils.zod.required') };
      }
      if (issue.received === 'nan') {
        return { message: $t('utils.zod.validNumber') };
      }
      const typeKey = `utils.zod.types.${issue.expected}`;
      const expected = $te(typeKey) ? $t(typeKey) : issue.expected;
      return { message: $t('utils.zod.typeMismatch', [expected]) };
    }
    case z.ZodIssueCode.not_finite: {
      return { message: $t('utils.zod.finite') };
    }
    case z.ZodIssueCode.not_multiple_of: {
      return { message: $t('utils.zod.multiple', [String(issue.multipleOf)]) };
    }
    default: {
      return { message: ctx.defaultError };
    }
  }
};

async function initSetupVbenForm() {
  z.setErrorMap(formErrorMap);
  setupVbenForm<ComponentType>({
    config: {
      modelPropNameMap: {
        Upload: 'fileList',
        CheckboxGroup: 'model-value',
      },
    },
    rules: formRules,
  });
}

function useVbenForm<
  TFormValues extends FormValues = FormValues,
  TSubmitValues extends FormValues = TFormValues,
>(
  options: FormProps<
    ComponentType,
    ComponentPropsMap,
    TFormValues,
    TSubmitValues
  >,
) {
  const [Form, formApi] = useForm<
    TFormValues,
    ComponentType,
    ComponentPropsMap,
    TSubmitValues
  >(options);
  const submission = new FormSubmission(formApi, (message) => {
    ElMessage.error(message);
  });
  return [
    Form,
    Object.assign(formApi, {
      submitRequest: <T>(
        request: (config: NativeRequestConfig) => Promise<T>,
        settings?: { showSummary?: boolean },
      ) => submission.submit(request, settings),
    }),
  ] as const;
}

export { initSetupVbenForm, useVbenForm, z };

export type VbenFormSchema<TValues extends FormValues = FormValues> =
  FormSchema<ComponentType, ComponentPropsMap, TValues>;
export type VbenFormProps<
  TFormValues extends FormValues = FormValues,
  TSubmitValues extends FormValues = TFormValues,
> = FormProps<ComponentType, ComponentPropsMap, TFormValues, TSubmitValues>;
