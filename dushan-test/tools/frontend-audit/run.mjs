import assert from 'node:assert/strict';
import { Buffer } from 'node:buffer';
import {
  existsSync,
  lstatSync,
  readdirSync,
  realpathSync,
  statSync,
} from 'node:fs';
import { mkdir, readFile } from 'node:fs/promises';
import {
  basename,
  dirname,
  isAbsolute,
  join,
  relative,
  resolve,
  sep,
} from 'node:path';
import process from 'node:process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { isDeepStrictEqual } from 'node:util';

import { downloadKind, validatePayload } from './downloads.mjs';
import {
  atomicWriteJson,
  beginPhase,
  capturePageEvidence,
  closeContextWithTimeout,
  failureReason,
  fetchBindingJson,
  normalizeLoopbackOrigin,
  observePageErrors,
  readAuditJson,
  readOwnedJson,
  readResponse,
  reason,
  routeTemplate,
  waitWithTimeout,
  writePhaseResult,
} from './evidence.mjs';
import {
  assertProbeResponse,
  beginProbe,
  endProbe,
  evaluateRecoveryAndFailures,
  observeReplay,
  requestContext,
  trackRequest,
  trackResponse,
} from './recovery.mjs';

const TEST_BINDING_PATH = '/admin-api/__test_binding';
const PHASE_NAME_PATTERN = /^[a-z0-9-]+$/;
const NON_PHASE_MODULES = new Set([
  'downloads',
  'evidence',
  'page-inventory',
  'recovery',
  'run',
  'ui',
  'user-import-fixtures',
]);
const AUDIT_DIR = dirname(fileURLToPath(import.meta.url));

function ensureWithinDirectory(targetPath, rootPath, allowEqual, label) {
  assert.ok(
    typeof targetPath === 'string' && targetPath.trim().length > 0,
    `${label} 不能为空`,
  );
  const realRoot = realpathSync(rootPath);
  assert.ok(
    !lstatSync(realRoot).isSymbolicLink(),
    `${label} 受控根目录不得为符号链接：${realRoot}`,
  );
  const candidate = resolve(targetPath);
  const rel = relative(realRoot, candidate);
  assert.ok(
    !isAbsolute(rel) && rel !== '..' && !rel.startsWith(`..${sep}`),
    `${label} 越出允许目录 ${realRoot}：${candidate}`,
  );
  if (!allowEqual) {
    assert.ok(rel.length > 0, `${label} 不能等于受控根目录本身：${candidate}`);
  }
  let current = realRoot;
  for (const part of rel.split(/[\\/]/)) {
    if (part.length === 0) continue;
    current = join(current, part);
    if (existsSync(current)) {
      assert.ok(
        !lstatSync(current).isSymbolicLink(),
        `${label} 包含符号链接，拒绝访问：${current}`,
      );
    }
  }
  const finalPath = existsSync(candidate) ? realpathSync(candidate) : candidate;
  const finalRel = relative(realRoot, finalPath);
  assert.ok(
    !isAbsolute(finalRel) &&
      finalRel !== '..' &&
      !finalRel.startsWith(`..${sep}`),
    `${label} 解析路径越出允许目录 ${realRoot}：${finalPath}`,
  );
  if (!allowEqual) {
    assert.ok(
      finalRel.length > 0,
      `${label} 解析路径不能等于受控根目录本身：${finalPath}`,
    );
  }
  return finalPath;
}

function requireNonEmptyString(obj, key, source) {
  assert.ok(
    Object.hasOwn(obj, key) &&
      typeof obj[key] === 'string' &&
      obj[key].trim().length > 0,
    `${source} 缺少非空字符串字段：${key}`,
  );
  return obj[key].trim();
}

function requireIntegerInRange(obj, key, min, max, source) {
  assert.ok(
    Object.hasOwn(obj, key) &&
      Number.isInteger(obj[key]) &&
      obj[key] >= min &&
      obj[key] <= max,
    `${source} 字段 ${key} 必须为 ${min}..${max} 之间的整数`,
  );
  return obj[key];
}

function normalizeBasePath(rawBasePath, label) {
  assert.ok(
    typeof rawBasePath === 'string' && rawBasePath.trim().length > 0,
    `${label} 不能为空`,
  );
  const value = rawBasePath.trim();
  assert.ok(
    value.startsWith('/') &&
      !value.includes('?') &&
      !value.includes('#') &&
      !value.includes('\\') &&
      !value.split('/').includes('..'),
    `${label} 必须是合法站内子路径（如 / 或 /console/）`,
  );
  return value.endsWith('/') ? value : `${value}/`;
}

function resolvePhaseModule(rawPhase) {
  assert.ok(
    typeof rawPhase === 'string' && PHASE_NAME_PATTERN.test(rawPhase),
    `阶段名称非法：${rawPhase}`,
  );
  assert.ok(!NON_PHASE_MODULES.has(rawPhase), `不允许作为走查阶段执行：${rawPhase}`);
  const modulePath = ensureWithinDirectory(
    join(AUDIT_DIR, `${rawPhase}.mjs`),
    AUDIT_DIR,
    false,
    'phase',
  );
  assert.equal(
    dirname(modulePath),
    realpathSync(AUDIT_DIR),
    `阶段脚本必须位于 frontend-audit 根目录：${rawPhase}`,
  );
  assert.ok(existsSync(modulePath), `未知走查阶段：${rawPhase}`);
  return modulePath;
}

