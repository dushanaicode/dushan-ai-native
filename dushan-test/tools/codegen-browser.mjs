import assert from 'node:assert/strict';
import { randomUUID } from 'node:crypto';
import { existsSync, lstatSync, realpathSync } from 'node:fs';
import { mkdir } from 'node:fs/promises';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';
import process from 'node:process';
import { pathToFileURL } from 'node:url';

import { verifyDownload } from './frontend-audit/downloads.mjs';
import {
  atomicWriteJson,
  closeContextWithTimeout,
  failureReason,
  normalizeLoopbackOrigin,
  observePageErrors,
  readAuditJson,
  requestRecord,
  routeTemplate,
  waitWithTimeout,
} from './frontend-audit/evidence.mjs';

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

const tempRoot = resolve('Temp');
assert.ok(existsSync(tempRoot), `受控临时根目录不存在：${tempRoot}`);
const work = ensureWithinDirectory(
  process.env.DUSHAN_CODEGEN_WORKDIR,
  tempRoot,
  false,
  'DUSHAN_CODEGEN_WORKDIR',
);
const donePath = join(work, 'browser-done.json');
assert.ok(
  !existsSync(donePath),
  `工作目录中残留历史 browser-done.json，拒绝覆盖或复用：${donePath}`,
);
const serverInfo = await readAuditJson(join(work, 'browser-server.json'));
assert.ok(
  serverInfo !== null && typeof serverInfo === 'object',
  'browser-server.json 必须为有效 JSON 对象',
);
assert.ok(
  typeof serverInfo.runId === 'string' && serverInfo.runId.trim().length > 0,
  'browser-server.json 缺少非空 runId',
);
assert.ok(
  Number.isInteger(serverInfo.port) &&
    serverInfo.port >= 1 &&
    serverInfo.port <= 65535,
  'browser-server.json 必须包含有效 port',
);
const runId = serverInfo.runId.trim();
const port = serverInfo.port;
let rawOrigin;
if (Object.hasOwn(process.env, 'DUSHAN_CODEGEN_ORIGIN')) {
  rawOrigin = process.env.DUSHAN_CODEGEN_ORIGIN;
} else {
  assert.ok(
    Object.hasOwn(serverInfo, 'frontendOrigin') &&
      typeof serverInfo.frontendOrigin === 'string' &&
      serverInfo.frontendOrigin.trim().length > 0,
    'browser-server.json 缺少非空 frontendOrigin',
  );
  rawOrigin = serverInfo.frontendOrigin;
}
const frontendOrigin = normalizeLoopbackOrigin(rawOrigin);
const entryPath = Object.hasOwn(process.env, 'DUSHAN_CODEGEN_ENTRY_PATH')
  ? process.env.DUSHAN_CODEGEN_ENTRY_PATH
  : '/Temp/codegen-fix/index.html';
assert.ok(
  typeof entryPath === 'string' && entryPath.startsWith('/'),
  'DUSHAN_CODEGEN_ENTRY_PATH 必须以 / 开头',
);

assert.ok(
  typeof process.env.PLAYWRIGHT_ENTRY === 'string' &&
    process.env.PLAYWRIGHT_ENTRY.trim().length > 0 &&
    existsSync(process.env.PLAYWRIGHT_ENTRY),
  `PLAYWRIGHT_ENTRY 缺失或指向不存在文件：${process.env.PLAYWRIGHT_ENTRY}`,
);
const { chromium } = await import(
  pathToFileURL(process.env.PLAYWRIGHT_ENTRY).href
);

