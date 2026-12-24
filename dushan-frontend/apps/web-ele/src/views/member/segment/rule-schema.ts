import type { MemberSegmentApi } from '#/api/member/segment';

import { formatDateTime, getCurrentTimezone } from '@vben/utils';

import dayjs from 'dayjs';

import { normalizeCalendarDate } from '#/api/member/calendar-date';
import { $t } from '#/locales';

export type SegmentFieldKind =
  | 'array'
  | 'date'
  | 'datetime'
  | 'id'
  | 'number'
  | 'string';

export type SegmentOperator =
  | 'contains'
  | 'eq'
  | 'gt'
  | 'gte'
  | 'in'
  | 'is_not_null'
  | 'is_null'
  | 'lt'
  | 'lte'
  | 'ne'
  | 'not_contains'
  | 'not_in';

export interface SegmentFieldMeta {
  field: string;
  group: string;
  kind: SegmentFieldKind;
  label: string;
}

export interface SegmentConditionDraft {
  field: string;
  operator: SegmentOperator;
  uid: string;
  value: null | number | number[] | string | string[] | undefined;
}

export interface SegmentRuleGroupDraft {
  conditions: SegmentConditionDraft[];
  groups: SegmentRuleGroupDraft[];
  logicalOperator: MemberSegmentApi.LogicalOperator;
  uid: string;
}

export const MAX_RULE_DEPTH = 10;

const DECIMAL_ID_PATTERN = /^[0-9]{1,19}$/;

/** 与后端 MemberSegmentServiceImpl 白名单完全对齐的 17 个会员属性字段。 */
export const SEGMENT_FIELDS: readonly SegmentFieldMeta[] = [
  {
    field: 'point',
    group: 'page.member.rule.numbers',
    kind: 'number',
    label: 'page.member.user.pointBalance',
  },
  {
    field: 'experience',
    group: 'page.member.rule.numbers',
    kind: 'number',
    label: 'page.member.user.memberExperience',
  },
  {
    field: 'sex',
    group: 'page.member.rule.numbers',
    kind: 'number',
    label: 'page.member.user.sex',
  },
  {
    field: 'status',
    group: 'page.member.rule.numbers',
    kind: 'number',
    label: 'page.member.user.status',
  },
  {
    field: 'register_terminal',
    group: 'page.member.rule.numbers',
    kind: 'number',
    label: 'page.member.user.registerTerminal',
  },
  {
    field: 'level_id',
    group: 'page.member.rule.references',
    kind: 'id',
    label: 'page.member.user.level',
  },
  {
    field: 'group_id',
    group: 'page.member.rule.references',
    kind: 'id',
    label: 'page.member.user.group',
  },
  {
    field: 'area_id',
    group: 'page.member.rule.references',
    kind: 'id',
    label: 'page.member.rule.areaId',
  },
  {
    field: 'nickname',
    group: 'page.member.rule.basicText',
    kind: 'string',
    label: 'page.member.user.nickname',
  },
  {
    field: 'mobile',
    group: 'page.member.rule.basicText',
    kind: 'string',
    label: 'page.member.user.mobile',
  },
  {
    field: 'email',
    group: 'page.member.rule.basicText',
    kind: 'string',
    label: 'page.member.user.email',
  },
  {
    field: 'username',
    group: 'page.member.rule.basicText',
    kind: 'string',
    label: 'page.member.user.username',
  },
  {
    field: 'name',
    group: 'page.member.rule.basicText',
    kind: 'string',
    label: 'page.member.user.name',
  },
  {
    field: 'birthday',
    group: 'page.member.rule.dates',
    kind: 'date',
    label: 'page.member.user.birthday',
  },
  {
    field: 'login_date',
    group: 'page.member.rule.dates',
    kind: 'datetime',
    label: 'page.member.user.lastLoginDate',
  },
  {
    field: 'create_time',
    group: 'page.member.rule.dates',
    kind: 'datetime',
    label: 'page.member.user.registerDate',
  },
  {
    field: 'tag_ids',
    group: 'page.member.rule.tags',
    kind: 'array',
    label: 'page.member.user.tag',
  },
] as const;

export const SEGMENT_OPERATOR_LABELS: Record<SegmentOperator, string> = {
  contains: 'page.member.rule.contains',
  eq: 'page.member.rule.eq',
  gt: 'page.member.rule.gt',
  gte: 'page.member.rule.gte',
  in: 'page.member.rule.in',
  is_not_null: 'page.member.rule.isNotNull',
  is_null: 'page.member.rule.isNull',
  lt: 'page.member.rule.lt',
  lte: 'page.member.rule.lte',
  ne: 'page.member.rule.ne',
  not_contains: 'page.member.rule.notContains',
  not_in: 'page.member.rule.notIn',
};

