import { readFile } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';

import { createApp, defineComponent, h } from 'vue';

import { beforeAll, describe, expect, it } from 'vitest';

import { setupVbenForm } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/config';
import { z } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/index';
import type { VbenFormSchema } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/types';
import { useFormInitial } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/use-form-context';

const repoRoot = resolve(dirname(__filename), '../..');

beforeAll(() => {
  setupVbenForm({ config: {} });
});

function captureInitialValues(schema: VbenFormSchema[]) {
  let captured: Record<string, unknown> = {};
  const Host = defineComponent({
    setup() {
      const { form } = useFormInitial({ schema });
      captured = JSON.parse(JSON.stringify(form.values)) as Record<
        string,
        unknown
      >;
      return () => h('div');
    },
  });
  const container = document.createElement('div');
  document.body.append(container);
  const app = createApp(Host);
  app.mount(container);
  app.unmount();
  container.remove();
  return captured;
}

describe('表单初始值提取与无许可依赖排除', () => {
  it('覆盖项目表单使用的各类 zod 规则，提取出的初始值与预期一致', () => {
    const schema: VbenFormSchema[] = [
      // 基础原始类型与约束
      { component: 'Input', fieldName: 'stringPlain', rules: z.string() },
      {
        component: 'Input',
        fieldName: 'stringConstrained',
        rules: z.string().trim().min(1).max(30),
      },
      {
        component: 'Input',
        fieldName: 'stringEmail',
        rules: z.string().email(),
      },
      { component: 'InputNumber', fieldName: 'numberPlain', rules: z.number() },
      {
        component: 'InputNumber',
        fieldName: 'numberIntMin',
        rules: z.number().int().min(1),
      },
      { component: 'Switch', fieldName: 'booleanPlain', rules: z.boolean() },
      {
        component: 'Select',
        fieldName: 'arrayString',
        rules: z.array(z.string()).min(1),
      },
      {
        component: 'Input',
        fieldName: 'arrayOptionalString',
        rules: z.array(z.string().optional()).length(2),
      },
      {
        component: 'RadioGroup',
        fieldName: 'enumPlain',
        rules: z.enum(['sms', 'email']),
      },
      {
        component: 'Input',
        fieldName: 'literalPlain',
        rules: z.literal(1),
      },

      // .default()（含 0、false、函数默认值、枚举、字面量）
      {
        component: 'Select',
        fieldName: 'stringDefault',
        rules: z.string().default('group'),
      },
      {
        component: 'InputNumber',
        fieldName: 'numberDefaultZero',
        rules: z.number().default(0),
      },
      {
        component: 'InputNumber',
        fieldName: 'numberDefaultHundred',
        rules: z.number().int().min(0).max(100).default(100),
      },
      {
        component: 'Switch',
        fieldName: 'booleanDefaultTrue',
        rules: z.boolean().default(true),
      },
      {
        component: 'Switch',
        fieldName: 'booleanDefaultFalse',
        rules: z.boolean().default(false),
      },
      {
        component: 'RadioGroup',
        fieldName: 'enumDefault',
        rules: z.enum(['sms', 'email']).default('sms'),
      },
      {
        component: 'InputNumber',
        fieldName: 'literalDefault',
        rules: z.literal(0).default(0),
      },
      {
        component: 'Input',
        fieldName: 'stringDefaultFactory',
        rules: z.string().default(() => 'from-fn'),
      },

      // .optional() / .nullable() 与 .default() 组合
      {
        component: 'Input',
        fieldName: 'stringOptional',
        rules: z.string().optional(),
      },
      {
        component: 'Textarea',
        fieldName: 'stringNullableOptional',
        rules: z.string().max(500).nullable().optional(),
      },
      {
        component: 'Select',
        fieldName: 'stringOptionalDefault',
        rules: z.string().min(1).optional().default('vben'),
      },
      {
        component: 'Input',
        fieldName: 'stringDefaultOptional',
        rules: z.string().default('默认值').optional(),
      },
      {
        component: 'RadioGroup',
        fieldName: 'booleanNullableDefault',
        rules: z.boolean().nullable().default(true),
      },
      {
        component: 'RadioGroup',
        fieldName: 'booleanDefaultNullable',
        rules: z.boolean().default(true).nullable(),
      },

      // .refine() / .superRefine() / 异步 .refine() / .transform()
      {
        component: 'Input',
        fieldName: 'stringRefine',
        rules: z
          .string()
          .min(1)
          .refine((value) => value.length > 0),
      },
      {
        component: 'Input',
        fieldName: 'stringSuperRefine',
        rules: z
          .string()
          .min(1)
          .superRefine(() => {}),
      },
      {
        component: 'Textarea',
        fieldName: 'stringOptionalSuperRefine',
        rules: z
          .string()
          .optional()
          .superRefine(() => {}),
      },
      {
        component: 'Checkbox',
        fieldName: 'booleanRefine',
        rules: z.boolean().refine((value) => value),
      },
      {
        component: 'InputNumber',
        fieldName: 'numberRefine',
        rules: z
          .number()
          .int()
          .refine((value) => value !== 0),
      },
      {
        component: 'Input',
        fieldName: 'stringDefaultRefine',
        rules: z
          .string()
          .default('abc')
          .refine((value) => value.length > 0),
      },
      {
        component: 'Input',
        fieldName: 'stringRefineDefault',
        rules: z
          .string()
          .refine((value) => value.length > 0)
          .default('abc'),
      },
      {
        component: 'Input',
        fieldName: 'stringAsyncRefine',
        rules: z
          .string()
          .min(3)
          .refine(async (value) => value.length >= 3),
      },
      {
        component: 'Input',
        fieldName: 'stringDefaultAsyncRefine',
        rules: z
          .string()
          .default('abc')
          .refine(async (value) => value.length >= 3),
      },
      {
        component: 'Input',
        fieldName: 'stringTransform',
        rules: z.string().transform((value) => value.trim()),
      },
      {
        component: 'Input',
        fieldName: 'stringDefaultTransform',
        rules: z
          .string()
          .default('  hi  ')
          .transform((value) => value.trim()),
      },
      {
        component: 'Input',
        fieldName: 'stringOptionalTransform',
        rules: z
          .string()
          .optional()
          .transform((value) => (value === undefined ? 'x' : value)),
      },

      // union / object / intersection
      {
        component: 'Input',
        fieldName: 'unionOptional',
        rules: z.union([z.string().email(), z.literal('')]).optional(),
      },
      {
        component: 'Input',
        fieldName: 'unionNullableOptional',
        rules: z
          .union([z.string().email(), z.literal('')])
          .nullable()
          .optional(),
      },
      {
        component: 'InputNumber',
        fieldName: 'unionOptionalNumbers',
        rules: z
          .union([z.undefined(), z.null(), z.literal(''), z.number().int()])
          .optional(),
      },
      {
        component: 'Input',
        fieldName: 'unionWithDefault',
        rules: z.union([z.string().default('a'), z.number()]),
      },
      {
        component: 'Input',
        fieldName: 'objectPlain',
        rules: z.object({
          a: z.string(),
          b: z.number(),
          c: z.boolean().default(true),
        }),
      },
      {
        component: 'Input',
        fieldName: 'objectNested',
        rules: z.object({
          inner: z.object({
            x: z.string().default('hi'),
            y: z.number(),
          }),
        }),
      },
      {
        component: 'Input',
        fieldName: 'objectOwnDefault',
        rules: z.object({ a: z.string() }).default({ a: 'whole' }),
      },
      {
        component: 'Input',
        fieldName: 'objectOptional',
        rules: z.object({ a: z.string().default('x') }).optional(),
      },
      {
        component: 'Input',
        fieldName: 'intersectionObjects',
        rules: z.intersection(
          z.object({ a: z.string().default('left'), b: z.number() }),
          z.object({ c: z.boolean().default(false), d: z.string() }),
        ),
      },

      // 点分路径与显式 defaultValue 覆盖（含假值、undefined 与字符串规则）
      {
        component: 'InputNumber',
        fieldName: 'config.port',
        rules: z.number().int().min(1).max(65_535),
      },
      {
        component: 'Input',
        fieldName: 'config.host',
        rules: z.string().default('127.0.0.1'),
      },
      {
        component: 'InputNumber',
        defaultValue: 0,
        fieldName: 'explicitZero',
        rules: z.number().default(5),
      },
      {
        component: 'Switch',
        defaultValue: false,
        fieldName: 'explicitFalse',
        rules: z.boolean().default(true),
      },
      {
        component: 'Input',
        defaultValue: '',
        fieldName: 'explicitEmptyString',
        rules: z.string().default('abc'),
      },
      {
        component: 'Select',
        defaultValue: undefined,
        fieldName: 'explicitUndefined',
        rules: z.number(),
      },
      {
        component: 'Input',
        fieldName: 'stringRuleOnly',
        rules: 'required',
      },
    ];

    expect(captureInitialValues(schema)).toEqual({
      arrayOptionalString: [],
      arrayString: [],
      booleanDefaultFalse: false,
      booleanDefaultTrue: true,
      booleanNullableDefault: true,
      booleanPlain: false,
      booleanRefine: false,
      config: {
        host: '127.0.0.1',
        port: 0,
      },
      enumDefault: 'sms',
      explicitEmptyString: '',
      explicitFalse: false,
      explicitZero: 0,
      intersectionObjects: {
        a: 'left',
        b: 0,
        c: false,
        d: '',
      },
      literalDefault: 0,
      numberDefaultHundred: 100,
      numberDefaultZero: 0,
      numberIntMin: 0,
      numberPlain: 0,
      numberRefine: 0,
      objectNested: {
        inner: {
          x: 'hi',
          y: 0,
        },
      },
      objectOwnDefault: {
        a: 'whole',
      },
      objectPlain: {
        a: '',
        b: 0,
        c: true,
      },
      stringAsyncRefine: '',
      stringConstrained: '',
      stringDefault: 'group',
      stringDefaultAsyncRefine: 'abc',
      stringDefaultFactory: 'from-fn',
      stringDefaultOptional: '默认值',
      stringDefaultRefine: 'abc',
      stringDefaultTransform: '  hi  ',
      stringEmail: '',
      stringOptionalDefault: 'vben',
      stringPlain: '',
      stringRefine: '',
      stringRefineDefault: 'abc',
      stringSuperRefine: '',
      stringTransform: '',
      unionWithDefault: 'a',
    });
  });

  it('form-ui 与工作区目录清单不再声明缺少许可正文的 zod-defaults 依赖', async () => {
    const formUiPkg = JSON.parse(
      await readFile(
        resolve(
          repoRoot,
          'dushan-frontend/packages/@core/ui-kit/form-ui/package.json',
        ),
        'utf8',
      ),
    ) as {
      dependencies?: Record<string, string>;
      devDependencies?: Record<string, string>;
    };
    const workspaceYaml = await readFile(
      resolve(repoRoot, 'dushan-frontend/pnpm-workspace.yaml'),
      'utf8',
    );

    expect(formUiPkg.dependencies).not.toHaveProperty('zod-defaults');
    expect(formUiPkg.devDependencies).not.toHaveProperty('zod-defaults');
    expect(workspaceYaml).not.toMatch(/^\s*zod-defaults\s*:/m);
  });
});