await mkdir(join(work, 'browser'), { recursive: true });
const errors = [];
const requests = [];
const cleanupErrors = [];
const attemptId = randomUUID();
const result = { runId, attemptId, success: false, requests, errors, checks: [] };
let context = null;
let page = null;
try {
  context = await chromium.launchPersistentContext(
    join(work, 'browser/profile'),
    {
      channel: 'chrome',
      chromiumSandbox: true,
      headless: true,
      acceptDownloads: true,
      downloadsPath: join(work, 'runtime', 'downloads', attemptId),
      viewport: { width: 1600, height: 1000 },
    },
  );
  page = context.pages()[0];
  page.setDefaultTimeout(12_000);
  observePageErrors(page, (reason) => errors.push(reason));
  const routes = Object.fromEntries([
    'create-list', 'table/page', 'detail', 'update', 'preview', 'sync-from-db',
    'db/table/page', 'table/list', 'download',
  ].map((name) => [`/admin-api/infra/codegen/${name}`, true]));
  await page.route('**/admin-api/**', async (route) => {
    const request = route.request();
    try {
      const url = new URL(request.url());
      assert.ok(url.origin === frontendOrigin, '接口来源不符');
      const response = await route.fetch({
        url: `http://127.0.0.1:${port}${url.pathname}${url.search}`,
        headers: { ...request.headers(), origin: 'http://testserver' },
        maxRedirects: 0,
      });
      const headers = response.headers();
      delete headers['set-cookie'];
      assert.equal(response.status(), 200, '接口 HTTP 状态不符');
      if (url.pathname.startsWith('/admin-api/infra/codegen/') &&
          url.pathname !== '/admin-api/infra/codegen/download') {
        const contentType = headers['content-type'];
        assert.ok(typeof contentType === 'string' && contentType.toLowerCase().includes('application/json'),
          '代码生成接口未返回 JSON');
        const body = await response.json();
        assert.ok(Number.isInteger(body.code), '代码生成接口缺少整数业务码');
        requests.push(requestRecord(request.method(), routeTemplate(url.pathname, routes),
          response.status(), body.code, body.traceId));
      }
      await route.fulfill({ response, headers });
    } catch (error) {
      errors.push(failureReason(error));
      await route.abort().catch(() => errors.push('abort'));
    }
  });
  await page.goto(`${frontendOrigin}${entryPath}`);
  await page.getByRole('button', { name: '导入表', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await dialog
    .getByRole('textbox', { name: '表名称', exact: true })
    .fill('qa_record');
  await dialog.getByRole('button', { name: '搜索', exact: true }).click();
  await dialog
    .getByRole('row')
    .filter({ hasText: 'qa_record' })
    .getByRole('cell')
    .first()
    .click();
  await dialog.getByRole('button', { name: '确认', exact: true }).click();
  await dialog.waitFor({ state: 'hidden' });
  await page.getByRole('button', { name: '修改', exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelector('input[placeholder="请输入表名称"]')?.value ===
      'qa_record',
  );
  await page
    .getByRole('textbox', { name: '备注', exact: true })
    .fill('浏览器完整流程通过');
  await page.getByRole('button', { name: '下一步', exact: true }).click();
  await page.getByRole('button', { name: '下一步', exact: true }).click();
  assert.equal(
    await page
      .getByRole('textbox', { name: '模块名', exact: false })
      .inputValue(),
    'qa',
  );
  assert.equal(
    await page
      .getByRole('textbox', { name: '业务名', exact: false })
      .inputValue(),
    'record',
  );
  await page
    .getByText('Vue3 Vben5 Element Plus', { exact: true })
    .first()
    .waitFor();
  result.checks.push('导入、详情请求和生成配置回填');

  await page
    .getByRole('combobox', { name: '生成模板', exact: true })
    .press('Enter');
  await page.getByRole('option', { name: '树形 CRUD', exact: true }).click();
  await page
    .getByRole('combobox', { name: '父编号字段', exact: false })
    .waitFor();
  await page
    .getByRole('combobox', { name: '生成模板', exact: true })
    .press('Enter');
  await page.getByRole('option', { name: '主子表 CRUD', exact: true }).click();
  await page
    .getByRole('combobox', { name: '关联主表', exact: false })
    .waitFor();
  await page
    .getByRole('combobox', { name: '生成模板', exact: true })
    .press('Enter');
  await page.getByRole('option', { name: '基础 CRUD', exact: true }).click();
  assert.equal(
    await page
      .getByRole('textbox', { name: '模块名', exact: false })
      .inputValue(),
    'qa',
  );
  result.checks.push('树表、主子表、CRUD切换不丢基础配置');

  await page
    .getByRole('combobox', { name: '上级菜单', exact: false })
    .press('Enter');
  await page.getByRole('option', { name: '顶级菜单', exact: true }).click();
  const saving = page.waitForResponse(
    (response) =>
      response.request().method() === 'PUT' &&
      new URL(response.url()).pathname === '/admin-api/infra/codegen/update',
    { timeout: 15_000 },
  );
  await page.getByRole('button', { name: '保存', exact: true }).click();
  assert.equal((await (await saving).json()).code, 0);
  await page.getByRole('button', { name: '修改', exact: true }).waitFor();
  await page.getByRole('button', { name: '修改', exact: true }).click();
  await page.waitForFunction(
    () =>
      document.querySelector('[placeholder="请输入备注"]')?.value ===
      '浏览器完整流程通过',
  );
  await page.getByRole('button', { name: '下一步', exact: true }).click();
  await page.getByRole('button', { name: '下一步', exact: true }).click();
  await page.getByText('顶级菜单', { exact: true }).first().waitFor();
  result.checks.push('顶级菜单0保存、列表刷新、再次读取');
  await page.getByRole('button', { name: '返回', exact: true }).click();

  await page.getByRole('button', { name: '预览', exact: true }).click();
  await page
    .getByRole('dialog')
    .getByText('14 个文件', { exact: true })
    .waitFor();
  await page
    .getByRole('dialog')
    .getByRole('treeitem', { name: 'data.ts', exact: true })
    .click();
  const code = await page
    .getByRole('dialog')
    .locator('code:visible')
    .innerText();
  assert(!code.includes('hasAccessByCodes'));
  assert(code.includes("slots: { default: 'actions' }"));
  const previewDialog = page.getByRole('dialog');
  await previewDialog.locator(':scope > button:has(svg.lucide-x)').click();
  await previewDialog.waitFor({ state: 'hidden' });
  result.checks.push('14文件预览与新模板');

  await page.getByRole('button', { name: '更多', exact: true }).click();
  const zip = await verifyDownload(page, serverInfo, 'zip', () =>
    page.getByRole('menuitem', { name: '生成代码', exact: true }).click(),
  );
  result.downloadBytes = zip.bytes;
  result.checks.push('浏览器 ZIP 下载校验');
  await page.getByRole('menu', { name: '更多' }).waitFor({ state: 'hidden' });
  await page.getByRole('button', { name: '更多', exact: true }).click();
  await page.getByRole('menuitem', { name: '同步', exact: true }).click();
  const syncPopconfirm = page.locator('.el-popconfirm:visible');
  await syncPopconfirm.waitFor({ state: 'visible', timeout: 8000 });
  const syncing = page.waitForResponse(
    (response) =>
      response.request().method() === 'PUT' &&
      new URL(response.url()).pathname ===
        '/admin-api/infra/codegen/sync-from-db',
    { timeout: 15_000 },
  );
  await syncPopconfirm
    .getByRole('button', { name: '确定', exact: true })
    .click({ timeout: 8000 });
  await syncPopconfirm.waitFor({ state: 'hidden', timeout: 8000 });
  assert.equal((await (await syncing).json()).code, 0);
  result.checks.push('同步表结构确认和接口');
  assert.deepEqual(errors, []);
  assert(requests.every((request) => request.code === 0));
  result.success = true;
} catch (error) {
  result.failure = failureReason(error);
  process.exitCode = 1;
} finally {
  if (page !== null && !page.isClosed()) {
    try {
      await waitWithTimeout(page.unrouteAll({ behavior: 'wait' }), 15_000, '解除拦截超时');
    } catch {
      cleanupErrors.push({ kind: 'unroute' });
    }
  }
  if (context !== null) {
    await closeContextWithTimeout(context, cleanupErrors);
  }
  if (cleanupErrors.length > 0 || errors.length > 0 || requests.some((item) => item.code !== 0)) {
    result.cleanupErrors = cleanupErrors;
    result.success = false;
    process.exitCode = 1;
  }
  try {
    await atomicWriteJson(join(work, 'browser-result.json'), result);
    await atomicWriteJson(donePath, { runId, attemptId, success: result.success });
  } catch {
    result.success = false;
    result.failure = 'result-write';
    process.exitCode = 1;
  }
}
console.log(
  JSON.stringify(
    {
      runId,
      success: result.success,
      checks: result.checks,
      failure: result.failure,
      errors,
    },
    null,
    2,
  ),
);
