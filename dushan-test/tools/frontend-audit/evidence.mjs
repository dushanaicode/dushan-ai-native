import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';
import { existsSync } from 'node:fs';
import { open, readFile, rename, unlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import process from 'node:process';
import { isDeepStrictEqual } from 'node:util';

export async function atomicWriteJson(targetPath, data) {
  const append = targetPath.endsWith('.ndjson');
  // 阶段索引的独占临时文件同时保护读改写，避免并发阶段互相覆盖。
  const tempPath = append
    ? `${targetPath}.tmp`
    : `${targetPath}.${process.pid}.${randomUUID()}.tmp`;
  const file = await open(tempPath, 'wx');
  try {
    try {
      if (append && existsSync(targetPath)) {
        await file.writeFile(await readFile(targetPath));
      }
      const content = append ? `${JSON.stringify(data)}\n` : JSON.stringify(data, null, 2);
      await file.writeFile(content, 'utf8');
    } finally {
      await file.close();
    }
    await rename(tempPath, targetPath);
  } catch (error) {
    if (existsSync(tempPath)) {
      await unlink(tempPath);
    }
    throw error;
  }
}

export async function beginPhase(output) {
  const attemptId = randomUUID();
  await atomicWriteJson(join(output, 'phase-summary.json'), { attemptId, status: 'running' });
  return attemptId;
}

function resultsDigest(results) {
  return createHash('sha256').update(JSON.stringify(results)).digest('hex');
}

function completedStatus(meta) {
  if (meta.phase !== 'auth-matrix') return 'passed';
  const { expected, selected, verified, filtered } = meta.anonymousCoverage;
  assert.ok(verified > 0 && verified === selected && selected <= expected, '匿名鉴权覆盖不完整');
  if (filtered === true) return 'partial';
  assert.equal(filtered, false, '缺少匿名鉴权筛选状态');
  assert.equal(verified, expected, '管理端匿名鉴权未全覆盖');
  return 'passed';
}

export async function readPhaseResult(output, root, attemptId) {
  const summary = JSON.parse(await readFile(join(output, 'phase-summary.json'), 'utf8'));
  const results = JSON.parse(await readFile(join(output, 'results.json'), 'utf8'));
  const index = await readFile(join(root, 'phases.ndjson'), 'utf8');
  const latest = index.trim().split('\n').map((line) => JSON.parse(line))
    .findLast((row) => row.evidencePhase === summary.evidencePhase);
  assert.ok(typeof attemptId === 'string' && attemptId.length > 0 &&
    summary.attemptId === attemptId && isDeepStrictEqual(summary, latest) &&
    results.every((entry) => entry.attemptId === attemptId) &&
    resultsDigest(results) === summary.resultsDigest, '本次阶段结果未完整提交');
  if (summary.status !== 'failed') {
    assert.equal(summary.status, completedStatus(summary), '阶段状态与覆盖范围不符');
    assert.ok(results.length > 0 && summary.passed === results.length &&
      summary.failed === 0 && summary.phaseFailures.length === 0 &&
      results.every((entry) => entry.status === 'passed'), '通过摘要与场景结果不符');
  }
  return summary;
}

export async function writePhaseResult(output, root, results, phaseFailures, meta) {
  const { attemptId } = meta;
  assert.ok(typeof attemptId === 'string' && attemptId.length > 0, '阶段缺少尝试编号');
  for (const entry of results) entry.attemptId = attemptId;
  if (phaseFailures.some((item) => item.kind === 'context-close')) {
    for (const entry of results) {
      if (entry.status === 'passed') {
        entry.status = 'failed';
        entry.error = 'context-close';
      }
    }
  }
  try {
    await atomicWriteJson(join(output, 'results.json'), results);
  } catch {
    phaseFailures.push({ kind: 'results-write' });
  }
  const failed = results.filter((entry) => entry.status === 'failed').length;
  const summary = {
    ...meta,
    resultsDigest: resultsDigest(results),
    at: new Date().toISOString(),
    status: results.length > 0 && failed === 0 && phaseFailures.length === 0
      ? completedStatus(meta) : 'failed',
    passed: results.length - failed,
    failed,
    phaseFailures,
  };
  const path = join(output, 'phase-summary.json');
  await atomicWriteJson(path, summary);
  try {
    await atomicWriteJson(join(root, 'phases.ndjson'), summary);
  } catch (error) {
    await atomicWriteJson(path, { attemptId, status: 'failed', error: 'index-write' });
    throw error;
  }
  if (summary.status === 'failed') return summary;
  return readPhaseResult(output, root, attemptId);
}

export function verifyQrBinding(expected, live, normalizeRoot) {
  assert.ok(expected && typeof expected === 'object', '缺少本轮扫码宿主绑定');
  assert.ok(live.lockHeld === true, '扫码宿主未持有独占锁');
  for (const field of ['instanceToken', 'resourceRunId', 'buildId', 'database', 'redisRunId']) {
    assert.ok(typeof expected[field] === 'string' && expected[field].trim() &&
      expected[field] === live[field], `扫码宿主 ${field} 不符`);
  }
  for (const field of ['mysqlPort', 'redisPort', 'redisDb']) {
    assert.ok(Number.isInteger(expected[field]) && expected[field] === live[field],
      `扫码宿主 ${field} 不符`);
  }
  assert.ok(normalizeRoot(expected.resourceRoot) === normalizeRoot(live.resourceRoot),
    '扫码宿主 resourceRoot 不符');
}

export async function fetchBindingJson(url, label) {
  let response;
  try {
    response = await fetch(url, {
      method: 'GET',
      redirect: 'error',
      signal: AbortSignal.timeout(5000),
    });
  } catch {
    throw new Error(`${label} 站点绑定探针请求失败`);
  }
  assert.equal(response.status, 200, `${label} 站点绑定校验失败`);
  const contentType = response.headers.get('content-type');
  assert.ok(
    typeof contentType === 'string' && contentType.includes('application/json'),
    `${label} 站点绑定探针未返回 JSON`,
  );
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error(`${label} 站点绑定探针返回无效 JSON`);
  }
  assert.ok(payload !== null && typeof payload === 'object', `${label} 站点绑定探针返回无效对象`);
  return payload;
}