function resolveEvidencePhase(rawPhase, argv) {
  if (argv.length < 4) return rawPhase;
  const candidate = argv[3];
  assert.ok(
    typeof candidate === 'string' && PHASE_NAME_PATTERN.test(candidate),
    `证据目录名非法（仅允许小写字母、数字和连字符）：${JSON.stringify(candidate)}`,
  );
  return candidate;
}

function resolveBrowserChannel(env) {
  if (!Object.hasOwn(env, 'DUSHAN_AUDIT_BROWSER')) return 'chrome';
  const candidate = env.DUSHAN_AUDIT_BROWSER;
  assert.ok(
    typeof candidate === 'string' && PHASE_NAME_PATTERN.test(candidate),
    `DUSHAN_AUDIT_BROWSER 显式设置时必须为有效浏览器通道名：${JSON.stringify(candidate)}`,
  );
  return candidate;
}

function resolveCaseFilter(env) {
  if (!Object.hasOwn(env, 'DUSHAN_AUDIT_CASE_FILTER')) return null;
  const raw = env.DUSHAN_AUDIT_CASE_FILTER;
  assert.ok(
    typeof raw === 'string' && raw.trim().length > 0,
    'DUSHAN_AUDIT_CASE_FILTER 显式设置时不能为空字符串',
  );
  try {
    return new RegExp(raw);
  } catch {
    throw new Error('DUSHAN_AUDIT_CASE_FILTER 不是有效正则表达式');
  }
}

function resolveExpectedPrincipal(env) {
  if (!Object.hasOwn(env, 'DUSHAN_AUDIT_PRINCIPAL')) return 'admin';
  const raw = env.DUSHAN_AUDIT_PRINCIPAL;
  assert.ok(
    typeof raw === 'string' && raw.trim().length > 0,
    'DUSHAN_AUDIT_PRINCIPAL 显式设置时不能为空',
  );
  return raw.trim();
}

// 启动前先严格校验命令行参数、过滤器、浏览器配置与站点描述，所有参数错误在触达浏览器前暴露。
const phase = process.argv[2];
const phaseModulePath = resolvePhaseModule(phase);
const evidencePhase = resolveEvidencePhase(phase, process.argv);
const channel = resolveBrowserChannel(process.env);
const caseFilter = resolveCaseFilter(process.env);
const expectedPrincipal = resolveExpectedPrincipal(process.env);

const tempRoot = resolve('Temp');
assert.ok(existsSync(tempRoot), `受控临时根目录不存在：${tempRoot}`);
const work = ensureWithinDirectory(
  process.env.DUSHAN_AUDIT_WORKDIR,
  tempRoot,
  false,
  'DUSHAN_AUDIT_WORKDIR',
);
const browserRoot = join(work, 'browser');
await mkdir(browserRoot, { recursive: true });
const output = ensureWithinDirectory(
  join(browserRoot, evidencePhase),
  browserRoot,
  false,
  'evidencePhase',
);
await mkdir(output, { recursive: true });

const attemptId = await beginPhase(output);
const serverDescriptorPath =
  process.env.DUSHAN_AUDIT_SERVER === undefined
    ? join(work, 'server.json')
    : ensureWithinDirectory(
        process.env.DUSHAN_AUDIT_SERVER,
        work,
        false,
        'DUSHAN_AUDIT_SERVER',
      );
assert.ok(
  existsSync(serverDescriptorPath),
  `站点绑定描述文件不存在：${serverDescriptorPath}`,
);
const server = await readAuditJson(serverDescriptorPath);
assert.ok(
  server !== null && typeof server === 'object',
  `站点绑定描述文件不是有效对象：${serverDescriptorPath}`,
);
const expectedOrigin = normalizeLoopbackOrigin(
  requireNonEmptyString(server, 'origin', 'server.json'),
);
const expectedAuditRunId = requireNonEmptyString(
  server,
  'auditRunId',
  'server.json',
);
const expectedInstanceToken = requireNonEmptyString(
  server,
  'instanceToken',
  'server.json',
);
const expectedResourceRunId = requireNonEmptyString(
  server,
  'resourceRunId',
  'server.json',
);
const expectedDatabase = requireNonEmptyString(
  server,
  'database',
  'server.json',
);
const expectedRedisRunId = requireNonEmptyString(
  server,
  'redisRunId',
  'server.json',
);
const expectedBuildId = requireNonEmptyString(server, 'buildId', 'server.json');
const serverBasePath = normalizeBasePath(
  requireNonEmptyString(server, 'basePath', 'server.json'),
  'server.basePath',
);
const envBasePath = Object.hasOwn(process.env, 'DUSHAN_AUDIT_BASE_PATH')
  ? normalizeBasePath(
      process.env.DUSHAN_AUDIT_BASE_PATH,
      'DUSHAN_AUDIT_BASE_PATH',
    )
  : null;
