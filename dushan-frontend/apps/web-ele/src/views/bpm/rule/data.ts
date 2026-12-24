import type { VbenFormSchema } from '#/adapter/form';
import type { ApprovalRule } from '#/api/bpm';

import { parseRule } from '#/api/bpm';
import { formatFen, parseFen } from '#/api/crm/receivable';
import { $t } from '#/locales';
import { createUserSelectPorts } from '#/services/user-select/ports';

export function formValues(rule: ApprovalRule) {
  return {
    enabled: rule.enabled,
    firstUserIds: rule.firstUserIds,
    threshold: rule.thresholdFen === null ? '' : formatFen(rule.thresholdFen),
    secondUserIds: rule.secondUserIds,
    ccUserIds: rule.ccUserIds,
  };
}

export type RuleFields = ReturnType<typeof formValues>;

export function buildRule(rule: ApprovalRule, values: RuleFields) {
  const { threshold, enabled, firstUserIds, secondUserIds, ccUserIds } = values;
  const thresholdFen = threshold === '' ? null : parseFen(threshold);
  if (threshold !== '' && thresholdFen === null) return 'invalidAmount';
  return parseRule({
    bizType: rule.bizType,
    version: rule.version,
    enabled,
    firstUserIds,
    thresholdFen,
    secondUserIds,
    ccUserIds,
  });
}

export function matchesSave(sent: ApprovalRule, saved: ApprovalRule) {
  return (
    saved.version === sent.version + 1 &&
    saved.enabled === sent.enabled &&
    saved.thresholdFen === sent.thresholdFen &&
    (['firstUserIds', 'secondUserIds', 'ccUserIds'] as const).every(
      (key) =>
        saved[key].length === sent[key].length &&
        saved[key].every((id) => sent[key].includes(id)),
    )
  );
}

export function useFormSchema(disabled: () => boolean): VbenFormSchema[] {
  const ports = createUserSelectPorts();
  const group = (
    fieldName: 'ccUserIds' | 'firstUserIds' | 'secondUserIds',
  ): VbenFormSchema => ({
    fieldName,
    component: 'UserSelectFormField',
    componentProps: () => ({ multiple: true, ports, disabled: disabled() }),
    label: $t(`bpm.${fieldName}`),
  });
  return [
    {
      component: 'Switch',
      fieldName: 'enabled',
      label: $t('bpm.enabled'),
      componentProps: () => ({ disabled: disabled() }),
    },
    group('firstUserIds'),
    {
      component: 'Input',
      fieldName: 'threshold',
      label: $t('bpm.threshold'),
      componentProps: () => ({
        disabled: disabled(),
        inputmode: 'decimal',
        placeholder: $t('bpm.optionalThreshold'),
      }),
    },
    group('secondUserIds'),
    group('ccUserIds'),
  ];
}