export function normalizeLoopbackOrigin(rawOrigin) {
  assert.ok(URL.canParse(rawOrigin), '站点 origin 非法');
  const parsed = new URL(rawOrigin);
  assert.ok(parsed.protocol === 'http:', '站点协议必须为 http');
  assert.ok(
    ['127.0.0.1', 'localhost'].includes(parsed.hostname),
    '站点主机必须为本机回环地址',
  );
  assert.ok(parsed.pathname === '/', '站点 origin 不得包含路径');
  assert.ok(parsed.search === '', '站点 origin 不得包含查询串');
  assert.ok(parsed.hash === '', '站点 origin 不得包含片段');
  assert.ok(parsed.username === '' && parsed.password === '', '站点 origin 不得包含用户信息');
  return parsed.origin;
}

export async function readAuditJson(path) {
  const text = await readFile(path, 'utf8');
  try {
    return JSON.parse(text);
  } catch {
    throw new Error('走查文件 JSON 无效');
  }
}

export async function readOwnedJson(path, expected) {
  const data = await readAuditJson(path);
  assert.ok(
    data !== null && typeof data === 'object' &&
      Object.hasOwn(data, '_meta') && data._meta !== null &&
      typeof data._meta === 'object',
    '缺少本轮运行归属元数据 _meta，拒绝复用历史状态',
  );
  for (const [key, value] of Object.entries(expected)) {
    assert.ok(
      Object.hasOwn(data._meta, key) && data._meta[key] === value,
      new Error(`状态归属冲突（${key} 不匹配），拒绝复用历史状态`, {
        cause: 'state-conflict',
      }),
    );
  }
  return data;
}

export const reason = Object.freeze({
  ok: 'ok',
  binary: 'binary',
  http: 'http-error',
  business: 'business-error',
  network: 'request-failed',
  media: 'non-json',
  empty: 'empty-response',
  invalid: 'invalid-response',
  unreadable: 'response-read-error',
  auth: 'invalid-auth-response',
  principal: 'invalid-principal',
  recovered: 'recovered',
});