if (envBasePath !== null) {
  assert.ok(
    envBasePath === serverBasePath,
    'DUSHAN_AUDIT_BASE_PATH 与 server.basePath 不一致',
  );
}
const expectedBasePath = serverBasePath;
const expectedApiPort = requireIntegerInRange(
  server,
  'apiPort',
  1,
  65535,
  'server.json',
);
requireIntegerInRange(server, 'webPort', 1, 65535, 'server.json');
const expectedMysqlPort = requireIntegerInRange(
  server,
  'mysqlPort',
  1,
  65535,
  'server.json',
);
const expectedRedisPort = requireIntegerInRange(
  server,
  'redisPort',
  1,
  65535,
  'server.json',
);
const expectedRedisDb = requireIntegerInRange(
  server,
  'redisDb',
  0,
  15,
  'server.json',
);
const expectedWorkDir = ensureWithinDirectory(
  requireNonEmptyString(server, 'workDir', 'server.json'),
  tempRoot,
  false,
  'server.workDir',
);
assert.equal(
  expectedWorkDir.toLowerCase(),
  work.toLowerCase(),
  `server.json 绑定的工作目录与当前任务不符：${expectedWorkDir} != ${work}`,
);
const expectedResourceRoot = ensureWithinDirectory(
  requireNonEmptyString(server, 'resourceRoot', 'server.json'),
  tempRoot,
  false,
  'server.resourceRoot',
);
const expectedManifestPath = ensureWithinDirectory(
  requireNonEmptyString(server, 'resourceManifest', 'server.json'),
  expectedResourceRoot,
  false,
  'server.resourceManifest',
);
const adminPassword = requireNonEmptyString(
  server,
  'adminPassword',
  'server.json',
);
if (Object.hasOwn(server, 'pythonExecutable')) {
  const pyExe = requireNonEmptyString(server, 'pythonExecutable', 'server.json');
  assert.ok(
    existsSync(pyExe) && statSync(pyExe).isFile(),
    `server.json 中的 pythonExecutable 不存在或不是文件：${pyExe}`,
  );
}

async function readAndVerifyResourceManifest() {
  assert.ok(
    existsSync(expectedManifestPath),
    `资源清单不存在，拒绝操作：${expectedManifestPath}`,
  );
  const manifest = await readAuditJson(expectedManifestPath);
  assert.ok(
    manifest !== null && typeof manifest === 'object',
    `资源清单格式无效：${expectedManifestPath}`,
  );
  assert.equal(manifest.schema_version, 2, '资源清单 schema_version 不匹配');
  assert.equal(
    manifest.run_id,
    expectedResourceRunId,
    '资源清单 run_id 与站点描述不符',
  );
  const manifestRoot = ensureWithinDirectory(
    requireNonEmptyString(manifest, 'resource_root', 'resources.json'),
    tempRoot,
    false,
    'resources.resource_root',
  );
  assert.equal(
    manifestRoot.toLowerCase(),
    expectedResourceRoot.toLowerCase(),
    '资源清单任务根与站点描述不符',
  );
  assert.equal(
    manifest.mysql_port,
    expectedMysqlPort,
    '资源清单 MySQL 端口与站点描述不符',
  );
  assert.equal(
    manifest.redis_port,
    expectedRedisPort,
    '资源清单 Redis 端口与站点描述不符',
  );
  assert.equal(
    manifest.redis_run_id,
    expectedRedisRunId,
    '资源清单 Redis run_id 与站点描述不符',
  );
  assert.ok(
    Array.isArray(manifest.allowed_redis_dbs) &&
      manifest.allowed_redis_dbs.includes(expectedRedisDb),
    `目标 Redis 库号 ${expectedRedisDb} 不在资源清单许可列表中`,
  );
  return manifest;
}

function assertBindingMatches(live, label) {
  assert.ok(live.lockHeld === true, `${label} 宿主独占锁已失效`);
  assert.ok(live.auditRunId === expectedAuditRunId, `${label} auditRunId 不符`);
  assert.ok(live.instanceToken === expectedInstanceToken, `${label} instanceToken 不符`);
  assert.ok(live.resourceRunId === expectedResourceRunId, `${label} resourceRunId 不符`);
  assert.ok(
    requireNonEmptyString(live, 'buildId', label) === expectedBuildId,
    `${label} buildId 不符`,
  );
  assert.ok(
    normalizeBasePath(
      requireNonEmptyString(live, 'basePath', label),
      `${label}.basePath`,
    ) === expectedBasePath,
    `${label} basePath 不符`,
  );
  const liveRoot = ensureWithinDirectory(
    requireNonEmptyString(live, 'resourceRoot', label),
    tempRoot,
    false,
    `${label}.resourceRoot`,
  );
  assert.ok(
    liveRoot.toLowerCase() === expectedResourceRoot.toLowerCase(),
    `${label} resourceRoot 不符`,
  );
  assert.ok(
    normalizeLoopbackOrigin(requireNonEmptyString(live, 'origin', label)) === expectedOrigin,
    `${label} origin 不符`,
  );
  assert.ok(live.apiPort === expectedApiPort, `${label} apiPort 不符`);
  assert.ok(live.database === expectedDatabase, `${label} database 不符`);
  assert.ok(live.mysqlPort === expectedMysqlPort, `${label} mysqlPort 不符`);
  assert.ok(live.redisPort === expectedRedisPort, `${label} redisPort 不符`);
  assert.ok(live.redisRunId === expectedRedisRunId, `${label} redisRunId 不符`);
  assert.ok(live.redisDb === expectedRedisDb, `${label} redisDb 不符`);
}

async function verifySiteBinding() {
  const manifest = await readAndVerifyResourceManifest();
  const [siteBinding, directBinding] = await Promise.all([
    fetchBindingJson(`${expectedOrigin}${TEST_BINDING_PATH}`, '前端站点代理'),
    fetchBindingJson(
      `http://127.0.0.1:${expectedApiPort}${TEST_BINDING_PATH}`,
      '隔离后端实例',
    ),
  ]);
  assertBindingMatches(directBinding, '隔离后端实例');
  assertBindingMatches(siteBinding, '前端站点代理');
  return { manifest, siteBinding, directBinding };
}

// 启动浏览器前先核实站点与隔离后端绑定，错站点在任何导航和点击之前即中止。
await verifySiteBinding();

