import type { PluginOption } from 'vite';

import { createHash } from 'node:crypto';
import { lstat, readdir, readFile, realpath, stat } from 'node:fs/promises';
import { EOL } from 'node:os';
import { basename, dirname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { dateUtil, findMonorepoRoot, readPackageJSON } from '@vben/node-utils';

import approvedLicenses from './approved-licenses.json';

const APPROVED_LICENSES = new Map(Object.entries(approvedLicenses));
const REPOSITORY_LICENSE_FILE_NAME = 'LICENSE';
const REPOSITORY_NOTICES_FILE_NAME = 'THIRD-PARTY-NOTICES';
const UPSTREAM_PROJECT_NAME = 'Vue Vben Admin';
const APPROVED_UPSTREAM_LICENSE_SHA256 =
  '26bd1c47f2d85139581c82c7b0197785322a11217c762d65f10c04f1567450ee';
const THIRD_PARTY_LICENSES_FILE_NAME = 'THIRD_PARTY_LICENSES.txt';
const THIRD_PARTY_LICENSES_URL = '/THIRD_PARTY_LICENSES.txt';
const LICENSE_FILE_RE =
  /^lic(?:ens|enc)e(?:[._-](?:mit|cc0|bsd(?:-[23]-clause)?|apache(?:-?2(?:\.0)?)?))?(?:\.(?:md|txt|rst))?$/i;
const NOTICE_FILE_RE = /^notice(?:\.(?:md|txt|rst))?$/i;
const SECTION_DIVIDER = '='.repeat(80);
const PACKAGE_DIVIDER = '-'.repeat(80);
const UPSTREAM_SECTION_HEADING_RE = /^##\s+(?:\d+\.\s*)?Vue Vben Admin\s*$/gm;
const NEXT_SECTION_HEADING_RE = /^##\s+/m;
const FENCED_BLOCK_RE = /^[ \t]*```[^\n]*\n([\s\S]*?)^[ \t]*```[ \t]*$/gm;

interface PackageTextFile {
  content: string;
  name: string;
}

interface ThirdPartyPackageEntry {
  license: string;
  licenseFiles: PackageTextFile[];
  name: string;
  noticeFiles: PackageTextFile[];
  version: string;
}

interface ParsedPackageManifest {
  name: string;
  pkgJson: Record<string, unknown>;
  pkgJsonPath: string;
  version: string;
}

function compareCodePoints(a: string, b: string): number {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

function formatErrorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message;
  }
  return String(error);
}

const UTF8_BOM = String.fromCodePoint(65_279);

function normalizeText(text: string): string {
  const withoutBom = text.startsWith(UTF8_BOM) ? text.slice(1) : text;
  return withoutBom.replaceAll(/\r\n?/g, '\n').trim();
}

function formatLicenseField(
  rawLicense: unknown,
  rawLicenses: unknown,
  pkgLabel: string,
  pkgJsonPath: string,
): string {
  if (rawLicense !== undefined) {
    if (typeof rawLicense === 'string') {
      const trimmed = rawLicense.trim();
      if (trimmed.length > 0) {
        return trimmed;
      }
      if (rawLicenses === undefined) {
        throw new Error(
          `第三方依赖元数据缺少有效的 license 字段（包：${pkgLabel}，阶段：metadata，文件：${pkgJsonPath}）`,
        );
      }
    } else if (
      rawLicense &&
      typeof rawLicense === 'object' &&
      'type' in rawLicense &&
      typeof rawLicense.type === 'string' &&
      rawLicense.type.trim().length > 0
    ) {
      return rawLicense.type.trim();
    } else {
      throw new Error(
        `第三方依赖元数据 license 字段格式无效（包：${pkgLabel}，阶段：metadata，文件：${pkgJsonPath}）`,
      );
    }
  }
  if (rawLicenses !== undefined) {
    if (!Array.isArray(rawLicenses)) {
      throw new TypeError(
        `第三方依赖元数据 licenses 字段格式无效（包：${pkgLabel}，阶段：metadata，文件：${pkgJsonPath}）`,
      );
    }
    const types = rawLicenses
      .map((item: unknown) => {
        if (typeof item === 'string') return item.trim();
        if (
          item &&
          typeof item === 'object' &&
          'type' in item &&
          typeof item.type === 'string'
        ) {
          return item.type.trim();
        }
        throw new Error(
          `第三方依赖元数据 licenses 项格式无效（包：${pkgLabel}，阶段：metadata，文件：${pkgJsonPath}）`,
        );
      })
      .filter((item) => item.length > 0);
    if (types.length > 0) {
      return types.join(', ');
    }
  }
  throw new Error(
    `第三方依赖元数据缺少有效的 license 字段（包：${pkgLabel}，阶段：metadata，文件：${pkgJsonPath}）`,
  );
}

