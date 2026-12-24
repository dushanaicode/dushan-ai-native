const CALENDAR_DATE_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})(?:$|[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?$)/;

/** 将日历日期规范化为 YYYY-MM-DD，不做时区换算，避免负时区前移一天。 */
export function normalizeCalendarDate(
  value: null | string | undefined,
): null | string {
  if (value === undefined || value === null || value === '') {
    return null;
  }
  if (typeof value !== 'string') {
    throw new TypeError('出生日期必须为 YYYY-MM-DD 格式字符串');
  }
  const trimmed = value.trim();
  if (trimmed === '') {
    return null;
  }
  const match = CALENDAR_DATE_PATTERN.exec(trimmed);
  if (!match) {
    throw new TypeError('出生日期格式无效，须为 YYYY-MM-DD');
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const parsed = new Date(Date.UTC(year, month - 1, day));
  if (
    parsed.getUTCFullYear() !== year ||
    parsed.getUTCMonth() !== month - 1 ||
    parsed.getUTCDate() !== day
  ) {
    throw new RangeError('出生日期不是合法的公历日期');
  }
  return `${match[1]}-${match[2]}-${match[3]}`;
}
