const PURE_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;
const ISO_DATETIME_PATTERN =
  /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(\.\d+)?)?([Zz]|[+-]\d{2}:?\d{2})?$/;
const EPOCH_MILLIS_PATTERN = /^\d{13}$/;

function isValidCalendarDate(
  year: number,
  month: number,
  day: number,
): boolean {
  const probe = new Date(Date.UTC(year, month - 1, day));
  return (
    probe.getUTCFullYear() === year &&
    probe.getUTCMonth() === month - 1 &&
    probe.getUTCDate() === day
  );
}

function parseOffset(offset: string | undefined): string | null {
  if (!offset || offset === "z" || offset === "Z") {
    return "Z";
  }
  const match = /^([+-])(\d{2}):?(\d{2})$/.exec(offset);
  if (!match) {
    return null;
  }
  const hours = Number(match[2]);
  const minutes = Number(match[3]);
  if (hours > 23 || minutes > 59) {
    return null;
  }
  return `${match[1]}${match[2]}:${match[3]}`;
}

/**
 * 校验并解析服务端纯日期字符串 `YYYY-MM-DD`，非法日历日期（如 `2026-02-30`）返回 `null`。
 */
export function parsePureDate(value: string): string | null {
  const trimmed = value.trim();
  const match = PURE_DATE_PATTERN.exec(trimmed);
  if (!match) {
    return null;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  return isValidCalendarDate(year, month, day) ? trimmed : null;
}

/**
 * 解析服务端或宿主返回的时间字符串：
 * - 不带时区偏移的日期时间按 UTC naive 解析（与 ai-native 后端约定一致）；
 * - 带 `Z` 或 `±HH:MM` / `±HHMM` 偏移及 13 位毫秒时间戳保持原时刻；
 * - 拒绝非规范格式、超界偏移、纯日期与自动进位的非法日历日期（如 `2026-02-30`）。
 */
export function parseServerDateTime(value: string): Date | null {
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }
  if (EPOCH_MILLIS_PATTERN.test(trimmed)) {
    const parsed = new Date(Number(trimmed));
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }
  if (PURE_DATE_PATTERN.test(trimmed)) {
    return null;
  }
  const match = ISO_DATETIME_PATTERN.exec(trimmed);
  if (!match) {
    return null;
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  const hour = Number(match[4]);
  const minute = Number(match[5]);
  const second = match[6] ? Number(match[6]) : 0;
  if (
    !isValidCalendarDate(year, month, day) ||
    hour > 23 ||
    minute > 59 ||
    second > 59
  ) {
    return null;
  }
  const offset = parseOffset(match[8]);
  if (offset === null) {
    return null;
  }
  const secondsPart = match[6] ? `:${match[6]}${match[7] ?? ""}` : ":00";
  const iso = `${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}${secondsPart}${offset}`;
  const parsed = new Date(iso);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/**
 * 解析按契约必须有效的服务端时间戳；遇到非法值时立即抛错。
 */
export function requireServerDateTime(value: string): Date {
  const parsed = parseServerDateTime(value);
  if (parsed === null) {
    throw new Error(`Invalid server datetime: ${value}`);
  }
  return parsed;
}

export type FormatDateTimeOptions = {
  fallback?: string;
  timeZone?: string;
};

/**
 * 统一格式化服务端与宿主时间戳：
 * - 空值返回 `fallback`（默认空串）；
 * - 合法纯日期 `YYYY-MM-DD` 不做时区换算，按原日期字符串展示；
 * - 合法日期时间按 UTC / 显式偏移换算到本地（或指定 `timeZone`）展示；
 * - 无法解析的原始展示文本按原样回显。
 */
export function formatDateTime(
  value: string | null | undefined,
  language: string,
  options?: FormatDateTimeOptions,
): string {
  const fallback = options?.fallback ?? "";
  const trimmed = value?.trim();
  if (!trimmed) {
    return fallback;
  }
  const pureDate = parsePureDate(trimmed);
  if (pureDate !== null) {
    return pureDate;
  }
  const parsed = parseServerDateTime(trimmed);
  if (!parsed) {
    return trimmed;
  }
  return options?.timeZone
    ? parsed.toLocaleString(language, { timeZone: options.timeZone })
    : parsed.toLocaleString(language);
}
