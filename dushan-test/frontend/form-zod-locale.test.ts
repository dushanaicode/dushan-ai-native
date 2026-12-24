import { createApp } from 'vue';

import { loadLocaleMessages } from '@vben/locales';

import { beforeAll, describe, expect, it } from 'vitest';

import {
  initSetupVbenForm,
  z,
} from '../../dushan-frontend/apps/web-ele/src/adapter/form';
import { setupI18n } from '../../dushan-frontend/apps/web-ele/src/locales';

const chinesePattern = /[\u4E00-\u9FA5]/;
const englishDefaultPattern =
  /\b(?:Required|Invalid input|Invalid string|Invalid email|Invalid url|Invalid|Expected|Too small|Too big|String must contain|Number must be|Array must contain)\b/;

function firstErrorMessage(result: ReturnType<z.ZodTypeAny['safeParse']>) {
  expect(result.success).toBe(false);
  if (result.success) return '';
  return result.error.issues[0]?.message ?? '';
}

describe('表单校验 Zod 全局提示', () => {
  beforeAll(async () => {
    await setupI18n(createApp({}), { defaultLocale: 'zh-CN' });
  });

  it('切换语言后已有规则使用当前语言，保留参数和自定义消息', async () => {
    await initSetupVbenForm();
    const text = z.string().max(2);
    expect(firstErrorMessage(text.safeParse('abc'))).toBe(
      '长度不能超过 2 个字符',
    );
    try {
      await loadLocaleMessages('en-US');
      const cases: Array<[z.ZodTypeAny, unknown, string]> = [
        [text, undefined, 'This field is required'],
        [text, 'abc', 'Enter at most 2 characters'],
        [text, 1, 'Expected type: string'],
        [z.string().email(), 'bad', 'Enter a valid email address'],
        [z.array(text).min(1), [], 'Enter at least 1 item'],
        [z.number().gt(0), 0, 'Must be greater than 0'],
        [z.bigint().min(10n), 2n, 'Must be at least 10'],
        [z.string().includes('AB'), 'a', 'Must contain "AB"'],
        [z.string().min(1, '自定义'), '', '自定义'],
      ];
      for (const [schema, value, expected] of cases) {
        expect(firstErrorMessage(schema.safeParse(value))).toBe(expected);
      }
    } finally {
      await loadLocaleMessages('zh-CN');
    }
    expect(firstErrorMessage(text.safeParse('abc'))).toBe(
      '长度不能超过 2 个字符',
    );
  });

  it('初始化表单适配后，必填、类型、格式与长度校验默认返回中文提示', async () => {
    await initSetupVbenForm();

    const cases: Array<[string, ReturnType<z.ZodTypeAny['safeParse']>]> = [
      ['空值必填', z.string().min(1).safeParse(undefined)],
      ['空字符串最小长度', z.string().min(1).safeParse('')],
      ['最大长度超限', z.string().max(2).safeParse('abcd')],
      ['数字类型不符', z.number().safeParse('abc')],
      ['数组类型不符', z.array(z.string()).safeParse({})],
      ['数组最少项数', z.array(z.string()).min(1).safeParse([])],
      ['数字范围下限', z.number().min(10).safeParse(5)],
      ['数字范围上限', z.number().max(10).safeParse(20)],
      [
        '正则格式不符',
        z
          .string()
          .regex(/^[a-z]+$/)
          .safeParse('123'),
      ],
      ['邮箱格式不符', z.string().email().safeParse('not-an-email')],
    ];

    for (const [label, result] of cases) {
      const message = firstErrorMessage(result);
      expect(message, label).toMatch(chinesePattern);
      expect(message, label).not.toMatch(englishDefaultPattern);
    }
  });

  it('已声明自定义中文 message 的规则保持原文案不变', async () => {
    await initSetupVbenForm();

    expect(
      firstErrorMessage(z.string().min(1, '请输入菜单名称').safeParse('')),
    ).toBe('请输入菜单名称');
    expect(
      firstErrorMessage(z.string().regex(/^\d+$/, '仅支持数字').safeParse('a')),
    ).toBe('仅支持数字');
    expect(
      firstErrorMessage(
        z
          .string()
          .refine((value) => value === 'ok', '自定义校验失败')
          .safeParse('bad'),
      ),
    ).toBe('自定义校验失败');
  });
});