assert.ok(
  typeof process.env.PLAYWRIGHT_ENTRY === 'string' &&
    process.env.PLAYWRIGHT_ENTRY.trim().length > 0 &&
    existsSync(process.env.PLAYWRIGHT_ENTRY),
  `PLAYWRIGHT_ENTRY 缺失或指向不存在文件：${process.env.PLAYWRIGHT_ENTRY}`,
);
const { chromium } = await import(
  pathToFileURL(process.env.PLAYWRIGHT_ENTRY).href
);

let profileName;
if (Object.hasOwn(process.env, 'DUSHAN_AUDIT_PROFILE')) {
  assert.ok(
    typeof process.env.DUSHAN_AUDIT_PROFILE === 'string' &&
      PHASE_NAME_PATTERN.test(process.env.DUSHAN_AUDIT_PROFILE),
    `DUSHAN_AUDIT_PROFILE 显式设置时必须为合法目录名：${JSON.stringify(process.env.DUSHAN_AUDIT_PROFILE)}`,
  );
  profileName = process.env.DUSHAN_AUDIT_PROFILE;
} else {
  const mode =
    process.env.DUSHAN_AUDIT_SERVER === undefined
      ? channel === 'chrome'
        ? 'production'
        : channel
      : 'development';
  const runSlug = expectedAuditRunId
    .replaceAll(/[^a-zA-Z0-9]/g, '')
    .toLowerCase()
    .slice(0, 12);
  const principalSlug = expectedPrincipal
    .replaceAll(/[^a-zA-Z0-9]/g, '')
    .toLowerCase()
    .slice(0, 12);
  profileName = `${mode}-${principalSlug}-${runSlug}`;
}
assert.ok(PHASE_NAME_PATTERN.test(profileName));
const profileDir = ensureWithinDirectory(
  join(browserRoot, `${profileName}-profile`),
  browserRoot,
  false,
  'profileDir',
);
const profileBindingFile = join(profileDir, 'profile-binding.json');
const expectedProfileBinding = {
  auditRunId: expectedAuditRunId,
  instanceToken: expectedInstanceToken,
  buildId: expectedBuildId,
  origin: expectedOrigin,
  basePath: expectedBasePath,
  database: expectedDatabase,
  principal: expectedPrincipal,
};
if (existsSync(profileDir)) {
  if (existsSync(profileBindingFile)) {
    const existingBinding = await readAuditJson(profileBindingFile);
    assert.ok(
      isDeepStrictEqual(existingBinding, expectedProfileBinding),
      '持久浏览器配置目录属于其他运行或主体，拒绝复用',
    );
  } else if (readdirSync(profileDir).length > 0) {
    throw new Error(
      `持久浏览器配置目录缺少本轮绑定文件，拒绝复用历史会话：${profileDir}`,
    );
  }
}
await mkdir(profileDir, { recursive: true });
await atomicWriteJson(profileBindingFile, expectedProfileBinding);

function routeUrl(path) {
  assert.ok(
    typeof path === 'string' && path.startsWith('/'),
    '页面路由必须以 / 开头',
  );
  const basePrefix =
    expectedBasePath === '/' ? '' : expectedBasePath.slice(0, -1);
  return `${expectedOrigin}${basePrefix}/#${path}`;
}

function stateMeta() {
  return {
    auditRunId: expectedAuditRunId,
    instanceToken: expectedInstanceToken,
    buildId: expectedBuildId,
    origin: expectedOrigin,
    basePath: expectedBasePath,
    database: expectedDatabase,
  };
}

const specPath = ensureWithinDirectory(
  join(work, 'openapi.json'), work, false, 'openapi.json',
);
const specMeta = { ...stateMeta(), apiPort: expectedApiPort };
let spec;

async function readOpenApiSpec() {
  if (spec) return spec;
  if (existsSync(specPath)) await readOwnedJson(specPath, specMeta);
  const response = await fetch(`http://127.0.0.1:${expectedApiPort}/openapi.json`, {
    method: 'GET',
    redirect: 'error',
    signal: AbortSignal.timeout(10_000),
  });
  assert.equal(response.status, 200, '拉取 openapi.json 失败');
  const contentType = response.headers.get('content-type');
  assert.ok(
    typeof contentType === 'string' && contentType.toLowerCase().includes('application/json'),
    'openapi.json 响应非 JSON',
  );
  const parsed = await response.json();
  assert.ok(
    parsed !== null && typeof parsed === 'object' &&
      parsed.paths !== null && typeof parsed.paths === 'object' &&
      !Array.isArray(parsed.paths),
    'openapi.json 缺少有效 paths 对象',
  );
  await atomicWriteJson(specPath, { _meta: specMeta, routeCount: Object.keys(parsed.paths).length });
  spec = parsed;
  return spec;
}

const routeFor = (path) => routeTemplate(path, spec === undefined ? {} : spec.paths);

const context = await chromium.launchPersistentContext(profileDir, {
  channel,
  chromiumSandbox: true,
  headless: true,
  acceptDownloads: true,
  downloadsPath: join(work, 'runtime', 'downloads', attemptId),
  viewport: { width: 1600, height: 1000 },
});
const page = context.pages()[0];
context.on('close', () =>
  process.stdout.write('AUDIT_BROWSER_CONTEXT_CLOSED\n'),
);
page.on('close', () => process.stdout.write('AUDIT_PAGE_CLOSED\n'));
page.on('crash', () => process.stdout.write('AUDIT_PAGE_CRASHED\n'));
page.setDefaultTimeout(8000);
page.setDefaultNavigationTimeout(25_000);