const controlledFailures = new Set([
  'state-conflict',
  'protected-data-source',
  'missing-prerequisites',
  'confirmation-missing',
]);

export function failureReason(error) {
  if (error instanceof Error && controlledFailures.has(error.cause)) return error.cause;
  if (error instanceof assert.AssertionError) return 'assertion';
  if (error instanceof Error && error.name === 'TimeoutError') return 'timeout';
  return 'operation';
}

const knownRoutes = new Set([
  '/admin-api/system/auth/login',
  '/admin-api/system/auth/refresh-token',
  '/admin-api/system/auth/get-permission-info',
  '/admin-api/system/notification/message/get-unread-count',
]);

// 只输出已声明的模板。未知路径可能包含票据、文件名或其他业务标识。
export function routeTemplate(pathname, paths) {
  if (knownRoutes.has(pathname) || Object.hasOwn(paths, pathname)) {
    return pathname;
  }
  if (/^\/admin-api\/infra\/file\/[^/]+\/get\//.test(pathname)) {
    return '/admin-api/infra/file/{config_id}/get/{path}';
  }
  const parts = pathname.split('/');
  for (const route of Object.keys(paths)) {
    if (!route.includes('{')) continue;
    const segments = route.split('/');
    if (
      parts.length === segments.length &&
      segments.every((part, i) => part === parts[i] || /^\{[^{}]+\}$/.test(part))
    ) return route;
  }
  return '/{unknown}';
}

export function requestRecord(method, route, http, code, traceId) {
  const record = { method, route, http, code, reason: reason.ok };
  if (http !== 200) record.reason = reason.http;
  else if (code !== 0) record.reason = reason.business;
  if (
    typeof traceId === 'string' &&
    /^(?!0{32}$)[a-f0-9]{32}$/.test(traceId)
  ) record.traceId = traceId;
  return record;
}

export function apiRecord(method, route, { http, body }) {
  return requestRecord(method, route, http, body.code, body.traceId);
}

export async function readResponse(record, response) {
  const contentType = response.headers()['content-type'];
  if (
    typeof contentType !== 'string' ||
    !contentType.toLowerCase().includes('application/json')
  ) {
    record.reason = reason.media;
    return null;
  }
  let body;
  try {
    const raw = await response.text();
    if (raw.trim().length === 0) {
      record.reason = reason.empty;
      return null;
    }
    body = JSON.parse(raw);
  } catch {
    record.reason = reason.unreadable;
    return null;
  }
  if (body === null || typeof body !== 'object' || !Number.isInteger(body.code)) {
    record.reason = reason.invalid;
    return null;
  }
  Object.assign(record, requestRecord(
    record.method, record.route, record.http, body.code, body.traceId,
  ));
  return body;
}

export function observePageErrors(page, report) {
  page.on('pageerror', () => report('page-error'));
  page.on('console', (message) => {
    if (
      message.type() === 'error' &&
      /^(ZodError|TypeError|ReferenceError|SyntaxError):/.test(message.text())
    ) report('console-error');
  });
}

const layoutPages = new Set(['/home', '/infra/build', '/infra/docs']);

export async function capturePageEvidence(page, target) {
  const route = new URL(page.url()).hash.slice(1).split('?')[0];
  if (!layoutPages.has(route)) {
    await writeFile(`${target}.txt`, '敏感页不采集');
    return;
  }
  // 只记录布局数量，不采集页面内容或图像。
  const count = await page.locator('button:visible').count();
  await writeFile(`${target}.txt`, `可见按钮数 ${count}`);
}

export async function waitWithTimeout(promise, timeoutMs, errorMessage) {
  let timer;
  try {
    return await Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error(errorMessage)), timeoutMs);
      }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}

export async function closeContextWithTimeout(context, failures) {
  try {
    await waitWithTimeout(context.close(), 15_000, '关闭超时');
  } catch {
    failures.push({ kind: 'context-close' });
  }
}
