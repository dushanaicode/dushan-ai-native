import type { Options, Rule } from '@form-create/element-ui';

import formCreate from '@form-create/element-ui';

import { $t } from '#/locales';

const ALLOWED_API_PATH_RE = /^\/(?:system|infra)\/[\w/-]+$/;

function collectRuleConfigErrors(rules: unknown[], errors: string[]) {
  for (const item of rules) {
    if (!item || typeof item !== 'object') {
      continue;
    }
    const rule = item as Record<string, unknown>;
    const fieldLabel =
      (typeof rule.title === 'string' && rule.title.trim()) ||
      (typeof rule.field === 'string' && rule.field.trim()) ||
      String(rule.type ?? $t('page.infra.build.unnamedField'));
    const props =
      rule.props && typeof rule.props === 'object'
        ? (rule.props as Record<string, unknown>)
        : {};

    if (rule.type === 'NativeApiSelect') {
      const apiPath =
        typeof props.apiPath === 'string' ? props.apiPath.trim() : '';
      if (!apiPath || !ALLOWED_API_PATH_RE.test(apiPath)) {
        errors.push($t('page.infra.build.missingApiPath', [fieldLabel]));
      }
    } else if (rule.type === 'NativeDictSelect') {
      const dictType =
        typeof props.dictType === 'string' ? props.dictType.trim() : '';
      if (!dictType) {
        errors.push($t('page.infra.build.missingDictType', [fieldLabel]));
      }
    }

    if (Array.isArray(rule.children)) {
      collectRuleConfigErrors(rule.children, errors);
    }
  }
}

export function validateFormRules(rules: Rule[]): string[] {
  const errors: string[] = [];
  collectRuleConfigErrors(rules, errors);
  return errors;
}

/** 将序列化结果作为JS字符串字面量嵌入，保留引号、反斜杠和多行事件。 */
export function createVueForm(rules: Rule[], options: Options): string {
  const errors = validateFormRules(rules);
  if (errors.length > 0) {
    throw new Error(errors.join($t('page.infra.common.errorSeparator')));
  }
  const ruleJson = JSON.stringify(formCreate.toJson(rules)).replaceAll(
    '<',
    String.raw`\u003c`,
  );
  const optionJson = JSON.stringify(JSON.stringify(options)).replaceAll(
    '<',
    String.raw`\u003c`,
  );
  return `<script setup lang="ts">
import { getCurrentInstance, ref } from 'vue';
import formCreate from '@form-create/element-ui';
import { setupFormCreate } from '#/components/form-create/setup';

setupFormCreate(getCurrentInstance()!.appContext.app);
const FormCreate = formCreate.$form();
const rule = ref(formCreate.parseJson(${ruleJson}));
const option = ref(formCreate.parseJson(${optionJson}));
const values = ref({});
const emit = defineEmits<{ submit: [value: Record<string, unknown>] }>();
</script>

<template>
  <FormCreate v-model="values" :rule="rule" :option="option" @submit="emit('submit', $event)" />
</template>
`;
}