function resolveRepositoryRoot(root: string): string {
  const monorepoRoot = findMonorepoRoot(root);
  if (!monorepoRoot) {
    throw new Error(
      `未找到前端工作区根目录（缺少 pnpm-lock.yaml），无法定位仓库根目录 ${REPOSITORY_NOTICES_FILE_NAME} 与 ${REPOSITORY_LICENSE_FILE_NAME}（起始目录：${root}）`,
    );
  }
  return dirname(monorepoRoot);
}

async function readRegularRepositoryFile(
  repoRoot: string,
  fileName: string,
  stage: string,
): Promise<{ content: string; filePath: string }> {
  const filePath = join(repoRoot, fileName);
  let entryStat;
  try {
    entryStat = await lstat(filePath);
  } catch (error) {
    throw new Error(
      `未找到仓库根目录必需文件 ${filePath}（阶段：${stage}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }
  if (entryStat.isSymbolicLink() || !entryStat.isFile()) {
    throw new Error(
      `仓库根目录必需文件 ${filePath} 必须为普通文件且不能是符号链接（阶段：${stage}）`,
    );
  }
  let canonicalPath: string;
  try {
    canonicalPath = await realpath(filePath);
  } catch (error) {
    throw new Error(
      `解析仓库根目录必需文件真实路径失败（阶段：${stage}，文件：${filePath}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }
  if (basename(canonicalPath) !== fileName) {
    throw new Error(
      `仓库根目录必需文件真实文件名不匹配（阶段：${stage}，期望：${fileName}，实际：${canonicalPath}）`,
    );
  }
  let raw: string;
  try {
    raw = await readFile(filePath, 'utf8');
  } catch (error) {
    throw new Error(
      `读取仓库根目录必需文件失败（阶段：readFile，文件：${filePath}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }
  if (normalizeText(raw).length === 0) {
    throw new Error(
      `仓库根目录必需文件内容为空（阶段：${stage}，文件：${filePath}）`,
    );
  }
  return { content: raw, filePath };
}

function verifyOwnPackageLicense(
  rawLicense: unknown,
  pkgLabel: string,
  pkgJsonPath: string,
): void {
  if (typeof rawLicense !== 'string') {
    throw new Error(
      `自有包缺少有效的 license 字段（包：${pkgLabel}，阶段：own-license，文件：${pkgJsonPath}）`,
    );
  }
  if (rawLicense !== 'MIT') {
    throw new Error(
      `自有包 license 必须为 MIT（包：${pkgLabel}，阶段：own-license，实际：${rawLicense}，文件：${pkgJsonPath}）`,
    );
  }
}

function extractUpstreamLicenseText(
  noticesRaw: string,
  noticesPath: string,
): string {
  const normalized = normalizeText(noticesRaw);
  const headingMatches = [...normalized.matchAll(UPSTREAM_SECTION_HEADING_RE)];
  if (headingMatches.length === 0) {
    throw new Error(
      `在 ${noticesPath} 中未找到上游项目 "${UPSTREAM_PROJECT_NAME}" 的许可小节`,
    );
  }
  if (headingMatches.length > 1) {
    throw new Error(
      `在 ${noticesPath} 中找到多个 "${UPSTREAM_PROJECT_NAME}" 许可小节，无法唯一确定上游许可原文`,
    );
  }

  const headingMatch = headingMatches[0];
  if (!headingMatch || headingMatch.index === undefined) {
    throw new Error(
      `在 ${noticesPath} 中定位 "${UPSTREAM_PROJECT_NAME}" 许可小节失败`,
    );
  }
  const sectionStart = headingMatch.index + headingMatch[0].length;
  const rest = normalized.slice(sectionStart);
  const nextHeading = NEXT_SECTION_HEADING_RE.exec(rest);
  const sectionBody = nextHeading ? rest.slice(0, nextHeading.index) : rest;

  const blocks = [...sectionBody.matchAll(FENCED_BLOCK_RE)];
  if (blocks.length !== 1) {
    throw new Error(
      `在 ${noticesPath} 的 "${UPSTREAM_PROJECT_NAME}" 小节中未找到唯一的上游许可原文代码块`,
    );
  }
  const firstBlock = blocks[0];
  const rawBlockContent = firstBlock ? firstBlock[1] : undefined;
  if (typeof rawBlockContent !== 'string') {
    throw new TypeError(
      `在 ${noticesPath} 的 "${UPSTREAM_PROJECT_NAME}" 小节中读取许可原文代码块失败`,
    );
  }

  const licenseText = rawBlockContent.trim();
  const actualSha256 = createHash('sha256')
    .update(`${licenseText}\n`, 'utf8')
    .digest('hex');
  if (
    licenseText.length === 0 ||
    actualSha256 !== APPROVED_UPSTREAM_LICENSE_SHA256
  ) {
    throw new Error(
      `在 ${noticesPath} 的 "${UPSTREAM_PROJECT_NAME}" 小节中提取的许可正文与已核准的 Vue Vben Admin MIT 全文不一致（阶段：upstream-license，摘要：${actualSha256}）`,
    );
  }

  return licenseText;
}

async function readUpstreamLicenseText(repoRoot: string): Promise<string> {
  const { content, filePath } = await readRegularRepositoryFile(
    repoRoot,
    REPOSITORY_NOTICES_FILE_NAME,
    'upstream-license',
  );
  return extractUpstreamLicenseText(content, filePath);
}

function extractPackageRootFromPath(filePath: string): string | undefined {
  const posixPath = filePath.replaceAll('\\', '/');
  const marker = '/node_modules/';
  const lastIndex = posixPath.lastIndexOf(marker);
  if (lastIndex === -1) {
    return undefined;
  }

  const prefix = posixPath.slice(0, lastIndex + marker.length);
  const rest = posixPath
    .slice(lastIndex + marker.length)
    .split('/')
    .filter((segment) => segment.length > 0);
  const first = rest[0];
  if (!first || first.startsWith('.')) {
    return undefined;
  }
  if (first.startsWith('@')) {
    const second = rest[1];
    if (!second) {
      return undefined;
    }
    return normalize(`${prefix}${first}/${second}`);
  }
  return normalize(`${prefix}${first}`);
}

function extractCandidatePackageRoot(rawModuleId: string): string | undefined {
  if (!rawModuleId || rawModuleId.startsWith('\0')) {
    return undefined;
  }
  const withoutQuery = rawModuleId.split(/[?#]/, 1)[0];
  if (!withoutQuery) {
    return undefined;
  }

  let filePath = withoutQuery;
  if (filePath.startsWith('file://')) {
    try {
      filePath = fileURLToPath(filePath);
    } catch (error) {
      throw new Error(
        `解析第三方依赖模块路径失败（阶段：fileURLToPath，无效的 file URL：${rawModuleId}）：${formatErrorMessage(error)}`,
        { cause: error },
      );
    }
  }

  return extractPackageRootFromPath(normalize(filePath));
}

async function readPackageManifest(
  pkgRoot: string,
): Promise<ParsedPackageManifest> {
  const pkgJsonPath = join(pkgRoot, 'package.json');
  let rawPkgJson: string;
  try {
    rawPkgJson = await readFile(pkgJsonPath, 'utf8');
  } catch (error) {
    throw new Error(
      `读取第三方依赖元数据失败（阶段：readFile，文件：${pkgJsonPath}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }

  let parsed: unknown;
  try {
    parsed = JSON.parse(rawPkgJson);
  } catch (error) {
    throw new Error(
      `解析第三方依赖元数据失败（阶段：JSON.parse，文件：${pkgJsonPath}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }

  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    throw new Error(
      `第三方依赖元数据格式无效，根节点必须为 JSON 对象（阶段：metadata，文件：${pkgJsonPath}）`,
    );
  }

  const pkgJson = parsed as Record<string, unknown>;
  const name = typeof pkgJson.name === 'string' ? pkgJson.name.trim() : '';
  if (!name) {
    throw new Error(
      `第三方依赖元数据缺少有效的 name 字段（阶段：metadata，文件：${pkgJsonPath}）`,
    );
  }
  if (
    typeof pkgJson.version !== 'string' ||
    pkgJson.version.trim().length === 0
  ) {
    throw new Error(
      `第三方依赖元数据缺少有效的 version 字段（包：${name}，阶段：metadata，文件：${pkgJsonPath}）`,
    );
  }
  const version = pkgJson.version.trim();

  return { name, pkgJson, pkgJsonPath, version };
}

async function resolveRealPackageRoot(
  candidateRoot: string,
): Promise<string | undefined> {
  let realPkgRoot: string;
  try {
    realPkgRoot = await realpath(candidateRoot);
  } catch (error) {
    throw new Error(
      `定位第三方依赖真实目录失败（阶段：realpath，路径：${candidateRoot}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }

  // 解析真实路径后不再位于 node_modules 内，说明是 workspace 自有包软链，须核实其 MIT 许可
  if (!extractPackageRootFromPath(`${realPkgRoot}/package.json`)) {
    const manifest = await readPackageManifest(realPkgRoot);
    verifyOwnPackageLicense(
      manifest.pkgJson.license,
      `${manifest.name}@${manifest.version}`,
      manifest.pkgJsonPath,
    );
    return undefined;
  }

  return realPkgRoot;
}

async function readPackageLicenseFiles(
  pkgRoot: string,
  pkgLabel: string,
  license: string,
): Promise<{
  licenseFiles: PackageTextFile[];
  noticeFiles: PackageTextFile[];
}> {
  let entries;
  try {
    entries = await readdir(pkgRoot, { withFileTypes: true });
  } catch (error) {
    throw new Error(
      `读取第三方依赖目录失败（包：${pkgLabel}，阶段：readdir，路径：${pkgRoot}）：${formatErrorMessage(error)}`,
      { cause: error },
    );
  }
  const licenseNames: string[] = [];
  const noticeNames: string[] = [];

  const reuse = entries.find((entry) => entry.name === 'LICENSES');
  if (reuse) {
    if (!reuse.isDirectory()) {
      throw new Error(
        `第三方依赖 LICENSES 必须是目录（包：${pkgLabel}，阶段：file-type）`,
      );
    }
    const files = await readdir(join(pkgRoot, reuse.name), {
      withFileTypes: true,
    });
    entries.push(...files.filter((file) => file.name === `${license}.txt`));
  }

  for (const entry of entries) {
    const isReuse = entry.parentPath !== pkgRoot;
    const isNotice = NOTICE_FILE_RE.test(entry.name);
    if (!isReuse && !isNotice && !LICENSE_FILE_RE.test(entry.name)) {
      continue;
    }
    const name = isReuse ? `LICENSES/${entry.name}` : entry.name;

    let isRegularFile = entry.isFile();
    if (!isRegularFile && entry.isSymbolicLink()) {
      const linkPath = join(pkgRoot, name);
      try {
        const entryStat = await stat(linkPath);
        isRegularFile =
          entryStat.isFile() &&
          dirname(await realpath(linkPath)) === entry.parentPath;
      } catch (error) {
        throw new Error(
          `检查第三方依赖许可文件符号链接失败（包：${pkgLabel}，阶段：stat，文件：${linkPath}）：${formatErrorMessage(error)}`,
          { cause: error },
        );
      }
    }
    if (!isRegularFile) {
      throw new Error(
        `第三方依赖许可或 NOTICE 候选项不是普通文件（包：${pkgLabel}，阶段：file-type，文件：${join(pkgRoot, name)}）`,
      );
    }

    if (isNotice) {
      noticeNames.push(name);
    } else {
      licenseNames.push(name);
    }
  }

  const sortFileNames = (a: string, b: string) => {
    const lowerCmp = compareCodePoints(a.toLowerCase(), b.toLowerCase());
    return lowerCmp === 0 ? compareCodePoints(a, b) : lowerCmp;
  };

  const sortedLicenseNames = licenseNames.toSorted(sortFileNames);
  const sortedNoticeNames = noticeNames.toSorted(sortFileNames);

  const readTexts = async (names: string[]): Promise<PackageTextFile[]> => {
    const files: PackageTextFile[] = [];
    for (const name of names) {
      const filePath = join(pkgRoot, name);
      let raw: string;
      try {
        raw = await readFile(filePath, 'utf8');
      } catch (error) {
        throw new Error(
          `读取第三方依赖许可正文失败（包：${pkgLabel}，阶段：readFile，文件：${filePath}）：${formatErrorMessage(error)}`,
          { cause: error },
        );
      }
      const content = normalizeText(raw);
      if (content.length === 0) {
        throw new Error(
          `第三方依赖许可正文文件为空（包：${pkgLabel}，阶段：license-text，文件：${filePath}）`,
        );
      }
      files.push({ content, name });
    }
    return files;
  };

  const licenseFiles = await readTexts(sortedLicenseNames);
  const noticeFiles = await readTexts(sortedNoticeNames);
  const approved = APPROVED_LICENSES.get(`${pkgLabel} | ${license}`);
  if (
    licenseFiles.length !== 1 ||
    licenseFiles.some(
      ({ content }) =>
        createHash('sha256').update(content).digest('hex') !== approved,
    )
  ) {
    throw new Error(
      `第三方依赖缺少核准的许可正文（包：${pkgLabel}，许可：${license}，阶段：license-text，目录：${pkgRoot}）`,
    );
  }

  return {
    licenseFiles,
    noticeFiles,
  };
}

async function readThirdPartyPackage(
  pkgRoot: string,
): Promise<ThirdPartyPackageEntry> {
  const { name, pkgJson, pkgJsonPath, version } =
    await readPackageManifest(pkgRoot);
  const pkgLabel = `${name}@${version}`;
  const license = formatLicenseField(
    pkgJson.license,
    pkgJson.licenses,
    pkgLabel,
    pkgJsonPath,
  );
  const { licenseFiles, noticeFiles } = await readPackageLicenseFiles(
    pkgRoot,
    pkgLabel,
    license,
  );

  return {
    license,
    licenseFiles,
    name,
    noticeFiles,
    version,
  };
}

function collectModuleIdsFromBundle(bundle: Record<string, unknown>): string[] {
  const ids = new Set<string>();

  for (const item of Object.values(bundle)) {
    if (!item || typeof item !== 'object') {
      continue;
    }
    const entry = item as Record<string, unknown>;
    if (entry.type === 'chunk') {
      if (Array.isArray(entry.moduleIds)) {
        for (const id of entry.moduleIds) {
          if (typeof id === 'string') {
            ids.add(id);
          }
        }
      }
      if (entry.modules && typeof entry.modules === 'object') {
        for (const id of Object.keys(entry.modules)) {
          ids.add(id);
        }
      }
    } else if (entry.type === 'asset') {
      if (Array.isArray(entry.originalFileNames)) {
        for (const id of entry.originalFileNames) {
          if (typeof id === 'string') {
            ids.add(id);
          }
        }
      }
      if (
        typeof entry.originalFileName === 'string' &&
        entry.originalFileName.length > 0
      ) {
        ids.add(entry.originalFileName);
      }
    }
  }

  return [...ids];
}

async function collectThirdPartyPackages(
  bundle: Record<string, unknown>,
): Promise<ThirdPartyPackageEntry[]> {
  const moduleIds = collectModuleIdsFromBundle(bundle);
  const candidatePkgRoots = new Set<string>();

  for (const moduleId of moduleIds) {
    const candidateRoot = extractCandidatePackageRoot(moduleId);
    if (candidateRoot) {
      candidatePkgRoots.add(candidateRoot);
    }
  }

  const pkgRoots = new Set<string>();
  for (const candidateRoot of candidatePkgRoots) {
    const realPkgRoot = await resolveRealPackageRoot(candidateRoot);
    if (realPkgRoot) {
      pkgRoots.add(realPkgRoot);
    }
  }

  const deduped = new Map<string, ThirdPartyPackageEntry>();
  for (const pkgRoot of pkgRoots) {
    const pkg = await readThirdPartyPackage(pkgRoot);
    const key = `${pkg.name}@${pkg.version}`;
    if (!deduped.has(key)) {
      deduped.set(key, pkg);
    }
  }

  return [...deduped.values()].toSorted((a, b) => {
    const nameCmp = compareCodePoints(a.name, b.name);
    return nameCmp === 0 ? compareCodePoints(a.version, b.version) : nameCmp;
  });
}

function formatPackageEntry(
  pkg: ThirdPartyPackageEntry,
  upstreamLicenseText: string,
): string {
  const lines = [
    PACKAGE_DIVIDER,
    `Package: ${pkg.name}`,
    `Version: ${pkg.version}`,
    `License: ${pkg.license}`,
    PACKAGE_DIVIDER,
    '',
  ];

  const includeFileHeader =
    pkg.licenseFiles.length > 1 || pkg.noticeFiles.length > 0;
  for (const file of pkg.licenseFiles) {
    if (includeFileHeader) {
      lines.push(`--- ${file.name} ---`, '');
    }
    lines.push(file.content, '');
  }

  // 该版本的 LICENSE.md 保留了版权和标准 MIT 链接，授权段取自已核准的 MIT 全文。
  if (pkg.name === 'dijkstrajs' && pkg.version === '1.0.3') {
    const start = upstreamLicenseText.indexOf('Permission is hereby granted');
    lines.push(
      '--- MIT license terms ---',
      '',
      upstreamLicenseText.slice(start),
      '',
    );
  }

  for (const notice of pkg.noticeFiles) {
    lines.push(`--- ${notice.name} ---`, '', notice.content, '');
  }

  return lines.join('\n').trimEnd();
}

function buildThirdPartyLicensesText(params: {
  appName: string;
  appVersion: string;
  packages: ThirdPartyPackageEntry[];
  upstreamLicenseText: string;
}): string {
  const { appName, appVersion, packages, upstreamLicenseText } = params;
  const sections = [
    [
      'Third-Party Licenses / 第三方开源软件许可声明',
      '',
      '本项目（dushan-ai-native）自有部分版权归渡山（DuShan）所有，采用 MIT 许可证，完整条款见同目录 LICENSE（与仓库根目录 LICENSE 一致）。',
      '本文件随前端构建产物分发，汇总本项目前端基于的上游项目及实际打包进前端产物的第三方 npm 依赖的版权声明与许可证全文，各第三方组件均继续遵循其各自原许可证。',
      `应用名称：${appName}`,
      `应用版本：${appVersion}`,
    ].join('\n'),
    [
      SECTION_DIVIDER,
      `Upstream Project: ${UPSTREAM_PROJECT_NAME}`,
      `License: MIT (see repository root ${REPOSITORY_NOTICES_FILE_NAME})`,
      SECTION_DIVIDER,
      '',
      upstreamLicenseText,
    ].join('\n'),
    [
      SECTION_DIVIDER,
      `Bundled Third-Party npm Packages (${packages.length})`,
      SECTION_DIVIDER,
    ].join('\n'),
    ...packages.map((pkg) => formatPackageEntry(pkg, upstreamLicenseText)),
  ];

  return `${sections.join('\n\n')}\n`;
}

/**
 * 用于注入版权信息并生成第三方许可声明文件
 * @returns
 */
async function viteLicensePlugin(
  root = process.cwd(),
): Promise<PluginOption | undefined> {
  const pkg = await readPackageJSON(root);
  const name = typeof pkg.name === 'string' ? pkg.name.trim() : '';
  const version = typeof pkg.version === 'string' ? pkg.version.trim() : '';
  if (!name || !version) {
    throw new Error(
      `应用 package.json 缺少有效的 name 或 version 字段（目录：${root}）`,
    );
  }
  const description =
    typeof pkg.description === 'string' ? pkg.description.trim() : '';
  const homepage = typeof pkg.homepage === 'string' ? pkg.homepage.trim() : '';

  return {
    apply: 'build',
    enforce: 'post',
    generateBundle: {
      async handler(_options, bundle) {
        const repoRoot = resolveRepositoryRoot(root);
        const { content: repositoryLicenseText } =
          await readRegularRepositoryFile(
            repoRoot,
            REPOSITORY_LICENSE_FILE_NAME,
            'repository-license',
          );
        verifyOwnPackageLicense(
          pkg.license,
          `${name}@${version}`,
          join(root, 'package.json'),
        );
        const upstreamLicenseText = await readUpstreamLicenseText(repoRoot);
        const packages = await collectThirdPartyPackages(
          bundle as Record<string, unknown>,
        );
        const thirdPartyLicensesText = buildThirdPartyLicensesText({
          appName: name,
          appVersion: version,
          packages,
          upstreamLicenseText,
        });

        const date = dateUtil().format('YYYY-MM-DD');
        const headerLines = [
          '/*!',
          `  * dushan-ai-native (${name})`,
          `  * Version: ${version}`,
          '  * Copyright (c) 2026 渡山 (DuShan)',
          `  * License: MIT (see /${REPOSITORY_LICENSE_FILE_NAME})`,
          `  * Based on Vue Vben Admin (MIT) — see ${THIRD_PARTY_LICENSES_URL}`,
          `  * Third-Party Licenses: ${THIRD_PARTY_LICENSES_URL}`,
        ];
        if (description.length > 0) {
          headerLines.push(`  * Description: ${description}`);
        }
        headerLines.push(`  * Date Created: ${date}`);
        if (homepage.length > 0) {
          headerLines.push(`  * Homepage: ${homepage}`);
        }
        headerLines.push('*/');
        const copyrightText = headerLines.join('\n');

        for (const [, fileContent] of Object.entries(bundle)) {
          if (fileContent.type === 'chunk' && fileContent.isEntry) {
            const content = fileContent.code;
            fileContent.code = `${copyrightText}${EOL}${content}`;
          }
        }

        this.emitFile({
          fileName: REPOSITORY_LICENSE_FILE_NAME,
          source: repositoryLicenseText,
          type: 'asset',
        });
        this.emitFile({
          fileName: THIRD_PARTY_LICENSES_FILE_NAME,
          source: thirdPartyLicensesText,
          type: 'asset',
        });
      },
      order: 'post',
    },
    name: 'vite:license',
  };
}

export { viteLicensePlugin };
