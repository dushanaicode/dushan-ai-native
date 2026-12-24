import { createApp } from 'vue';

import { loadLocaleMessages } from '@vben/locales';

import { expect, it } from 'vitest';

import { setupI18n } from '#/locales';
import {
  levelDescription,
  recordDescription,
  recordTitle,
} from '#/views/member/record-text';
import {
  createDefaultCondition,
  createEmptyRuleGroup,
  validateAndBuildRuleExpression,
} from '#/views/member/segment/rule-schema';

it('按业务码与系统原文翻译流水，保留自定义标题、描述和等级名称', async () => {
  await setupI18n(createApp({}), { defaultLocale: 'en-US' });
  expect(recordTitle('pointRecord', 1, '签到')).toBe('Check-in');
  expect(recordTitle('experienceRecord', 0, '管理员调整')).toBe(
    'Admin adjustment',
  );
  expect(recordTitle('pointRecord', 2, '签到')).toBe('签到');
  expect(recordTitle('pointRecord', 1, '节日签到')).toBe('节日签到');
  expect(recordTitle('pointRecord', 99, '活动')).toBe('活动');
  expect(recordDescription('pointRecord', 1, 10, '签到获得 10 积分')).toBe(
    'Earned 10 points for checking in',
  );
  expect(recordDescription('pointRecord', 2, -8, '管理员修改 -8 积分')).toBe(
    'Admin adjustment: -8 points',
  );
  expect(recordDescription('pointRecord', 2, 12, '促销补偿')).toBe('促销补偿');
  expect(recordDescription('pointRecord', 2, 12, null)).toBe('-');
  expect(levelDescription('管理员调整为：黄金：VIP')).toBe(
    'Level set to 黄金：VIP by administrator',
  );
  expect(levelDescription('历史等级说明')).toBe('历史等级说明');
  const draft = createEmptyRuleGroup('and');
  draft.conditions.push(createDefaultCondition('point'));
  expect(validateAndBuildRuleExpression(draft).error).toBe(
    'Enter a valid integer for Point Balance.',
  );
  await loadLocaleMessages('zh-CN');
  expect(recordTitle('pointRecord', 1, '签到')).toBe('签到');
  expect(levelDescription('管理员调整为：黄金：VIP')).toBe(
    '管理员调整为：黄金：VIP',
  );
  expect(validateAndBuildRuleExpression(draft).error).toContain('积分余额');
});