const OPERATORS_BY_KIND: Record<
  SegmentFieldKind,
  readonly [SegmentOperator, ...SegmentOperator[]]
> = {
  array: ['contains', 'not_contains', 'in', 'not_in'],
  date: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'is_null', 'is_not_null'],
  datetime: ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'is_null', 'is_not_null'],
  id: [
    'eq',
    'ne',
    'gt',
    'gte',
    'lt',
    'lte',
    'in',
    'not_in',
    'is_null',
    'is_not_null',
  ],
  number: [
    'eq',
    'ne',
    'gt',
    'gte',
    'lt',
    'lte',
    'in',
    'not_in',
    'is_null',
    'is_not_null',
  ],
  string: [
    'eq',
    'ne',
    'contains',
    'not_contains',
    'in',
    'not_in',
    'is_null',
    'is_not_null',
  ],
};

export type SegmentRuleValidationResult<T> =
  | { error: string; ok: false; value?: undefined }
  | { error?: undefined; ok: true; value: T };

let uidCounter = 0;

function nextUid(prefix: string) {
  uidCounter += 1;
  return `${prefix}-${uidCounter}`;
}

export function getSegmentFieldMeta(field: string): SegmentFieldMeta {
  const meta = SEGMENT_FIELDS.find((item) => item.field === field);
  if (!meta) {
    throw new Error($t('page.member.rule.unsupportedField', [field]));
  }
  return meta;
}

export function getAllowedOperators(
  field: string,
): readonly [SegmentOperator, ...SegmentOperator[]] {
  return OPERATORS_BY_KIND[getSegmentFieldMeta(field).kind];
}

export function isNullOperator(operator: SegmentOperator): boolean {
  return operator === 'is_null' || operator === 'is_not_null';
}

export function isListOperator(operator: SegmentOperator): boolean {
  return operator === 'in' || operator === 'not_in';
}

export function defaultValueFor(
  field: string,
  operator: SegmentOperator,
): SegmentConditionDraft['value'] {
  if (isNullOperator(operator)) {
    return null;
  }
  if (isListOperator(operator)) {
    return [];
  }
  const kind = getSegmentFieldMeta(field).kind;
  return kind === 'string' ? '' : undefined;
}

export function createDefaultCondition(field = 'point'): SegmentConditionDraft {
  const [operator] = getAllowedOperators(field);
  return {
    field,
    operator,
    uid: nextUid('cond'),
    value: defaultValueFor(field, operator),
  };
}

export function createEmptyRuleGroup(
  logicalOperator: MemberSegmentApi.LogicalOperator = 'and',
): SegmentRuleGroupDraft {
  return {
    conditions: [],
    groups: [],
    logicalOperator,
    uid: nextUid('group'),
  };
}

function isBirthday(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  try {
    // 分群只接受原样的日历日期，不能截断时刻或去掉时区。
    return normalizeCalendarDate(value) === value;
  } catch (error) {
    if (error instanceof RangeError || error instanceof TypeError) return false;
    throw error;
  }
}

function utcIsoToLocalDisplay(value: unknown): string | undefined {
  if (typeof value !== 'string' || !value) {
    return undefined;
  }
  return formatDateTime(value) || value;
}

function localDisplayToUtcIso(value: unknown): string | undefined {
  if (typeof value !== 'string' || !value.trim()) {
    return undefined;
  }
  const parsed = dayjs.tz(value.trim(), getCurrentTimezone());
  if (!parsed.isValid()) {
    return undefined;
  }
  return parsed.utc().format('YYYY-MM-DDTHH:mm:ss');
}

export class SegmentRuleParseError extends Error {}