const calls = [];
const errors = [];
const failedRequests = [];
const identityErrors = [];
const tokenRotations = [];
const phaseFailures = [];
const results = [];
let filteredOutCount = 0;
let currentCase = 'startup';
let inTestCase = false;
let authorization;
let verifiedPrincipal = null;
const pending = new Set();
const activeRequests = new Set();
let lastNetworkActivity = Date.now();
const productRequest = (request) => {
  if (request.resourceType() === 'websocket') return false;
  return /^\/(admin-api|app-api|api|weapp-api)\//.test(
    new URL(request.url()).pathname,
  );
};

page.on('request', (request) => {
  if (productRequest(request)) {
    const source = trackRequest(
      request, 'ui', currentCase, inTestCase, routeFor(new URL(request.url()).pathname),
    );
    const token = request.headers().authorization;
    if (token && source === 'ui') authorization = token;
    activeRequests.add(request);
    lastNetworkActivity = Date.now();
  }
});

page.on('requestfinished', (request) => {
  if (activeRequests.delete(request)) lastNetworkActivity = Date.now();
});

page.on('requestfailed', (request) => {
  if (activeRequests.delete(request)) lastNetworkActivity = Date.now();
  if (!productRequest(request)) return;
  const record = {
    method: request.method(),
    route: routeFor(new URL(request.url()).pathname),
    reason: reason.network,
  };
  trackResponse(request, record);
  failedRequests.push(record);
});

async function drainInFlightRequests({
  timeoutMs = 15_000,
  quietMs = 150,
  initialDelayMs = 0,
  label = '业务接口',
} = {}) {
  const deadline = Date.now() + timeoutMs;
  if (page.isClosed()) {
    if (pending.size > 0) {
      await waitWithTimeout(
        Promise.allSettled([...pending]),
        timeoutMs,
        `${label}等待超时，页面已关闭且仍有 ${pending.size} 个响应体未读取完成`,
      );
    }
    return;
  }
  if (initialDelayMs > 0) {
    await page.waitForTimeout(initialDelayMs);
  }
  while (
    activeRequests.size > 0 ||
    pending.size > 0 ||
    Date.now() - lastNetworkActivity < quietMs
  ) {
    const remaining = deadline - Date.now();
    assert.ok(
      remaining > 0,
      `${label}等待超时，仍有 ${activeRequests.size} 个未结请求、${pending.size} 个待读响应体`,
    );
    if (pending.size > 0) {
      await waitWithTimeout(
        Promise.allSettled([...pending]),
        remaining,
        `${label}等待超时，仍有 ${activeRequests.size} 个未结请求、${pending.size} 个待读响应体`,
      );
    } else {
      await page.waitForTimeout(Math.min(50, remaining));
    }
  }
}

async function drainBeforeNavigation(label) {
  if (page.isClosed()) return;
  if (
    page.url() === 'about:blank' &&
    activeRequests.size === 0 &&
    pending.size === 0
  ) {
    return;
  }
  await drainInFlightRequests({
    timeoutMs: 10_000,
    quietMs: 150,
    label,
  });
}

async function settle() {
  await drainInFlightRequests({
    timeoutMs: 20_000,
    quietMs: 150,
    initialDelayMs: 150,
    label: '业务接口',
  });
}

observePageErrors(page, (reason) => errors.push({ inTest: inTestCase, reason }));
page.on('response', (response) => {
  const pathname = new URL(response.url()).pathname;
  if (
    !pathname.startsWith('/admin-api/') &&
    !pathname.startsWith('/app-api/') &&
    !pathname.startsWith('/api/ws')
  ) {
    return;
  }
  if (pathname === TEST_BINDING_PATH) return;
  const record = {
    method: response.request().method(),
    route: routeFor(pathname),
    http: response.status(),
  };
  const info = trackResponse(response.request(), record);
  calls.push(record);
  const kind = downloadKind(pathname);
  const promise = Promise.resolve().then(async () => {
    try {
      const headers = response.headers();
      const contentType = headers['content-type'];
      const disposition = headers['content-disposition'];
      if (!kind && typeof disposition === 'string' && /^attachment/i.test(disposition)) {
        record.reason = reason.invalid;
        return;
      }
      if (kind && typeof contentType === 'string' &&
          !contentType.toLowerCase().includes('application/json')) {
        assert.equal(record.method, 'GET', '下载方法不符');
        validatePayload(server, kind, record.http, contentType, await response.body());
        record.reason = reason.binary;
        return;
      }
      const body = await readResponse(record, response);
      if (kind && body !== null && body.code === 0) record.reason = reason.invalid;
      if (body === null || record.reason !== reason.ok) return;
      if (
        (pathname.endsWith('/auth/login') ||
          pathname.endsWith('/auth/refresh-token')) &&
        body.code === 0 &&
        info.source === 'ui'
      ) {
        if (
          body.data === null ||
          typeof body.data !== 'object' ||
          typeof body.data.accessToken !== 'string' ||
          body.data.accessToken.length === 0
        ) {
          record.reason = reason.auth;
          return;
        }
        authorization = `Bearer ${body.data.accessToken}`;
        info.issued = authorization;
        tokenRotations.push({ at: new Date().toISOString() });
      }
      if (
        pathname.endsWith('/auth/get-permission-info') &&
        body.code === 0 &&
        info.source !== 'browser-api-anonymous'
      ) {
        const observed =
          body.data !== null &&
          typeof body.data === 'object' &&
          body.data.user !== null &&
          typeof body.data.user === 'object'
            ? body.data.user.username
            : undefined;
        if (typeof observed !== 'string' || observed.trim().length === 0) {
          record.reason = reason.principal;
          return;
        }
        if (observed !== expectedPrincipal) {
          identityErrors.push({ inTest: info.inTest, reason: 'principal-mismatch' });
        } else {
          verifiedPrincipal = observed;
        }
      }
    } catch {
      record.reason = reason.unreadable;
    } finally {
      lastNetworkActivity = Date.now();
      pending.delete(promise);
    }
  });
  pending.add(promise);
});

