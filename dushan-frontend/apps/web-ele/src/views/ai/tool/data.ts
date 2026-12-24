import type { VbenFormSchema } from '#/adapter/form';
import type { VxeTableGridOptions } from '#/adapter/vxe-table';
import type { AiToolApi } from '#/api/ai/tool';

import { $te } from '@vben/locales';
import { preferences } from '@vben/preferences';

import { $t } from '#/locales';

type Route = AiToolApi.Route;
type Grant = AiToolApi.Grant;

export function routeName(row: Route) {
  return preferences.app.locale === 'en-US' && row.nameEn
    ? row.nameEn
    : row.summary;
}

export function reason(row: Route) {
  return preferences.app.locale === 'en-US' ? row.reasonEn : row.reasonZh;
}

export function moduleLabel(name: string) {
  const key = 'ai.modules.' + name;
  return $te(key) ? $t(key) : name;
}

export function fieldLabel(path: string) {
  return path === '$' ? $t('ai.allFields') : path;
}

export function policy(row: Route) {
  const parts = [row.requiresIdentity ? $t('ai.identity') : $t('ai.public')];
  for (const [label, mode, values] of [
    ['permissions', row.permissionMode, row.permissions],
    ['roles', row.roleMode, row.roles],
    ['scopes', row.scopeMode, row.scopes],
  ] as const) {
    if (values.length === 0) continue;
    if (
      label === 'roles' &&
      values.length === 1 &&
      values[0] === 'super_admin'
    ) {
      parts.push($t('ai.superAdminOnly'));
      continue;
    }
    const names = values.map((value) =>
      label === 'roles' && value === 'super_admin'
        ? $t('ai.superAdmin')
        : value,
    );
    parts.push($t('ai.' + label, [names.join($t('ai.' + mode))]));
  }
  return parts.join(' · ');
}
export function matchesRoute(row: Route, keyword: string) {
  const term = keyword.trim().toLowerCase();
  return [row.routeKey, row.summary, row.nameEn, ...row.permissions].some(
    (value) => value?.toLowerCase().includes(term),
  );
}

export function initialGrant({
  routeKey,
  definitionHash,
  initialFields,
}: Route): Grant {
  return { routeKey, definitionHash, resultFields: [...initialFields] };
}
export function createDraft(grants: Grant[]) {
  return new Map(
    grants.map((g) => [
      g.routeKey,
      { ...g, resultFields: [...g.resultFields] },
    ]),
  );
}

export function includesField(fields: string[], path: string) {
  return (
    fields.includes(path) ||
    fields.includes(path.split('.').at(-1)!.replace(/\[\]$/, ''))
  );
}

export function recommended(routes: Route[]) {
  return routes
    .filter(
      (row) =>
        row.advice === 'recommended' && row.effect === 'read' && row.evaluated,
    )
    .map((row) => initialGrant(row));
}
export function validGrant(row: Route, grant: Grant) {
  return (
    row.advice !== 'locked' &&
    row.definitionHash === grant.definitionHash &&
    grant.resultFields.length > 0 &&
    grant.resultFields.every((field) => row.selectableFields.includes(field))
  );
}

// Filters and expanded rows never participate in the replacement request.
export function review(catalog: AiToolApi.Catalog, grants: Grant[]) {
  const before = new Map(catalog.grants.map((g) => [g.routeKey, g]));
  const after = new Map(grants.map((g) => [g.routeKey, g]));
  const routes = new Map(catalog.routes.map((r) => [r.routeKey, r]));
  const risks: Route[] = [];
  const changes: {
    after: string[];
    before: string[];
    key: string;
    kind: 'add' | 'change' | 'remove';
    write: boolean;
  }[] = [];
  for (const key of new Set([...after.keys(), ...before.keys()])) {
    const row = routes.get(key);
    const old = before.get(key);
    const next = after.get(key);
    if (next) {
      if (!row || !validGrant(row, next))
        throw new Error('Invalid route or projection');
      if (row.advice === 'not_recommended' || !row.evaluated) risks.push(row);
      if (
        old &&
        old.definitionHash === next.definitionHash &&
        old.resultFields.length === next.resultFields.length &&
        old.resultFields.every((f) => next.resultFields.includes(f))
      )
        continue;
    }
    changes.push({
      key,
      kind: next ? (old ? 'change' : 'add') : 'remove',
      write: row?.effect === 'write',
      before: old ? old.resultFields : [],
      after: next ? next.resultFields : [],
    });
  }
  return {
    changes,
    risks,
    grants,
    version: catalog.version,
    catalogHash: catalog.catalogHash,
  };
}
export type Review = ReturnType<typeof review>;

export function useGridFormSchema(): VbenFormSchema[] {
  return [
    {
      component: 'Input',
      componentProps: { clearable: true, placeholder: $t('ai.searchHint') },
      fieldName: 'keyword',
      label: $t('ai.search'),
    },
  ];
}
export function useGridColumns(): VxeTableGridOptions<Route>['columns'] {
  return [
    { type: 'expand', width: 36, slots: { content: 'details' } },
    {
      field: 'enabled',
      width: 66,
      title: $t('ai.allow'),
      slots: { default: 'allow' },
    },
    {
      field: 'summary',
      align: 'left',
      minWidth: 210,
      title: $t('ai.route'),
      slots: { default: 'route' },
    },
    {
      field: 'effect',
      width: 94,
      title: $t('ai.effect'),
      slots: { default: 'effect' },
    },
    {
      field: 'advice',
      minWidth: 155,
      align: 'left',
      title: $t('ai.advice'),
      slots: { default: 'advice' },
    },
  ].map((column) => ({
    ...column,
    showOverflow: false,
  })) as VxeTableGridOptions<Route>['columns'];
}
