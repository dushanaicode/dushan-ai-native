import type { MetricCardData } from '#/views/infra/server/data';

import { createApp, nextTick } from 'vue';

import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import MetricCard from '#/views/infra/server/components/metric-card.vue';

vi.mock('../../dushan-frontend/packages/icons/src/index.ts', () => ({
  IconifyIcon: { render: () => null },
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

async function mountMetricCard(card: MetricCardData) {
  const errors: unknown[] = [];
  const app = createApp(MetricCard, { card });
  app.config.errorHandler = (error) => {
    errors.push(error);
  };
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });

  await nextTick();
  const progresses = [...host.querySelectorAll<HTMLElement>('.el-progress')];
  return { errors, host, progresses };
}

function makeCard(overrides: Partial<MetricCardData> = {}): MetricCardData {
  return {
    icon: 'lucide:cpu',
    items: [],
    title: 'CPU',
    usage: 11.1,
    usageLabel: '总使用率',
    ...overrides,
  };
}

it('使用率为 11.1（success）时进度条显示 11.1%，没有状态图标', async () => {
  const { errors, progresses } = await mountMetricCard(makeCard({ usage: 11.1 }));

  expect(errors).toEqual([]);
  expect(progresses).toHaveLength(1);
  expect(progresses[0]!.classList.contains('is-success')).toBe(true);

  const text = progresses[0]!.querySelector('.el-progress__text');
  expect(text?.textContent?.trim()).toBe('11.1%');
  expect(text?.querySelector('.el-icon')).toBeNull();
  expect(text?.querySelector('svg')).toBeNull();
});

it('使用率为 80（warning）时进度条显示 80%，没有状态图标', async () => {
  const { errors, progresses } = await mountMetricCard(makeCard({ usage: 80 }));

  expect(errors).toEqual([]);
  expect(progresses).toHaveLength(1);
  expect(progresses[0]!.classList.contains('is-warning')).toBe(true);

  const text = progresses[0]!.querySelector('.el-progress__text');
  expect(text?.textContent?.trim()).toBe('80%');
  expect(text?.querySelector('.el-icon')).toBeNull();
  expect(text?.querySelector('svg')).toBeNull();
});

it('使用率为 95（exception）时进度条显示 95%，没有状态图标', async () => {
  const { errors, progresses } = await mountMetricCard(makeCard({ usage: 95 }));

  expect(errors).toEqual([]);
  expect(progresses).toHaveLength(1);
  expect(progresses[0]!.classList.contains('is-exception')).toBe(true);

  const text = progresses[0]!.querySelector('.el-progress__text');
  expect(text?.textContent?.trim()).toBe('95%');
  expect(text?.querySelector('.el-icon')).toBeNull();
  expect(text?.querySelector('svg')).toBeNull();
});

it('secondary 进度条（0.97）同样显示 0.97%，没有状态图标', async () => {
  const { errors, progresses } = await mountMetricCard(
    makeCard({
      icon: 'lucide:memory-stick',
      secondary: {
        label: 'Python',
        usage: 0.97,
      },
      title: '内存',
      usage: 62.5,
      usageLabel: '系统内存',
    }),
  );

  expect(errors).toEqual([]);
  expect(progresses).toHaveLength(2);

  const primaryText = progresses[0]!.querySelector('.el-progress__text');
  expect(primaryText?.textContent?.trim()).toBe('62.5%');
  expect(primaryText?.querySelector('.el-icon')).toBeNull();

  expect(progresses[1]!.classList.contains('is-success')).toBe(true);
  const secondaryText = progresses[1]!.querySelector('.el-progress__text');
  expect(secondaryText?.textContent?.trim()).toBe('0.97%');
  expect(secondaryText?.querySelector('.el-icon')).toBeNull();
  expect(secondaryText?.querySelector('svg')).toBeNull();
});