function matchesFilter(name) {
  return caseFilter === null || caseFilter.test(name);
}

async function test(name, operation) {
  if (!matchesFilter(name)) {
    filteredOutCount += 1;
    return { status: 'not-run' };
  }
  currentCase = name;
  inTestCase = true;
  const started = Date.now();
  const firstCall = calls.length;
  const firstError = errors.length;
  const firstFailedRequest = failedRequests.length;
  const firstIdentityError = identityErrors.length;
  const entry = {
    name,
    status: 'passed',
    started: new Date(started).toISOString(),
  };
  try {
    await operation();
    await settle();
    const caseCalls = calls.slice(firstCall);
    const failures = evaluateRecoveryAndFailures(caseCalls);
    assert.equal(failures.length, 0, '业务请求失败');
    assert.equal(failedRequests.length, firstFailedRequest, '网络请求失败');
    assert.equal(errors.length, firstError, '页面执行失败');
    assert.equal(identityErrors.length, firstIdentityError, '主体身份变化');
  } catch (error) {
    entry.status = 'failed';
    entry.error = failureReason(error);
    const file = `${String(results.length + 1).padStart(3, '0')}-failure`;
    if (page.isClosed()) {
      entry.browserClosed = true;
    } else {
      try {
        await capturePageEvidence(page, join(output, file));
        entry.evidence = `${evidencePhase}/${file}`;
      } catch {
        phaseFailures.push({ kind: 'evidence', case: name });
      }
    }
  } finally {
    inTestCase = false;
  }
  if (pending.size > 0) {
    try {
      await waitWithTimeout(
        Promise.allSettled([...pending]),
        10_000,
        `场景收尾等待超时，仍有 ${pending.size} 个响应体未读取完成`,
      );
    } catch {
      phaseFailures.push({ kind: 'response-body-timeout', case: name });
    }
  }
  entry.elapsedMs = Date.now() - started;
  entry.requests = calls.slice(firstCall);
  entry.failedRequests = failedRequests.slice(firstFailedRequest);
  entry.pageErrors = errors.slice(firstError);
  entry.identityErrors = identityErrors.slice(firstIdentityError);
  results.push(entry);
  assert.ok(!page.isClosed(), '浏览器已关闭，本阶段停止，保留失败证据');
  if (entry.status === 'failed') {
    currentCase = `${name}:cleanup`;
    try {
      await drainBeforeNavigation('清理导航前业务接口');
      await page.goto('about:blank', { waitUntil: 'domcontentloaded' });
      await page.goto(routeUrl('/home'), {
        waitUntil: 'domcontentloaded',
      });
      await page.locator('#__vben_main_content').waitFor({ timeout: 20_000 });
      await settle();
    } catch {
      entry.cleanupError = 'cleanup';
      phaseFailures.push({ kind: 'cleanup', case: name });
    }
  }
  return entry;
}

