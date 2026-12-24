import type { DatePickerProps } from 'element-plus';

import { $t } from '@vben/locales';
import { getCurrentTimezone } from '@vben/utils';

import dayjs from 'dayjs';

export function getRangePickerDefaultProps(): Partial<DatePickerProps> {
  // Element Plus 快捷项接受浏览器本地 Date；这里只传用户时区的墙钟分量。
  const range = (start: dayjs.Dayjs, end: dayjs.Dayjs): [Date, Date] =>
    [start, end].map((value) =>
      dayjs(value.format('YYYY-MM-DD HH:mm:ss.SSS')).toDate(),
    ) as [Date, Date];
  const now = () => dayjs().tz(getCurrentTimezone());
  const periods = [
    ['today', () => range(now().startOf('day'), now().endOf('day'))],
    [
      'yesterday',
      () => {
        const yesterday = now().subtract(1, 'day');
        return range(yesterday.startOf('day'), yesterday.endOf('day'));
      },
    ],
    ['last7Days', () => range(now().subtract(6, 'day').startOf('day'), now())],
    [
      'last30Days',
      () => range(now().subtract(29, 'day').startOf('day'), now()),
    ],
    ['thisWeek', () => range(now().startOf('week'), now())],
    [
      'lastWeek',
      () => {
        const lastWeek = now().subtract(1, 'week');
        return range(lastWeek.startOf('week'), lastWeek.endOf('week'));
      },
    ],
    ['thisMonth', () => range(now().startOf('month'), now())],
    [
      'lastMonth',
      () => {
        const lastMonth = now().subtract(1, 'month');
        return range(lastMonth.startOf('month'), lastMonth.endOf('month'));
      },
    ],
  ] as const;
  return {
    defaultTime: [new Date(2000, 0, 1), new Date(2000, 0, 1, 23, 59, 59)],
    endPlaceholder: $t('utils.rangePicker.endTime'),
    format: 'YYYY-MM-DD HH:mm:ss',
    rangeSeparator: $t('utils.rangePicker.separator'),
    shortcuts: periods.map(([key, value]) => ({
      text: $t(`utils.rangePicker.${key}`),
      value,
    })),
    startPlaceholder: $t('utils.rangePicker.beginTime'),
  };
}
