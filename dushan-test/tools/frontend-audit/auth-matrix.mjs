import { join } from 'node:path';

import { atomicWriteJson, reason } from './evidence.mjs';
import { requestContext } from './recovery.mjs';

const VALID_ACCESS_MODES = new Set(['public', 'protected']);

export default async function runAuthMatrix(api) {
  await api.goto('/home');
  const spec = await api.readOpenApiSpec();
  const rows = [];
  const protectedOperations = [];
  const missingDeclarations = [];
  for (const [path, operations] of Object.entries(spec.paths)) {
    if (!path.startsWith('/admin-api/')) continue;
    for (const [method, operation] of Object.entries(operations)) {
      if (!['delete', 'get', 'patch', 'post', 'put'].includes(method))
        continue;
      const access =
        operation !== null && typeof operation === 'object'
          ? operation['x-route-access']
          : undefined;
      const hasValidMode =
        access !== null &&
        typeof access === 'object' &&
        typeof access.mode === 'string' &&
        VALID_ACCESS_MODES.has(access.mode);
      if (!hasValidMode) {
        missingDeclarations.push({
          method: method.toUpperCase(),
          path,
        });
      } else if (access.mode === 'public') {
        continue;
      }
      protectedOperations.push({
        path,
        method: method.toUpperCase(),
        name: `匿名鉴权 ${method.toUpperCase()} ${path}`,
      });
    }
  }
  await api.test('OpenAPI 路由访问声明完整性', async () => {
    if (missingDeclarations.length > 0) {
      await atomicWriteJson(
        join(api.output, 'missing-route-access.json'),
        missingDeclarations,
      );
    }
    api.assert.equal(
      missingDeclarations.length,
      0,
      '存在缺少或非法 x-route-access 声明的路由',
    );
    return { checkedProtected: protectedOperations.length };
  });
  const selected = protectedOperations.filter(({ name }) =>
    api.matchesFilter(name),
  );
  for (const item of protectedOperations) {
    const entry = await api.test(item.name, async () => {
      const path = item.path.replaceAll(/\{[^}]+\}/g, '9223372036854775000');
      const result = await api.request(path, {
        method: item.method,
        expectedCode: 1_004_001,
        auth: false,
        credentials: 'omit',
        data: ['PATCH', 'POST', 'PUT'].includes(item.method) ? {} : undefined,
      });
      api.assert.equal(result.http, 200);
      api.assert.equal(result.body.code, 1_004_001, '未按鉴权拒绝返回');
    });
    if (entry.status !== 'passed') continue;
    // 以实际观测到的匿名拒绝为准，不从请求计划生成证据。
    for (const call of entry.requests) {
      const context = requestContext.get(call);
      if (context.source !== 'browser-api-anonymous') continue;
      api.assert.ok(
        context.authorization === undefined &&
          context.expectedRecord === call &&
          context.expectedCode === 1_004_001 &&
          call.http === 200 &&
          call.code === 1_004_001 &&
          call.reason === reason.business,
        '匿名拒绝与本次探针不符',
      );
      rows.push(call);
    }
  }
  await atomicWriteJson(join(api.output, 'anonymous-matrix.json'), rows);
  api.assert.ok(selected.length > 0, '没有选中受保护的管理端操作');
  api.assert.deepEqual(
    rows.map(({ method, route }) => [method, route]),
    selected.map(({ method, path }) => [method, path]),
    '实测匿名拒绝与必测操作不一致',
  );
  return {
    expected: protectedOperations.length,
    selected: selected.length,
    verified: rows.length,
  };
}
