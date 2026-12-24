import { formatDateTime, getCurrentTimezone } from '@vben/utils';

import dayjs from 'dayjs';

type PickerValue = Date | number | string;
type PickerModel = null | PickerValue | PickerValue[] | undefined;
type PickerChange = null | string | string[] | undefined;
type PickerListener = (value: PickerChange) => void;

interface DateTimePickerProps {
  modelValue?: PickerModel;
  type?: string;
  valueFormat?: string;
  'onUpdate:modelValue'?: PickerListener | PickerListener[];
  onChange?: PickerListener | PickerListener[];
}

/** 日期时间控件展示用户时区的墙钟时间，表单值保持后端的 UTC 口径。 */
export function getDateTimePickerProps(props: DateTimePickerProps) {
  const { modelValue, type, valueFormat } = props;
  if (type !== 'datetime' && type !== 'datetimerange') return {};

  const encode = (value: null | string | string[]): PickerChange => {
    if (!value) return type === 'datetimerange' ? undefined : value;
    const toUtc = (item: string) => {
      const date = dayjs.tz(item, getCurrentTimezone()).utc();
      // 范围及拆分后的起止参数均按数据库 UTC naive 比较，保留字符串载荷。
      return date.format(
        type === 'datetime' && valueFormat
          ? valueFormat
          : 'YYYY-MM-DDTHH:mm:ss',
      );
    };
    return Array.isArray(value)
      ? value.map((item) => toUtc(item))
      : toUtc(value);
  };
  const notify = (
    listener: PickerListener | PickerListener[] | undefined,
    value: PickerChange,
  ) => {
    for (const callback of Array.isArray(listener) ? listener : [listener]) {
      callback?.(value);
    }
  };

  let displayValue: null | string | string[];
  if (Array.isArray(modelValue)) {
    displayValue = modelValue.map((value) => formatDateTime(value));
  } else {
    displayValue = modelValue === null ? null : formatDateTime(modelValue);
  }

  return {
    modelValue: displayValue,
    valueFormat: 'YYYY-MM-DD HH:mm:ss',
    'onUpdate:modelValue': (value: null | string | string[]) =>
      notify(props['onUpdate:modelValue'], encode(value)),
    onChange: (value: null | string | string[]) =>
      notify(props.onChange, encode(value)),
  };
}