/** 将后端返回的规则表达式转换为编辑器草稿结构。 */
export function parseRuleExpressionToDraft(
  expression: MemberSegmentApi.SegmentRuleExpressionVO,
  groupPath = $t('page.member.rule.root'),
): SegmentRuleGroupDraft {
  if (
    expression.logicalOperator !== 'and' &&
    expression.logicalOperator !== 'or'
  ) {
    throw new SegmentRuleParseError(
      $t('page.member.rule.invalidLogical', [
        groupPath,
        String(expression.logicalOperator),
      ]),
    );
  }
  const logicalOperator: MemberSegmentApi.LogicalOperator =
    expression.logicalOperator;
  if (
    !Array.isArray(expression.conditions) ||
    !Array.isArray(expression.groups)
  ) {
    throw new SegmentRuleParseError(
      $t('page.member.rule.invalidStructure', [groupPath]),
    );
  }
  return {
    conditions: expression.conditions.map((cond, index) => {
      const meta = SEGMENT_FIELDS.find((item) => item.field === cond.field);
      if (!meta) {
        throw new SegmentRuleParseError(
          $t('page.member.rule.invalidField', [
            groupPath,
            index + 1,
            String(cond.field),
          ]),
        );
      }
      const allowed = OPERATORS_BY_KIND[meta.kind];
      const operator = cond.operator as SegmentOperator;
      if (!allowed.includes(operator)) {
        throw new SegmentRuleParseError(
          $t('page.member.rule.invalidOperator', [
            groupPath,
            index + 1,
            $t(meta.label),
            String(cond.operator),
          ]),
        );
      }
      let value: SegmentConditionDraft['value'];
      if (isNullOperator(operator)) {
        value = null;
      } else if (meta.kind === 'date') {
        if (!isBirthday(cond.value)) {
          throw new SegmentRuleParseError(
            $t('page.member.user.invalidCalendarDate'),
          );
        }
        value = cond.value;
      } else if (meta.kind === 'datetime') {
        value = utcIsoToLocalDisplay(cond.value);
      } else if (isListOperator(operator) && Array.isArray(cond.value)) {
        value =
          meta.kind === 'number'
            ? cond.value.map(Number)
            : cond.value.map(String);
      } else if (meta.kind === 'number' && typeof cond.value === 'number') {
        value = cond.value;
      } else if (cond.value === null || cond.value === undefined) {
        value = undefined;
      } else {
        value = String(cond.value);
      }
      return {
        field: cond.field,
        operator,
        uid: nextUid('cond'),
        value,
      };
    }),
    groups: expression.groups.map((child, index) =>
      parseRuleExpressionToDraft(
        child,
        $t('page.member.rule.subgroupPath', [groupPath, index + 1]),
      ),
    ),
    logicalOperator,
    uid: nextUid('group'),
  };
}

function parseStrictInt(raw: unknown): null | number {
  if (typeof raw === 'number' && Number.isInteger(raw)) {
    return raw;
  }
  if (typeof raw === 'string' && /^-?\d+$/.test(raw.trim())) {
    const parsed = Number(raw.trim());
    return Number.isSafeInteger(parsed) ? parsed : null;
  }
  return null;
}

