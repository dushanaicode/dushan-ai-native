import type { VbenFormSchema } from '#/adapter/form';

import { h } from 'vue';

import { i18n } from '@vben/locales';

import { z } from '#/adapter/form';
import { $t } from '#/locales';
import { buildDocUrl, useDocLinkConfig } from '#/services/doc-links';

function withGuide(description: string, topic: 'assignment' | 'capacity') {
  const { docSite } = useDocLinkConfig();
  if (!docSite) return description;

  const locale = i18n.global.locale.value === 'zh-CN' ? 'zh-hans' : 'en';
  const path = `${locale}/dushan-ai-native/modules/im/${topic}`;
  return h('span', [
    description,
    h(
      'a',
      {
        class: 'ml-1 whitespace-nowrap text-primary hover:underline',
        href: buildDocUrl(docSite, path, {
          channel: 'doc_alert',
          content: path,
        }),
        rel: 'noopener noreferrer',
        target: '_blank',
      },
      $t('page.im.config.viewGuide'),
    ),
  ]);
}

export function useFormSchema(isDisabled: () => boolean): VbenFormSchema[] {
  const capacityError = $t('page.im.config.capacityError');
  return [
    {
      component: 'RadioGroup',
      componentProps: () => ({
        disabled: isDisabled(),
        options: [
          { label: $t('page.im.config.claim'), value: 'claim' },
          { label: $t('page.im.config.auto'), value: 'auto' },
        ],
      }),
      description: () => withGuide($t('page.im.config.modeHelp'), 'assignment'),
      fieldName: 'assignmentMode',
      label: $t('page.im.config.mode'),
      rules: z.enum(['claim', 'auto'], {
        message: $t('page.im.config.modeError'),
      }),
    },
    {
      component: 'InputNumber',
      componentProps: () => ({
        disabled: isDisabled(),
        placeholder: $t('page.im.config.range'),
        style: { width: '180px' },
      }),
      description: () =>
        withGuide($t('page.im.config.capacityHelp'), 'capacity'),
      fieldName: 'maxConcurrentPerAgent',
      label: $t('page.im.config.capacity'),
      rules: z
        .number({ message: capacityError })
        .int(capacityError)
        .min(1, capacityError)
        .max(100, capacityError),
    },
  ];
}
