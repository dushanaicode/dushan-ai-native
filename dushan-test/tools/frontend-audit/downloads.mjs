import assert from 'node:assert/strict';
import { Buffer } from 'node:buffer';
import { execFileSync } from 'node:child_process';
import { buffer } from 'node:stream/consumers';

import { waitWithTimeout } from './evidence.mjs';
import { resolveAuditPython } from './user-import-fixtures.mjs';

export const logoBytes = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aC1cAAAAASUVORK5CYII=',
  'base64',
);
export const fileBytes = Buffer.from('Native 浏览器上传下载内容校验\n123456789\n');

const spreadsheet = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
const inspectArchive = `
import io, sys, zipfile

payload = io.BytesIO(sys.stdin.buffer.read())
with zipfile.ZipFile(payload) as archive:
    if not archive.namelist() or archive.testzip() is not None:
        raise ValueError
    if sys.argv[1] == 'xlsx':
        from openpyxl import load_workbook

        workbook = load_workbook(payload, read_only=True)
        try:
            if not workbook.worksheets:
                raise ValueError
            for sheet in workbook.worksheets:
                next(sheet.values, None)
        finally:
            workbook.close()
    elif not any(name.endswith(('.py', '.vue', '.ts')) for name in archive.namelist()):
        raise ValueError
`;

export function downloadKind(path) {
  if (path === '/admin-api/infra/codegen/download') return 'zip';
  if (path === '/admin-api/system/user/get-import-template') return 'template';
  if (/^\/admin-api\/.+\/export-excel$/.test(path)) return 'xlsx';
  if (/^\/admin-api\/infra\/file\/(?:private\/[^/]+|[^/]+\/get)\//.test(path)) return 'file';
}

export function validatePayload(server, kind, http, contentType, bytes) {
  assert.equal(http, 200, '下载 HTTP 状态不符');
  assert.equal(typeof contentType, 'string', '下载缺少媒体类型');
  const media = contentType.split(';')[0].trim().toLowerCase();
  if (kind === 'file') {
    if (media === 'image/png') {
      assert.ok(bytes.equals(logoBytes), '图标与上传内容不符');
    } else {
      assert.ok(['text/plain', 'application/octet-stream'].includes(media), '文件类型不符');
      assert.ok(bytes.equals(fileBytes), '文本内容不符');
    }
    return;
  }
  assert.ok(['zip', 'xlsx', 'template'].includes(kind), '未声明下载接口');
  const allowed = kind === 'zip' ? 'application/zip' : spreadsheet;
  assert.ok([allowed, 'application/octet-stream'].includes(media), '下载媒体类型不符');
  assert.ok(bytes.subarray(0, 4).toString('hex') === '504b0304', '压缩文件头无效');
  if (kind === 'xlsx') assert.ok(bytes.length > 1000, '导出文件过小');
  const python = resolveAuditPython(server);
  try {
    execFileSync(python, ['-B', '-c', inspectArchive, kind === 'zip' ? 'zip' : 'xlsx'], {
      input: bytes, stdio: 'pipe', timeout: 15_000,
    });
  } catch {
    throw new Error('下载文件结构或校验和无效');
  }
}

export async function verifyDownload(page, server, kind, click, expectedPath) {
  const origin = new URL(page.url()).origin;
  const [reply, file, action] = await Promise.allSettled([
    page.waitForResponse((reply) => {
      const url = new URL(reply.url());
      return reply.request().method() === 'GET' && url.origin === origin &&
        downloadKind(url.pathname) === kind &&
        (expectedPath === undefined || url.pathname === expectedPath);
    }, { timeout: 20_000 }),
    page.waitForEvent('download', { timeout: 20_000 }),
    Promise.resolve().then(click),
  ]);
  try {
    assert.ok(action.status === 'fulfilled', '触发下载失败');
    assert.ok(reply.status === 'fulfilled', '未收到匹配的下载响应');
    assert.ok(file.status === 'fulfilled', '未收到下载文件');
    const response = reply.value;
    const download = file.value;
    const failed = await waitWithTimeout(download.failure(), 20_000, '浏览器下载超时');
    assert.ok(failed === null, '浏览器下载失败');
    const bytes = await waitWithTimeout(
      download.createReadStream().then((stream) => buffer(stream)), 20_000, '读取下载超时',
    );
    const type = response.headers()['content-type'];
    validatePayload(server, kind, response.status(), type, bytes);
    if (kind === 'file') assert.ok(bytes.equals(fileBytes), '下载与上传内容不符');
    if (download.url().startsWith('blob:')) {
      const body = await waitWithTimeout(response.body(), 20_000, '读取下载响应超时');
      assert.ok(bytes.equals(body), '下载与接口内容不符');
    } else {
      assert.ok(download.url() === response.url(), '下载来源不符');
    }
    const extension = { zip: '.zip', xlsx: '.xlsx', template: '.xlsx', file: '.txt' }[kind];
    assert.ok(download.suggestedFilename().endsWith(extension), '下载文件名类型不符');
    return { kind, bytes: bytes.length };
  } finally {
    if (file.status === 'fulfilled') {
      await waitWithTimeout(file.value.delete(), 10_000, '清理下载超时');
    }
  }
}
