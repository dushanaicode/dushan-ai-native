import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { createApp } from 'vue';

import { createPinia } from 'pinia';
import { afterAll, describe, expect, it, onTestFinished, vi } from 'vitest';

import { loadLocaleMessages } from '@vben/locales';
import { setupI18n } from '#/locales';
import {
  assertRedisMonitorPayload,
  normalizeRedisMonitor,
} from '#/views/infra/redis-monitor/data';
import {
  assertServerMonitorPayload,
  useCpuCard,
} from '#/views/infra/server/data';
import { useFormSchema as useMemberUserFormSchema } from '#/views/member/user/data';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));
vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [],
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

function collectLeafKeys(
  node: Record<string, unknown>,
  prefix = '',
): Map<string, string> {
  const result = new Map<string, string>();
  for (const [key, value] of Object.entries(node)) {
    const fullKey = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      for (const [childKey, childVal] of collectLeafKeys(
        value as Record<string, unknown>,
        fullKey,
      )) {
        result.set(childKey, childVal);
      }
    } else {
      result.set(fullKey, String(value));
    }
  }
  return result;
}

describe('监控未知值区分与英文界面校验', () => {
  it('英文界面使用英文会员表单标签', async () => {
    const app = createApp({});
    app.use(createPinia());
    await setupI18n(app);
    await loadLocaleMessages('en-US');
    onTestFinished(() => loadLocaleMessages('zh-CN'));

    const memberSchema = useMemberUserFormSchema();
    const nicknameField = memberSchema.find(
      (item) => item.fieldName === 'nickname',
    );
    expect(nicknameField?.label).toBe('Nickname');
  });

  it('应用语言包 zh-CN 与 en-US 键集合完全对齐且英文包不含汉字', () => {
    const langsRoot = resolve(
      import.meta.dirname,
      '../../dushan-frontend/apps/web-ele/src/locales/langs',
    );
    const zhFiles = readdirSync(resolve(langsRoot, 'zh-CN')).toSorted();
    const enFiles = readdirSync(resolve(langsRoot, 'en-US')).toSorted();
    expect(enFiles).toEqual(zhFiles);

    for (const file of zhFiles) {
      const zhJson = JSON.parse(
        readFileSync(resolve(langsRoot, 'zh-CN', file), 'utf8'),
      ) as Record<string, unknown>;
      const enJson = JSON.parse(
        readFileSync(resolve(langsRoot, 'en-US', file), 'utf8'),
      ) as Record<string, unknown>;
      const zhKeys = collectLeafKeys(zhJson);
      const enKeys = collectLeafKeys(enJson);
      expect([...enKeys.keys()].toSorted()).toEqual(
        [...zhKeys.keys()].toSorted(),
      );
      for (const [key, value] of enKeys) {
        expect(
          value,
          `en-US/${file} key "${key}" contains Chinese characters`,
        ).not.toMatch(/[\u4E00-\u9FA5]/);
      }
    }
  });

  it('服务监控缺少指标分组时抛出协议错误，缺指标时不伪造为 0，组内畸形字段在断言入口即拦截', () => {
    expect(() =>
      useCpuCard({} as unknown as Parameters<typeof useCpuCard>[0]),
    ).toThrow();
    const card = useCpuCard({
      cpu: {},
      mem: {},
      py: {},
      sys: {},
      sysFiles: [],
    });
    expect(card.usage).toBeNull();

    expect(() =>
      assertServerMonitorPayload({
        cpu: { used: 'bad-percent' },
        mem: {},
        py: {},
        sys: {},
        sysFiles: [],
      }),
    ).toThrow();
    expect(() =>
      assertServerMonitorPayload({
        cpu: {},
        mem: {},
        py: {},
        sys: {},
        sysFiles: [null],
      }),
    ).toThrow();
  });

  it('Redis 监控缺少必有分组字段或组内指标畸形时在断言入口即抛出协议错误', () => {
    expect(() =>
      normalizeRedisMonitor(
        {} as unknown as Parameters<typeof normalizeRedisMonitor>[0],
      ),
    ).toThrow();

    expect(() =>
      assertRedisMonitorPayload({
        commandStats: [],
        dbSize: 1,
        info: { aof_enabled: 'maybe' },
      }),
    ).toThrow();
    expect(() =>
      assertRedisMonitorPayload({
        commandStats: [{ calls: 'not-a-number', command: 'get', usec: '10' }],
        dbSize: 1,
        info: {},
      }),
    ).toThrow();
  });
});
