import { afterEach, describe, expect, it, vi } from 'vitest';

import { getDateTimePickerProps } from '../../dushan-frontend/apps/web-ele/src/adapter/component/date-picker';
import { getRangePickerDefaultProps } from '../../dushan-frontend/apps/web-ele/src/utils/range-picker';
import { setCurrentTimezone } from '../../dushan-frontend/packages/@core/base/shared/src/utils/date';

function formatWallTime(value: Date) {
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())} ${pad(value.getHours())}:${pad(value.getMinutes())}:${pad(value.getSeconds())}`;
}

afterEach(() => {
  setCurrentTimezone();
  vi.useRealTimers();
});

describe('日期范围快捷项时区', () => {
  it('快捷项的今天按用户时区取日期，控件墙钟与范围转换一致', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-10-17T06:30:00Z'));
    setCurrentTimezone('America/Los_Angeles');
    const today = getRangePickerDefaultProps().shortcuts?.[0] as {
      value: () => Date[];
    };
    const range = today.value();
    const wallTimes = range.map((value) => formatWallTime(value));
    expect(wallTimes).toEqual(['2026-10-16 00:00:00', '2026-10-16 23:59:59']);
    const write = vi.fn();
    getDateTimePickerProps({
      type: 'datetimerange',
      'onUpdate:modelValue': write,
    })['onUpdate:modelValue']?.(wallTimes);
    expect(write).toHaveBeenLastCalledWith([
      '2026-10-16T07:00:00',
      '2026-10-17T06:59:59',
    ]);
  });

  it('切换为东八区时，快捷项今天与昨天均按所选时区取日期并与范围转换一致', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-10-17T06:30:00Z'));
    setCurrentTimezone('Asia/Shanghai');
    const shortcuts = getRangePickerDefaultProps().shortcuts as Array<{
      value: () => Date[];
    }>;
    const todayWallTimes = shortcuts[0]!
      .value()
      .map((value) => formatWallTime(value));
    const yesterdayWallTimes = shortcuts[1]!
      .value()
      .map((value) => formatWallTime(value));
    expect(todayWallTimes).toEqual([
      '2026-10-17 00:00:00',
      '2026-10-17 23:59:59',
    ]);
    expect(yesterdayWallTimes).toEqual([
      '2026-10-16 00:00:00',
      '2026-10-16 23:59:59',
    ]);
    const write = vi.fn();
    getDateTimePickerProps({
      type: 'datetimerange',
      'onUpdate:modelValue': write,
    })['onUpdate:modelValue']?.(todayWallTimes);
    expect(write).toHaveBeenLastCalledWith([
      '2026-10-16T16:00:00',
      '2026-10-17T15:59:59',
    ]);
  });
});