const api = {
  page,
  context,
  server,
  work,
  output,
  test,
  assert,
  settle,
  verifySiteBinding,
  matchesFilter,
  routeUrl,
  stateMeta,
  routeFor,
  basePath: expectedBasePath,
  expectedPrincipal,
  actorFailure(error) {
    phaseFailures.push({ kind: 'actor', case: currentCase, reason: error });
  },
  getAuthorization() {
    return authorization;
  },
  getTokenRotations() {
    return [...tokenRotations];
  },
  readOpenApiSpec,
  async readRunState(filename, { required = true } = {}) {
    const filePath = ensureWithinDirectory(
      join(work, filename),
      work,
      false,
      filename,
    );
    if (!existsSync(filePath)) {
      if (required) {
        throw new Error(`前置状态文件不存在：${filename}`);
      }
      return null;
    }
    return readOwnedJson(filePath, stateMeta());
  },
  async writeRunState(filename, data) {
    assert.ok(
      data !== null && typeof data === 'object' && !Array.isArray(data),
      `状态文件 ${filename} 写入内容必须为对象`,
    );
    const filePath = ensureWithinDirectory(
      join(work, filename),
      work,
      false,
      filename,
    );
    const payload = { ...data, _meta: stateMeta() };
    await atomicWriteJson(filePath, payload);
    return payload;
  },
  async verifyPrincipal(expectedUsername = expectedPrincipal) {
    const { body } = await api.request(
      '/admin-api/system/auth/get-permission-info',
    );
    assert.equal(body.code, 0, '获取当前主体权限信息失败');
    assert.ok(
      body.data !== null &&
        typeof body.data === 'object' &&
        body.data.user !== null &&
        typeof body.data.user === 'object',
      'get-permission-info 缺少 user 字段',
    );
    assert.ok(body.data.user.username === expectedUsername, '当前会话主体身份不符');
    verifiedPrincipal = body.data.user.username;
    return body.data;
  },
  async binary(path) {
    assert.ok(
      typeof authorization === 'string' && authorization.length > 0,
      '缺少已捕获的本轮会话身份（Authorization），拒绝发起鉴权下载',
    );
    const marker = beginProbe('browser-api', 'GET', new URL(path, expectedOrigin).href);
    try {
      const result = await page.evaluate(
        async ({ path, authorization, marker }) => {
          const response = await fetch(path, {
            redirect: 'error',
            signal: AbortSignal.timeout(20_000),
            headers: { Authorization: authorization, 'X-Audit-Probe': marker },
          });
          return {
            http: response.status,
            contentType: response.headers.get('content-type'),
            bytes: [...new Uint8Array(await response.arrayBuffer())],
          };
        },
        { path, authorization, marker },
      );
      const bytes = Buffer.from(result.bytes);
      const kind = downloadKind(new URL(path, expectedOrigin).pathname);
      validatePayload(server, kind, result.http, result.contentType, bytes);
      return bytes;
    } finally {
      endProbe(marker);
    }
  },
  async upload(path, file, fields = {}) {
    assert.ok(
      typeof authorization === 'string' && authorization.length > 0,
      '缺少已捕获的本轮会话身份（Authorization），拒绝发起鉴权上传',
    );
    const content = (await readFile(file)).toString('base64');
    const marker = beginProbe('browser-api', 'POST', new URL(path, expectedOrigin).href);
    try {
      const reply = await page.evaluate(
        async ({ path, content, name, fields, authorization, marker }) => {
          const form = new FormData();
          form.append(
            'file',
            new File(
              [Uint8Array.from(atob(content), (value) => value.codePointAt(0))],
              name,
            ),
          );
          for (const [key, value] of Object.entries(fields))
            form.append(key, String(value));
          const response = await fetch(path, {
            method: 'POST',
            redirect: 'error',
            signal: AbortSignal.timeout(20_000),
            headers: { Authorization: authorization, 'X-Audit-Probe': marker },
            body: form,
          });
          return {
            http: response.status,
            contentType: response.headers.get('content-type'),
            text: await response.text(),
          };
        },
        { path, content, name: basename(file), fields, authorization, marker },
      );
      assert.ok(
        typeof reply.contentType === 'string' &&
          reply.contentType.toLowerCase().includes('application/json'),
        '上传接口未返回 JSON',
      );
      assert.ok(reply.text.trim().length > 0, '上传接口返回空响应体');
      const body = JSON.parse(reply.text);
      assert.ok(
        body !== null &&
          typeof body === 'object' &&
          Number.isInteger(body.code),
        '上传接口缺少整数业务码 code',
      );
      assertProbeResponse(reply.http, body, 0);
      return { http: reply.http, body };
    } finally {
      endProbe(marker);
    }
  },
  async request(
    path,
    {
      method = 'GET',
      expectedCode = 0,
      data,
      auth = true,
      credentials = 'same-origin',
      headers = {},
      form,
    } = {},
  ) {
    if (auth) {
      assert.ok(
        typeof authorization === 'string' && authorization.length > 0,
        '缺少已捕获的本轮会话身份，拒绝发起鉴权请求',
      );
    }
    const marker = beginProbe(
      auth ? 'browser-api' : 'browser-api-anonymous', method,
      new URL(path, expectedOrigin).href, expectedCode,
    );
    try {
      const reply = await page.evaluate(
        async ({
          path,
          method,
          data,
          authorization,
          credentials,
          headers,
          form,
        }) => {
          const requestHeaders = { ...headers };
          if (authorization !== undefined) {
            requestHeaders.Authorization = authorization;
          }
          if (data !== undefined) {
            requestHeaders['Content-Type'] = 'application/json';
          }
          const options = {
            method,
            redirect: 'error',
            signal: AbortSignal.timeout(20_000),
            credentials,
            headers: requestHeaders,
          };
          if (form) options.body = new URLSearchParams(form);
          else if (data !== undefined) options.body = JSON.stringify(data);
          const response = await fetch(path, options);
          return {
            http: response.status,
            contentType: response.headers.get('content-type'),
            text: await response.text(),
          };
        },
        {
          path,
          method,
          data,
          authorization: auth ? authorization : undefined,
          credentials,
          headers: { ...headers, 'X-Audit-Probe': marker },
          form,
        },
      );
      assert.ok(
        typeof reply.contentType === 'string' &&
          reply.contentType.toLowerCase().includes('application/json'),
        '接口未返回 JSON',
      );
      assert.ok(reply.text.trim().length > 0, '接口返回空响应体');
      const body = JSON.parse(reply.text);
      assert.ok(
        body !== null &&
          typeof body === 'object' &&
          !Array.isArray(body) &&
          Number.isInteger(body.code),
        '接口缺少整数业务码 code',
      );
      assertProbeResponse(reply.http, body, expectedCode);
      return { http: reply.http, body };
    } finally {
      endProbe(marker);
    }
  },
  async goto(path) {
    await drainBeforeNavigation('页面导航前业务接口');
    await page.goto(routeUrl(path), {
      waitUntil: 'domcontentloaded',
    });
    const parsedUrl = new URL(page.url());
    assert.equal(
      parsedUrl.origin,
      expectedOrigin,
      '页面跳转到非绑定站点',
    );
    assert.ok(
      parsedUrl.pathname.startsWith(expectedBasePath),
      '页面跳转到非绑定部署子路径',
    );
    await page.locator('#__vben_main_content').waitFor({ timeout: 20_000 });
    await page.waitForFunction(
      (expected) =>
        document.querySelector('#app')?.__vue_app__?.config.globalProperties
          .$router.currentRoute.value.path === expected,
      path,
    );
    await page.waitForFunction(
      () =>
        !document.querySelector(
          '#__vben_main_content [class*="-enter-active"], #__vben_main_content [class*="-leave-active"]',
        ),
    );
    await page.waitForTimeout(200);
    await settle();
    if (
      verifiedPrincipal === null &&
      typeof authorization === 'string' &&
      authorization.length > 0
    ) {
      await api.verifyPrincipal(expectedPrincipal);
    }
  },
  async login(username = expectedPrincipal, password = adminPassword) {
    assert.ok(
      typeof password === 'string' && password.trim().length > 0,
      '登录密码不能为空',
    );
    await drainBeforeNavigation('登录跳转前业务接口');
    await page.goto(routeUrl('/auth/login'));
    assert.equal(
      new URL(page.url()).origin,
      expectedOrigin,
      '登录页跳转到非绑定站点',
    );
    await page.waitForFunction(
      () =>
        document.querySelector('#__vben_main_content') ||
        document.querySelector('input[placeholder="请输入用户名"]'),
    );
    let freshLogin = false;
    let loginData = null;
    if (page.url().includes('#/auth/')) {
      freshLogin = true;
      await page.getByPlaceholder('请输入用户名', { exact: true }).fill(username);
      await page.getByPlaceholder('密码', { exact: true }).fill(password);
      const [response] = await Promise.all([
        page.waitForResponse(
          (reply) =>
            new URL(reply.url()).pathname.endsWith('/admin-api/system/auth/login') &&
            reply.request().method() === 'POST',
          { timeout: 15_000 },
        ),
        page.getByRole('button', { name: 'login', exact: true }).click(),
      ]);
      assert.equal(response.status(), 200, '登录 HTTP 状态不符');
      const loginBody = await response.json();
      assert.equal(loginBody.code, 0, '登录失败');
      loginData = loginBody.data;
      await page.waitForURL(
        (url) => url.hash.startsWith('#/') && !url.hash.startsWith('#/auth/'),
        { timeout: 20_000 },
      );
    }
    await settle();
    const permissionInfo = await api.verifyPrincipal(username);
    return { freshLogin, loginData, permissionInfo };
  },
};

