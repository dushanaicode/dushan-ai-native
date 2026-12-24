import assert from 'node:assert/strict';
import { Buffer } from 'node:buffer';
import { execFileSync } from 'node:child_process';
import { randomUUID } from 'node:crypto';
import { existsSync, lstatSync, realpathSync } from 'node:fs';
import { mkdir, unlink } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';
import process from 'node:process';
import { pathToFileURL } from 'node:url';

import {
  atomicWriteJson,
  closeContextWithTimeout,
  fetchBindingJson,
  observePageErrors,
  readAuditJson,
  verifyQrBinding,
  waitWithTimeout,
} from './frontend-audit/evidence.mjs';

const TEST_BINDING_PATH = '/admin-api/__test_binding';
const ALLOWED_HISTORY_MODES = new Set(['history', 'hash']);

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

function resolveHistoryMode(env) {
  if (!Object.hasOwn(env, 'DUSHAN_QR_HISTORY')) return 'history';
  const raw = env.DUSHAN_QR_HISTORY;
  assert.ok(
    typeof raw === 'string' && ALLOWED_HISTORY_MODES.has(raw),
    'DUSHAN_QR_HISTORY 仅允许 history 或 hash',
  );
  return raw;
}

function normalizeBasePath(raw, label) {
  assert.ok(
    typeof raw === 'string' && raw.trim().length > 0,
    `${label} 不能为空`,
  );
  const value = raw.trim();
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

function resolvePythonExecutable(env, serverDoc) {
  const fromEnv = Object.hasOwn(env, 'DUSHAN_QR_PYTHON')
    ? env.DUSHAN_QR_PYTHON
    : undefined;
  const fromServer = Object.hasOwn(serverDoc, 'pythonExecutable')
    ? serverDoc.pythonExecutable
    : undefined;
  const raw = fromEnv !== undefined ? fromEnv : fromServer;
  assert.ok(
    typeof raw === 'string' && raw.trim().length > 0,
    '缺少显式 Python 解释器配置：请设置 DUSHAN_QR_PYTHON 或在 server.json 中声明 pythonExecutable',
  );
  const candidate = resolve(raw.trim());
  assert.ok(
    existsSync(candidate) && lstatSync(candidate).isFile(),
    `指定的 Python 解释器不存在或不是文件：${candidate}`,
  );
  execFileSync(candidate, ['-B', '-c', 'from PIL import Image'], {
    cwd: process.cwd(),
    env,
    timeout: 10_000,
    stdio: 'pipe',
  });
  return candidate;
}

const historyMode = resolveHistoryMode(process.env);
const hashHistory = historyMode === 'hash';
const envBasePath = Object.hasOwn(process.env, 'DUSHAN_QR_BASE_PATH')
  ? normalizeBasePath(process.env.DUSHAN_QR_BASE_PATH, 'DUSHAN_QR_BASE_PATH')
  : null;

const tempRoot = resolve('Temp');
assert.ok(existsSync(tempRoot), `受控临时根目录不存在：${tempRoot}`);
const workTarget = Object.hasOwn(process.env, 'DUSHAN_QR_WORKDIR')
  ? process.env.DUSHAN_QR_WORKDIR
  : resolve('Temp/qr-login-production/browser');
const work = ensureWithinDirectory(
  workTarget,
  tempRoot,
  false,
  'DUSHAN_QR_WORKDIR',
);
const resultPath = join(work, 'result.json');
assert.ok(
  !existsSync(resultPath),
  `工作目录中残留历史 result.json，拒绝覆盖或复用：${resultPath}`,
);
const server = await readAuditJson(join(work, 'server.json'));
assert.ok(
  server !== null &&
    typeof server === 'object' &&
    typeof server.runId === 'string' &&
    server.runId.trim().length > 0 &&
    Number.isInteger(server.apiPort) &&
    server.apiPort >= 1 &&
    server.apiPort <= 65535 &&
    Number.isInteger(server.webPort) &&
    server.webPort >= 1 &&
    server.webPort <= 65535,
  'server.json 必须包含非空 runId 及有效的 apiPort 与 webPort',
);
const expectedRunId = server.runId.trim();
assert.ok(
  typeof server.adminPassword === 'string' &&
    server.adminPassword.trim().length > 0,
  'server.json 必须包含非空 adminPassword',
);
assert.ok(
  typeof server.basePath === 'string' && server.basePath.trim().length > 0,
  'server.json 必须包含非空 basePath',
);
const serverBasePath = normalizeBasePath(server.basePath, 'server.basePath');
if (envBasePath !== null) {
  assert.ok(
    envBasePath === serverBasePath,
    'DUSHAN_QR_BASE_PATH 与 server.basePath 不一致',
  );
}
assert.equal(server.historyMode, historyMode, '扫码路由模式与宿主不符');
const expectedBasePath = serverBasePath;
const adminPassword = server.adminPassword;
const origin = `http://localhost:${server.webPort}`;

// 启动浏览器前先核实站点代理与隔离后端绑定，避免点击错误站点。
const [directBinding, siteBinding] = await Promise.all([
  fetchBindingJson(
    `http://127.0.0.1:${server.apiPort}${TEST_BINDING_PATH}`,
    '隔离后端实例',
  ),
  fetchBindingJson(`${origin}${TEST_BINDING_PATH}`, '前端站点代理'),
]);
const normalizeRoot = (path) => {
  const root = ensureWithinDirectory(path, tempRoot, false, 'resourceRoot');
  return process.platform === 'win32' ? root.toLowerCase() : root;
};
for (const live of [directBinding, siteBinding]) {
  verifyQrBinding(server.binding, live, normalizeRoot);
}

const pythonExe = resolvePythonExecutable(process.env, server);
assert.ok(
  typeof process.env.PLAYWRIGHT_ENTRY === 'string' &&
    process.env.PLAYWRIGHT_ENTRY.trim().length > 0 &&
    existsSync(process.env.PLAYWRIGHT_ENTRY),
  `PLAYWRIGHT_ENTRY 缺失或指向不存在文件：${process.env.PLAYWRIGHT_ENTRY}`,
);
const { chromium } = await import(
  pathToFileURL(process.env.PLAYWRIGHT_ENTRY).href
);
const require = createRequire(
  new URL(
    '../../dushan-frontend/apps/web-ele/package.json',
    import.meta.url,
  ),
);
const jsQR = require('jsqr');
const basePrefix =
  expectedBasePath === '/' ? '' : expectedBasePath.slice(0, -1);
const routeUrl = (path) =>
  `${origin}${basePrefix}${hashHistory ? '/#' : ''}${path}`;
const appRoutePath = (url) => {
  if (hashHistory) return url.hash.slice(1);
  return basePrefix && url.pathname.startsWith(basePrefix)
    ? url.pathname.slice(basePrefix.length)
    : url.pathname;
};
const contexts = [];
const errors = [];
const checked = [];
await mkdir(join(work, 'runtime'), { recursive: true });
const cameraPath = join(work, 'runtime', `${randomUUID()}.y4m`);

async function context(name, mobile = false) {
  const result = await chromium.launchPersistentContext(
    join(work, `${name}-profile`),
    {
      channel: 'chrome',
      chromiumSandbox: true,
      headless: true,
      viewport: mobile
        ? { width: 390, height: 844 }
        : { width: 1440, height: 980 },
      ...(mobile
        ? {
            isMobile: true,
            hasTouch: true,
            userAgent:
              'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1',
            args: [
              '--use-fake-device-for-media-stream',
              '--use-fake-ui-for-media-stream',
              `--use-file-for-fake-video-capture=${cameraPath}`,
            ],
          }
        : {}),
    },
  );
  contexts.push(result);
  await result.clearCookies();
  await result.addInitScript((run) => {
    if (sessionStorage.getItem('qr-qa-run') === run) return;
    localStorage.clear();
    sessionStorage.clear();
    sessionStorage.setItem('qr-qa-run', run);
  }, `${name}-${Date.now()}`);
  const page = result.pages()[0];
  page.setDefaultTimeout(30000);
  observePageErrors(page, (reason) => errors.push(reason));
  return { page, context: result };
}

async function authData(page, method, path) {
  const response = await page.waitForResponse(
    (reply) =>
      reply.url() === `${origin}/admin-api/system/auth/${path}` &&
      reply.request().method() === method,
    { timeout: 20_000 },
  );
  assert.equal(response.status(), 200, '认证接口 HTTP 状态异常');
  const contentType = response.headers()['content-type'];
  assert.ok(
    typeof contentType === 'string' &&
      contentType.toLowerCase().includes('application/json'),
    '认证接口响应非 JSON',
  );
  const body = await response.json();
  assert.ok(body.code === 0, '认证接口业务失败');
  return body.data;
}

async function code(page) {
  const image = page.locator('img[alt="扫码登录"]');
  await image.waitFor({ state: 'visible' });
  await page.waitForFunction(
    () => document.querySelector('img[alt="扫码登录"]')?.naturalWidth > 0,
  );
  const pixels = await image.evaluate((img) => {
    const canvas = document.createElement('canvas');
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(img, 0, 0);
    return {
      rgba: [...ctx.getImageData(0, 0, canvas.width, canvas.height).data],
      width: canvas.width,
      height: canvas.height,
      png: img.src.split(',')[1],
    };
  });
  const decoded = jsQR(
    new Uint8ClampedArray(pixels.rgba),
    pixels.width,
    pixels.height,
  );
  assert.ok(decoded);
  const prefix = `${routeUrl('/auth/qr-scan')}?ticket=`;
  assert.ok(
    decoded.data.startsWith(prefix),
    '二维码前缀与当前部署模式不符',
  );
  assert.ok(/^[\w-]{43}$/.test(decoded.data.slice(prefix.length)));
  return { url: decoded.data, png: pixels.png };
}

function video(png) {
  execFileSync(
    pythonExe,
    [
      '-B',
      '-c',
      [
        'import sys',
        'from pathlib import Path',
        'from PIL import Image',
        'import io',
        'qr = Image.open(io.BytesIO(sys.stdin.buffer.read())).convert("RGB")',
        'image = Image.new("RGB", (640, 480), "white")',
        'image.paste(qr, ((640 - qr.width) // 2, (480 - qr.height) // 2))',
        'y, u, v = image.convert("YCbCr").split()',
        'frame = y.tobytes() + u.resize((320, 240)).tobytes() + v.resize((320, 240)).tobytes()',
        'with Path(sys.argv[1]).open("wb") as stream:',
        '    stream.write(b"YUV4MPEG2 W640 H480 F10:1 Ip A1:1 C420jpeg\\n")',
        '    for _ in range(30):',
        '        stream.write(b"FRAME\\n" + frame)',
      ].join('\n'),
      cameraPath,
    ],
    {
      cwd: process.cwd(),
      env: process.env,
      input: Buffer.from(png, 'base64'),
      stdio: 'pipe',
      timeout: 15_000,
    },
  );
}

function passed(name) {
  checked.push(name);
}

async function rejectedQr(page, action, qr, expected, source = origin) {
  const ticket = qr.url.slice(qr.url.indexOf('?ticket=') + 8);
  const response = await page.context().request.post(`${origin}/admin-api/system/auth/qr-login/${action}`, {
    data: { ticket },
    headers: { Origin: source },
    maxRedirects: 0,
    timeout: 15_000,
  });
  assert.equal(response.status(), 200, '扫码拒绝 HTTP 状态不符');
  assert.ok(response.headers()['content-type'].includes('application/json'), '扫码拒绝响应非 JSON');
  assert.equal((await response.json()).code, expected, '扫码拒绝原因不符');
}

const failures = [];
try {
  const { page: desktop } = await context('desktop');
  await desktop.goto(routeUrl('/auth/login'), { timeout: 60000 });
  await desktop.getByRole('button', { name: '扫码登录', exact: true }).click();
  const firstCode = await code(desktop);
  video(firstCode.png);
  passed('PC login displays a real same-origin QR code');
  await rejectedQr(desktop, 'poll', firstCode, 1_004_008, 'https://invalid.example');
  passed('Foreign origin is rejected');

  const { page: phone } = await context('phone', true);
  await phone.goto(firstCode.url, { timeout: 60000 });
  await phone.getByPlaceholder('请输入用户名', { exact: true }).fill('admin');
  assert.equal(
    await phone.getByRole('button', { name: '扫码登录', exact: true }).count(),
    0,
  );
  await phone.locator('input[type="password"]').fill(adminPassword);
  const [login] = await Promise.all([
    authData(phone, 'POST', 'login'),
    phone.getByRole('button', { name: 'login', exact: true }).click(),
  ]);
  await phone
    .getByRole('button', { name: '确认登录', exact: true })
    .waitFor({ state: 'visible' });
  await desktop.getByText('已扫码，请在手机上确认', { exact: true }).waitFor();
  passed('Unauthenticated phone signs in and returns to confirmation');
  const [consumed, permissions] = await Promise.all([
    authData(desktop, 'POST', 'qr-login/consume'),
    authData(desktop, 'GET', 'get-permission-info'),
    phone.getByRole('button', { name: '确认登录', exact: true }).click(),
  ]);
  assert.ok(
    typeof consumed.accessToken === 'string' && consumed.accessToken.length > 0,
  );
  assert.equal(Object.hasOwn(consumed, 'refreshToken'), false);
  assert.match(consumed.userId, /^[1-9]\d*$/);
  assert.equal(consumed.userId, login.userId);
  assert.ok(Number.isSafeInteger(consumed.expiresTime));
  assert.ok(consumed.expiresTime > Date.now());
  assert.equal(permissions.user.id, consumed.userId);
  assert.equal(permissions.user.username, 'admin');
  assert.ok(permissions.roles.includes('super_admin'));
  await desktop.waitForURL((url) => !appRoutePath(url).startsWith('/auth/'));
  passed('Phone approval creates the PC session and loads permissions');
  await rejectedQr(desktop, 'consume', firstCode, 1_002_000_014);
  passed('A consumed ticket cannot be replayed');
  await desktop.goto(routeUrl('/profile'));
  await desktop.getByText('基本信息', { exact: true }).waitFor();
  assert.equal(
    await desktop.getByRole('button', { name: '扫一扫', exact: true }).count(),
    0,
  );
  passed('PC profile hides the scanner');

  await phone
    .getByRole('button', { name: '返回个人中心', exact: true })
    .click();
  await phone.getByRole('button', { name: '扫一扫', exact: true }).waitFor();
  const [restored] = await Promise.all([
    authData(phone, 'GET', 'get-permission-info'),
    phone.reload(),
  ]);
  assert.equal(restored.user.id, login.userId);
  await phone.getByRole('button', { name: '扫一扫', exact: true }).waitFor();
  passed('Phone login persists across page reloads');
  await phone.getByRole('button', { name: '扫一扫', exact: true }).click();
  const { page: nextDesktop } = await context('desktop-second');
  // 第二个独立桌面只服务于取消这一轮，在生成二维码前开始观察。
  const loginPaths = new Set([
    '/admin-api/system/auth/qr-login/consume',
    '/admin-api/system/auth/login',
    '/admin-api/system/auth/refresh-token',
    '/admin-api/system/auth/get-permission-info',
  ]);
  const pendingLogins = new Set();
  const loginResults = [];
  let successfulLogins = 0;
  nextDesktop.on('request', (request) => {
    const url = new URL(request.url());
    if (url.origin === origin && loginPaths.has(url.pathname)) {
      pendingLogins.add(request);
    }
  });
  nextDesktop.on('response', (reply) => {
    if (!pendingLogins.has(reply.request())) return;
    loginResults.push(
      reply.json().then(
        (body) => {
          if (body === null || !Number.isInteger(body.code)) return;
          if (reply.status() === 200 && body.code === 0) {
            successfulLogins++;
            errors.push('unexpected-login');
          }
          pendingLogins.delete(reply.request());
        },
        () => errors.push('login-response-unreadable'),
      ),
    );
  });
  await nextDesktop.goto(routeUrl('/auth/qrcode-login'));
  const nextCode = await code(nextDesktop);
  video(nextCode.png);
  await phone.getByRole('button', { name: '扫一扫', exact: true }).click();
  await phone.getByRole('button', { name: '确认登录', exact: true }).waitFor();
  assert.equal(
    await phone.locator('video').evaluate((element) => element.srcObject),
    null,
  );
  passed('Phone profile scanner decodes camera frames and releases the camera');
  await Promise.all([
    authData(phone, 'POST', 'qr-login/confirm'),
    phone.getByRole('button', { name: '取消登录', exact: true }).click(),
  ]);
  await nextDesktop
    .getByText('登录已取消，可刷新二维码重新尝试', { exact: true })
    .waitFor();
  await rejectedQr(nextDesktop, 'consume', nextCode, 1_002_000_017);
  passed('A rejected ticket cannot be consumed');
  await nextDesktop.reload();
  await nextDesktop.goto(routeUrl('/profile'));
  await nextDesktop.waitForURL(
    (url) => url.origin === origin && appRoutePath(url).split('?')[0] === '/auth/login',
    { timeout: 20_000 },
  );
  await nextDesktop.getByPlaceholder('请输入用户名', { exact: true }).waitFor();
  await waitWithTimeout(Promise.all(loginResults), 10_000, '登录结果等待超时');
  assert.equal(pendingLogins.size, 0, '取消期间存在无法确认的登录请求');
  assert.equal(successfulLogins, 0);
  passed('Cancellation does not log in the PC');

  await nextDesktop.goto(routeUrl('/auth/qrcode-login'));
  const expiringCode = await code(nextDesktop);
  await nextDesktop.getByText('二维码已过期，请刷新', { exact: true })
    .waitFor({ timeout: 620_000 });
  await rejectedQr(nextDesktop, 'consume', expiringCode, 1_002_000_014);
  passed('An expired ticket cannot be consumed');
} catch {
  failures.push({ kind: 'operation' });
} finally {
  await Promise.all(
    contexts.map((item) => closeContextWithTimeout(item, failures)),
  );
  if (existsSync(cameraPath)) {
    try {
      await unlink(cameraPath);
    } catch {
      failures.push({ kind: 'camera-cleanup' });
    }
  }
}
const ok = failures.length === 0 && errors.length === 0;
const resultPayload = {
  runId: expectedRunId,
  buildId: server.binding.buildId,
  resourceRunId: server.binding.resourceRunId,
  origin,
  basePath: expectedBasePath,
  historyMode,
  status: ok ? 'passed' : 'failed',
  checked: ok ? checked : [],
  pageErrors: errors,
  failures,
  evidence: '敏感页不采集',
};
if (!ok) process.exitCode = 1;
try {
  await atomicWriteJson(resultPath, resultPayload);
  console.log(JSON.stringify({ status: resultPayload.status, failures, pageErrors: errors }));
} catch {
  process.exitCode = 1;
  process.stderr.write('QR_RESULT_WRITE_FAILED\n');
}
