import type { AiToolApi } from '../../../dushan-frontend/apps/web-ele/src/api/ai/tool';

import { expect, it } from 'vitest';

import {
  createDraft,
  includesField,
  initialGrant,
  matchesRoute,
  recommended,
  review,
  validGrant,
} from '../../../dushan-frontend/apps/web-ele/src/views/ai/tool/data';

const read: AiToolApi.Route = {
  routeKey: 'GET /positions',
  method: 'GET',
  path: '/positions',
  module: 'system',
  summary: '获得岗位分页列表',
  nameEn: 'List positions',
  permissions: ['system:post:query'],
  permissionMode: 'all',
  roles: [],
  roleMode: 'any',
  scopes: [],
  scopeMode: 'all',
  requiresIdentity: true,
  realm: 'account',
  domain: 'admin',
  effect: 'read',
  advice: 'recommended',
  evaluated: true,
  initialFields: ['id', 'name'],
  selectableFields: ['id', 'name'],
  sensitiveFields: ['phone'],
  freeTextFields: [],
  definitionHash: 'a'.repeat(64),
  parameterSchema: null,
  reasonZh: '',
  reasonEn: '',
  tags: [],
};
const original: AiToolApi.Route = {
  ...read,
  routeKey: 'POST /roles',
  effect: 'write',
  advice: 'not_recommended',
  method: 'POST',
  path: '/roles',
  summary: '更新角色',
  nameEn: 'Edit role',
  permissions: ['system:role:update'],
};
const hidden: AiToolApi.Route = {
  ...original,
  routeKey: 'POST /unknown',
  path: '/unknown',
  module: 'example',
  evaluated: false,
};
const locked: AiToolApi.Route = {
  ...original,
  routeKey: 'POST /keys',
  advice: 'locked',
};
const optional: AiToolApi.Route = {
  ...read,
  routeKey: 'GET /more',
  advice: 'optional',
};
const catalog: AiToolApi.Catalog = {
  version: 3,
  catalogHash: 'b'.repeat(64),
  mode: 'read_only',
  routes: [original, read, hidden, locked, optional],
  grants: [initialGrant(original)],
};
it('searches both names regardless of the display language', () => {
  expect(matchesRoute(original, '更新角色')).toBe(true);
  expect(matchesRoute(original, '  EDIT Role ')).toBe(true);
  expect(matchesRoute({ ...original, nameEn: null }, 'Edit role')).toBe(false);
});
it('reviews old, collapsed and filtered grants from the complete draft, even in read-only mode', () => {
  const visible = catalog.routes.filter(
    (r) => r.module === 'system' && matchesRoute(r, 'POST:QUERY'),
  );
  expect(visible).toEqual([read, optional]);
  const grants = [...catalog.grants, initialGrant(hidden), initialGrant(read)];
  const result = review(catalog, grants);
  expect(result.risks).toEqual([original, hidden]);
  expect(result.changes.map((c) => c.key)).toEqual([
    hidden.routeKey,
    read.routeKey,
  ]);
  expect(review(catalog, [initialGrant(read)]).risks).toEqual([]);
});
it('replaces all grants with evaluated recommended reads and reports the removed write', () => {
  const draft = recommended(catalog.routes);
  expect(draft).toEqual([initialGrant(read)]);
  expect(review(catalog, draft).changes).toContainEqual(
    expect.objectContaining({
      key: original.routeKey,
      kind: 'remove',
      write: true,
    }),
  );
  expect(review(catalog, []).grants).toEqual([]);
});
it('keeps the saved fields intact while editing nested result projections', () => {
  const originalGrant = initialGrant(read);
  const draft = createDraft([originalGrant]);
  const entry = draft.get(read.routeKey)!;
  entry.resultFields.splice(1, 1);
  expect(originalGrant.resultFields).toEqual(['id', 'name']);
  expect(
    review({ ...catalog, grants: [originalGrant] }, [entry]).changes[0]?.kind,
  ).toBe('change');
  expect(includesField(['remark'], 'items[].remark')).toBe(true);
  expect(includesField(['remark'], 'items[].remarkId')).toBe(false);
});
it('blocks locked routes, stale definitions, empty and sensitive projections', () => {
  expect(() => review(catalog, [initialGrant(locked)])).toThrow();
  for (const resultFields of [[], ['phone']])
    expect(validGrant(read, { ...initialGrant(read), resultFields })).toBe(
      false,
    );
  expect(
    validGrant(read, { ...initialGrant(read), definitionHash: 'stale' }),
  ).toBe(false);
});