let runError = null;
let anonymousCoverage;
try {
  await observeReplay(page, expectedOrigin);
  await readOpenApiSpec();
  const run = (await import(pathToFileURL(phaseModulePath).href)).default;
  assert.equal(typeof run, 'function', `阶段模块未导出默认函数：${phase}`);
  if (phase === 'core-crud') await api.login();
  const result = await run(api);
  if (phase === 'auth-matrix') {
    anonymousCoverage = { ...result, filtered: caseFilter !== null };
  }
} catch (error) {
  runError = failureReason(error);
  phaseFailures.push({ kind: 'phase-exception', reason: runError, case: currentCase });
} finally {
  if (!page.isClosed()) {
    try {
      await drainInFlightRequests({
        timeoutMs: 10_000,
        quietMs: 150,
        label: '阶段收尾业务接口',
      });
    } catch {
      phaseFailures.push({ kind: 'teardown-drain', case: currentCase });
    }
  } else if (pending.size > 0) {
    try {
      await waitWithTimeout(
        Promise.allSettled([...pending]),
        10_000,
        `阶段收尾等待超时，仍有 ${pending.size} 个响应体未读取完成`,
      );
    } catch {
      phaseFailures.push({ kind: 'teardown-drain', case: currentCase });
    }
  }
  await closeContextWithTimeout(context, phaseFailures);
  const unattributedCalls = calls.filter((call) => !requestContext.get(call).inTest);
  const unattributedApiFailures = evaluateRecoveryAndFailures(unattributedCalls);
  const unattributedErrors = errors.filter((item) => !item.inTest);
  const unattributedFailedRequests = failedRequests.filter(
    (item) => !requestContext.get(item).inTest,
  );
  const unattributedIdentityErrors = identityErrors.filter(
    (item) => !item.inTest,
  );
  if (runError === null && results.length === 0) {
    phaseFailures.push({
      kind: 'zero-cases',
      case: currentCase,
      error: `本阶段零场景执行（被过滤器排除 ${filteredOutCount} 个），不能视为通过`,
    });
  }
  if (unattributedApiFailures.length > 0) {
    phaseFailures.push({
      kind: 'unattributed-api',
      count: unattributedApiFailures.length,
      items: unattributedApiFailures,
    });
  }
  if (unattributedErrors.length > 0) {
    phaseFailures.push({
      kind: 'unattributed-pageerror',
      count: unattributedErrors.length,
      items: unattributedErrors,
    });
  }
  if (unattributedFailedRequests.length > 0) {
    phaseFailures.push({
      kind: 'unattributed-requestfailed',
      count: unattributedFailedRequests.length,
      items: unattributedFailedRequests,
    });
  }
  if (unattributedIdentityErrors.length > 0) {
    phaseFailures.push({
      kind: 'unattributed-identity',
      count: unattributedIdentityErrors.length,
      items: unattributedIdentityErrors,
    });
  }

  try {
    await atomicWriteJson(join(output, 'calls.json'), calls);
    await atomicWriteJson(join(output, 'page-errors.json'), errors);
    await atomicWriteJson(join(output, 'failed-requests.json'), failedRequests);
  } catch {
    phaseFailures.push({ kind: 'evidence-write' });
  }
  try {
    const summary = await writePhaseResult(output, browserRoot, results, phaseFailures, {
      auditRunId: expectedAuditRunId,
      buildId: expectedBuildId,
      phase,
      evidencePhase,
      attemptId,
      filteredOut: filteredOutCount,
      anonymousCoverage,
      tokenRotations: tokenRotations.length,
    });
    if (summary.status === 'failed') {
      process.exitCode = 1;
      process.stderr.write(`AUDIT_PHASE_FAILED: ${JSON.stringify(phaseFailures)}\n`);
    }
    process.stdout.write(`${JSON.stringify(summary)}\n`);
  } catch {
    process.exitCode = 1;
    process.stderr.write('AUDIT_RESULT_WRITE_FAILED\n');
  }
}
