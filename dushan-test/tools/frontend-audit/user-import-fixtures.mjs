import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, statSync } from 'node:fs';
import { readFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const BUILDER_SCRIPT = join(SCRIPT_DIR, 'build_user_import_xlsx.py');

export function resolveAuditPython(server) {
  const candidates = [];
  if (
    server !== null &&
    typeof server === 'object' &&
    Object.hasOwn(server, 'pythonExecutable')
  ) {
    candidates.push({
      label: 'server.pythonExecutable',
      value: server.pythonExecutable,
    });
  }
  if (Object.hasOwn(process.env, 'DUSHAN_AUDIT_PYTHON')) {
    candidates.push({
      label: 'DUSHAN_AUDIT_PYTHON',
      value: process.env.DUSHAN_AUDIT_PYTHON,
    });
  }
  if (candidates.length === 0) {
    throw new Error(
      '缺少显式 Python 解释器配置（server.json 的 pythonExecutable 或环境变量 DUSHAN_AUDIT_PYTHON），禁止回退 PATH 中的 python',
    );
  }
  const { label, value } = candidates[0];
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new Error(`${label} 必须是非空文件路径`);
  }
  const candidate = value.trim();
  if (!existsSync(candidate) || !statSync(candidate).isFile()) {
    throw new Error(`指定的 Python 解释器不存在或不是文件（${label}）：${candidate}`);
  }
  return candidate;
}

function deterministicMobile(prefix, hexSlice) {
  const numeric = BigInt(`0x${hexSlice}`) % 100_000_000n;
  return `${prefix}${numeric.toString().padStart(8, '0')}`;
}

export async function prepareUserImportFixtures(api, { scope }) {
  const { assert, server, work } = api;
  assert.ok(
    typeof scope === 'string' && scope.trim().length > 0,
    '生成用户导入夹具必须指定非空 scope',
  );
  const pythonExecutable = resolveAuditPython(server);
  const template = await api.binary('/admin-api/system/user/get-import-template');
  assert.equal(template.subarray(0, 4).toString('hex'), '504b0304', '导入模板不是 XLSX');

  const digest = createHash('sha256')
    .update(`${server.auditRunId}:${scope.trim()}`)
    .digest('hex');
  const importUsername = `qaimp${digest.slice(0, 8)}`;
  const replacementUsername = `qarep${digest.slice(8, 16)}`;
  const importMobile = deterministicMobile('158', digest.slice(16, 24));
  const replacementMobile = deterministicMobile('159', digest.slice(24, 32));

  execFileSync(
    pythonExecutable,
    [
      '-B',
      BUILDER_SCRIPT,
      '--out-dir',
      work,
      '--import-username',
      importUsername,
      '--import-mobile',
      importMobile,
      '--replacement-username',
      replacementUsername,
      '--replacement-mobile',
      replacementMobile,
    ],
    {
      input: template,
      stdio: 'pipe',
      timeout: 30_000,
    },
  );

  const importFile = join(work, 'user-import.xlsx');
  const replacementFile = join(work, 'user-import-replacement.xlsx');
  const updateFile = join(work, 'user-import-update.xlsx');
  for (const filePath of [importFile, replacementFile, updateFile]) {
    const content = await readFile(filePath);
    assert.equal(
      content.subarray(0, 4).toString('hex'),
      '504b0304',
      `生成的用户导入文件不是有效 XLSX：${filePath}`,
    );
  }

  return {
    importFile,
    replacementFile,
    updateFile,
    importUsername,
    replacementUsername,
    importMobile,
    replacementMobile,
  };
}