function validateAndSerializeCondition(
  cond: SegmentConditionDraft,
): SegmentRuleValidationResult<MemberSegmentApi.SegmentConditionVO> {
  const meta = SEGMENT_FIELDS.find((item) => item.field === cond.field);
  if (!meta) {
    return {
      error: $t('page.member.rule.unknownField', [cond.field]),
      ok: false,
    };
  }
  const allowed = OPERATORS_BY_KIND[meta.kind];
  if (!allowed.includes(cond.operator)) {
    return {
      error: $t('page.member.rule.operatorMismatch', [$t(meta.label)]),
      ok: false,
    };
  }

  if (isNullOperator(cond.operator)) {
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: null },
    };
  }

  if (meta.kind === 'number') {
    if (isListOperator(cond.operator)) {
      const items = Array.isArray(cond.value) ? cond.value : [];
      if (items.length === 0) {
        return {
          error: $t('page.member.rule.integerRequired', [$t(meta.label)]),
          ok: false,
        };
      }
      const parsed: number[] = [];
      for (const item of items) {
        const num = parseStrictInt(item);
        if (num === null) {
          return {
            error: $t('page.member.rule.integerOnly', [$t(meta.label)]),
            ok: false,
          };
        }
        parsed.push(num);
      }
      return {
        ok: true,
        value: { field: cond.field, operator: cond.operator, value: parsed },
      };
    }
    const num = parseStrictInt(cond.value);
    if (num === null) {
      return {
        error: $t('page.member.rule.validInteger', [$t(meta.label)]),
        ok: false,
      };
    }
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: num },
    };
  }

  if (meta.kind === 'id') {
    if (isListOperator(cond.operator)) {
      const items = Array.isArray(cond.value) ? cond.value : [];
      if (items.length === 0) {
        return {
          error: $t('page.member.rule.idRequired', [$t(meta.label)]),
          ok: false,
        };
      }
      const normalized = items.map((item) => String(item).trim());
      if (normalized.some((item) => !DECIMAL_ID_PATTERN.test(item))) {
        return {
          error: $t('page.member.rule.numericId', [$t(meta.label)]),
          ok: false,
        };
      }
      return {
        ok: true,
        value: {
          field: cond.field,
          operator: cond.operator,
          value: normalized,
        },
      };
    }
    const text =
      cond.value === null || cond.value === undefined
        ? ''
        : String(cond.value).trim();
    if (!DECIMAL_ID_PATTERN.test(text)) {
      return {
        error: $t('page.member.rule.validId', [$t(meta.label)]),
        ok: false,
      };
    }
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: text },
    };
  }

  if (meta.kind === 'string') {
    if (isListOperator(cond.operator)) {
      const items = Array.isArray(cond.value) ? cond.value : [];
      if (items.length === 0) {
        return {
          error: $t('page.member.rule.matchRequired', [$t(meta.label)]),
          ok: false,
        };
      }
      return {
        ok: true,
        value: {
          field: cond.field,
          operator: cond.operator,
          value: items.map(String),
        },
      };
    }
    const text = typeof cond.value === 'string' ? cond.value : '';
    if (
      (cond.operator === 'contains' || cond.operator === 'not_contains') &&
      !text
    ) {
      return {
        error: $t('page.member.rule.containsRequired', [$t(meta.label)]),
        ok: false,
      };
    }
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: text },
    };
  }

  if (meta.kind === 'date') {
    if (!isBirthday(cond.value)) {
      return { error: $t('page.member.user.invalidCalendarDate'), ok: false };
    }
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: cond.value },
    };
  }

  if (meta.kind === 'datetime') {
    const iso = localDisplayToUtcIso(cond.value);
    if (!iso) {
      return {
        error: $t('page.member.rule.dateRequired', [$t(meta.label)]),
        ok: false,
      };
    }
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: iso },
    };
  }

  // array: tag_ids
  if (isListOperator(cond.operator)) {
    const items = Array.isArray(cond.value) ? cond.value : [];
    const normalized = items.map((item) => String(item).trim()).filter(Boolean);
    if (normalized.length === 0) {
      return {
        error: $t('page.member.rule.tagsRequired', [$t(meta.label)]),
        ok: false,
      };
    }
    return {
      ok: true,
      value: { field: cond.field, operator: cond.operator, value: normalized },
    };
  }
  const tagId =
    cond.value === null || cond.value === undefined
      ? ''
      : String(cond.value).trim();
  if (!tagId) {
    return {
      error: $t('page.member.rule.tagRequired', [$t(meta.label)]),
      ok: false,
    };
  }
  return {
    ok: true,
    value: { field: cond.field, operator: cond.operator, value: tagId },
  };
}

function serializeGroup(
  group: SegmentRuleGroupDraft,
  depth: number,
): SegmentRuleValidationResult<MemberSegmentApi.SegmentRuleExpressionVO> {
  if (depth > MAX_RULE_DEPTH) {
    return {
      error: $t('page.member.rule.maxDepth', [MAX_RULE_DEPTH]),
      ok: false,
    };
  }
  if (group.logicalOperator !== 'and' && group.logicalOperator !== 'or') {
    return {
      error: $t('page.member.rule.unknownLogical', [
        String(group.logicalOperator),
      ]),
      ok: false,
    };
  }
  const conditions: MemberSegmentApi.SegmentConditionVO[] = [];
  for (const cond of group.conditions) {
    const result = validateAndSerializeCondition(cond);
    if (!result.ok) {
      if (!result.error) {
        throw new Error($t('page.member.rule.conditionValidation'));
      }
      return { error: result.error, ok: false };
    }
    conditions.push(result.value);
  }
  const groups: MemberSegmentApi.SegmentRuleExpressionVO[] = [];
  for (const child of group.groups) {
    const result = serializeGroup(child, depth + 1);
    if (!result.ok) {
      if (!result.error) {
        throw new Error($t('page.member.rule.groupValidation'));
      }
      return { error: result.error, ok: false };
    }
    groups.push(result.value);
  }
  return {
    ok: true,
    value: {
      conditions,
      groups,
      logicalOperator: group.logicalOperator,
    },
  };
}

/** 校验编辑器规则草稿并输出后端可直接提交的 SegmentRuleExpressionVO。 */
export function validateAndBuildRuleExpression(
  draft: SegmentRuleGroupDraft,
): SegmentRuleValidationResult<MemberSegmentApi.SegmentRuleExpressionVO> {
  return serializeGroup(draft, 0);
}
