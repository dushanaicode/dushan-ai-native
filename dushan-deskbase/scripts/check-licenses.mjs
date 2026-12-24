import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { lstatSync, realpathSync } from "node:fs";
import {
  mkdir,
  readdir,
  readFile,
  realpath,
  stat,
  writeFile,
} from "node:fs/promises";
import {
  basename,
  dirname,
  isAbsolute,
  join,
  relative,
  resolve,
  sep,
} from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { promisify } from "node:util";

import approved from "./approved-licenses.json" with { type: "json" };

const repositoryRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const execute = promisify(execFile);
const cratesIoSource = "registry+https://github.com/rust-lang/crates.io-index";
const LICENSE_FILE_PATTERN =
  /^LICEN[SC]E(?:[._-](?:MIT|APACHE(?:-?2(?:\.0)?)?|BSD(?:-[23]-Clause)?|0BSD|BOOST|ISC|ZLIB|UNICODE))?(?:\.(?:md|txt|rst))?$/i;
const COPYING_FILE_PATTERN = /^(?:COPYING|UNLICENSE)(?:\.(?:md|txt|rst))?$/i;
const NOTICE_FILE_PATTERN = /^NOTICE(?:\.(?:md|txt|rst))?$/i;
// 包内附带的元数据与其他组件的声明一同分发，不替代包本身的许可。
const SUPPLEMENT_FILE_PATTERN = /^LICENSE(?:\.spdx|-THIRD-PARTY)$/i;

// THIRD_PARTY_NOTICES.md 中核准的补录小节，摘要包含标题、来源及完整正文。
const APPROVED_SECTIONS = new Map([
  [
    "a9317d4bc186386038edde7e77bf15b2670d34dc9f5cc45592d12696138a5874",
    ["npm: react-remove-scroll-bar@2.3.8 | MIT"],
  ],
  [
    "601762411be1f77bc32ac5a536bf285be860518a0ea16ae2132d3da753994774",
    ["rust: alloc-stdlib@0.3.0 | BSD-3-Clause"],
  ],
  [
    "70c0030f7ae44fca857a7a483d818e6902bcf91f9b9e743ab579f9a1af0b5e88",
    ["rust: ts-rs@12.0.1 | MIT"],
  ],
  [
    "dade5ca3477a1e70dc298dea6858e29a0acfaadfe5ae796b7c7527141335756f",
    ["rust: webview2-com@0.39.1 | MIT", "rust: webview2-com-sys@0.39.1 | MIT"],
  ],
  [
    "d9f93e85aa1559632d05fa230822db0bebda8bd29734d3634ff204fcc085aa4b",
    [
      "rust: sqlx-core@0.9.0 | MIT OR Apache-2.0",
      "rust: sqlx-mysql@0.9.0 | MIT OR Apache-2.0",
      "rust: sqlx-postgres@0.9.0 | MIT OR Apache-2.0",
      "rust: sqlx-sqlite@0.9.0 | MIT OR Apache-2.0",
    ],
  ],
  [
    "633ef7aa51ea8960197dc901042d1111dc9c1ac60811914bc0aa0916c2cd8f26",
    [
      "npm: @streamdown/cjk@1.0.4 | Apache-2.0",
      "npm: remend@1.4.0 | Apache-2.0",
      "npm: streamdown@2.7.0 | Apache-2.0",
    ],
  ],
]);

// 获准的宽松许可；WITH 组合整体批准，不单独放行任意例外。
export const PERMISSIVE_LICENSES = new Set([
  "MIT",
  "MIT-0",
  "Apache-2.0",
  "Apache-2.0 WITH LLVM-exception",
  "BSD-2-Clause",
  "BSD-3-Clause",
  "ISC",
  "Zlib",
  "Unicode-3.0",
  "Unicode-DFS-2016",
  "CC0-1.0",
  "0BSD",
  "BSL-1.0",
  "Unlicense",
  "CDLA-Permissive-2.0",
]);

// 仅维护者可批准例外。包名与原始许可表达式必须精确匹配。
export const LICENSE_EXCEPTIONS = [
  {
    ecosystem: "rust",
    name: "option-ext",
    license: "MPL-2.0",
    scope: "Windows 运行时依赖",
    reason:
      "tauri → dirs → dirs-sys → option-ext，用于运行时定位系统目录；发行时保留许可并提供同版本源码链接",
  },
  {
    ecosystem: "rust",
    name: "cssparser",
    license: "MPL-2.0",
    scope: "构建期 HTML/CSS 处理",
    reason:
      "tauri-build → tauri-utils → dom_query → cssparser，用于构建时解析 CSS",
  },
  {
    ecosystem: "rust",
    name: "cssparser-macros",
    license: "MPL-2.0",
    scope: "构建期过程宏",
    reason:
      "tauri-build → tauri-utils → dom_query → cssparser → cssparser-macros，用于生成 CSS 解析代码",
  },
  {
    ecosystem: "rust",
    name: "dtoa-short",
    license: "MPL-2.0",
    scope: "构建期数字格式化",
    reason:
      "tauri-build → tauri-utils → dom_query → cssparser → dtoa-short，用于构建时输出 CSS 数值",
  },
  {
    ecosystem: "rust",
    name: "selectors",
    license: "MPL-2.0",
    scope: "构建期 HTML/CSS 处理",
    reason:
      "tauri-build → tauri-utils → dom_query → selectors，用于构建时匹配 CSS 选择器",
  },
];

const REUSE_LICENSE_FILES = new Set(
  [
    ...PERMISSIVE_LICENSES,
    ...LICENSE_EXCEPTIONS.map((entry) => entry.license),
  ].map((license) => `${license}.txt`),
);

// WITH > AND > OR；Cargo 旧式 / 按 OR 处理。先完整解析，不能短路跳过坏分支。
export function parseLicenseExpression(expression) {
  if (typeof expression !== "string" || !expression.trim())
    throw new Error("许可缺失");
  const tokens = expression.match(/[A-Za-z0-9][A-Za-z0-9.+-]*|[()/]|\S/g);
  let index = 0;
  function identifier() {
    const token = tokens[index++];
    if (
      !token ||
      !/^[A-Za-z0-9][A-Za-z0-9.+-]*$/.test(token) ||
      ["AND", "OR", "WITH"].includes(token)
    )
      throw new Error("预期许可或例外标识");
    return token;
  }
  function atom() {
    if (tokens[index] === "(") {
      index++;
      const value = or();
      if (tokens[index++] !== ")") throw new Error("括号未闭合");
      return value;
    }
    let id = identifier();
    if (tokens[index] === "WITH") {
      index++;
      id += ` WITH ${identifier()}`;
    }
    return { type: "license", id };
  }
  function and() {
    let value = atom();
    while (tokens[index] === "AND") {
      index++;
      value = { type: "and", left: value, right: atom() };
    }
    return value;
  }
  function or() {
    let value = and();
    while (tokens[index] === "OR" || tokens[index] === "/") {
      index++;
      value = { type: "or", left: value, right: and() };
    }
    return value;
  }
  const parsed = or();
  if (index !== tokens.length) throw new Error("表达式存在多余内容");
  return parsed;
}

function permits(node) {
  if (node.type === "license") return PERMISSIVE_LICENSES.has(node.id);
  if (node.type === "and") return permits(node.left) && permits(node.right);
  return permits(node.left) || permits(node.right);
}

export function isPermissiveLicense(expression) {
  return permits(parseLicenseExpression(expression));
}

function requireData(condition, message) {
  if (!condition) throw new Error(message);
}

function inside(root, path) {
  const part = relative(root, path);
  return part !== ".." && !part.startsWith(`..${sep}`) && !isAbsolute(part);
}

function packageId(pkg) {
  return `${pkg.name}@${pkg.version}`;
}

function licenseDigest(text) {
  return createHash("sha256")
    .update(text.replaceAll(/\r\n?/g, "\n").trim())
    .digest("hex");
}

// 多文件许可按完整集合核对，单个副本或别的包的正文不能填补缺项。
function matchesApprovedFiles(key, digests) {
  const expected = approved.packages[key];
  if (expected === undefined || expected.length !== digests.length)
    return false;
  digests.sort();
  return expected.every((digest, index) => digest === digests[index]);
}

function checkProjectLicense(label, license, root) {
  if (license !== "MIT") {
    return `${label} 的 license 必须为 MIT`;
  }
  const actualPath = resolve(root, "..", "LICENSE");
  let stats;
  try {
    stats = lstatSync(actualPath);
  } catch (error) {
    return `${label} 的根许可证不存在或不可访问：${actualPath}（${error.message}）`;
  }
  if (stats.isSymbolicLink()) {
    return `${label} 的根许可证不能是符号链接：${actualPath}`;
  }
  if (!stats.isFile()) {
    return `${label} 的根许可证不是普通文件：${actualPath}`;
  }
  if (basename(realpathSync.native(actualPath)) !== "LICENSE") {
    return `${label} 的根许可证的真实文件名不是 LICENSE：${actualPath}`;
  }
  return null;
}

export function checkOwnPackageLicense(manifest, root = repositoryRoot) {
  if (!manifest || typeof manifest !== "object" || Array.isArray(manifest)) {
    return "自有 package.json 元数据缺失或不是对象";
  }
  const pkgName =
    typeof manifest.name === "string" && manifest.name.trim().length > 0
      ? manifest.name.trim()
      : "package.json";
  if (typeof manifest.license !== "string") {
    return `自有包 ${pkgName} 缺少有效的 license 字段`;
  }
  return checkProjectLicense(`自有包 ${pkgName}`, manifest.license, root);
}

export function collectRustPackages(metadata, root = repositoryRoot) {
  if (metadata instanceof Error) throw metadata;
  requireData(
    Array.isArray(metadata?.packages) &&
      Array.isArray(metadata?.resolve?.nodes) &&
      Array.isArray(metadata?.workspace_members),
    "cargo metadata 缺少 packages / resolve.nodes / workspace_members",
  );
  const packages = new Map(metadata.packages.map((pkg) => [pkg.id, pkg]));
  const nodes = new Map(metadata.resolve.nodes.map((node) => [node.id, node]));
  const workspace = new Set(metadata.workspace_members);
  const host = metadata.packages.find(
    (pkg) => pkg.manifest_path === join(root, "src-tauri/Cargo.toml"),
  );
  requireData(
    host && workspace.has(host.id),
    "找不到 src-tauri 宿主 workspace 包",
  );

  function reachable() {
    const found = new Set();
    const pending = [host.id];
    while (pending.length > 0) {
      const id = pending.pop();
      if (found.has(id)) continue;
      const pkg = packages.get(id);
      const node = nodes.get(id);
      requireData(pkg && Array.isArray(node?.deps), `依赖节点缺失：${id}`);
      found.add(id);
      for (const dep of node.deps) {
        requireData(
          Array.isArray(dep.dep_kinds) &&
            dep.dep_kinds.length > 0 &&
            dep.dep_kinds.every((kind) =>
              [null, "build", "dev"].includes(kind.kind),
            ),
          `dep_kinds 无效：${id}`,
        );
        if (dep.dep_kinds.some(({ kind }) => kind === null || kind === "build"))
          pending.push(dep.pkg);
      }
    }
    return found;
  }

  const all = reachable();
  return [...all].map((id) => {
    const pkg = packages.get(id);
    requireData(
      typeof pkg.name === "string" &&
        pkg.name.length > 0 &&
        typeof pkg.version === "string" &&
        pkg.version.length > 0 &&
        typeof pkg.manifest_path === "string" &&
        isAbsolute(pkg.manifest_path) &&
        (pkg.source === null || typeof pkg.source === "string"),
      `包身份或来源无效：${id}`,
    );
    const inWorkspace =
      pkg.source === null &&
      inside(root, pkg.manifest_path) &&
      workspace.has(id);
    const inVendor =
      pkg.source === null && inside(join(root, "vendor"), pkg.manifest_path);
    return {
      ...pkg,
      ecosystem: "rust",
      paths: [dirname(pkg.manifest_path)],
      local: inWorkspace || inVendor,
      workspaceMember: inWorkspace && !inVendor,
    };
  });
}

// pnpm 11 licenses --json: { [license]: [{ name, versions, paths, license }] }。
// versions 与 paths 不作位置配对；生成正文时读取各路径的 package.json 确认版本。
export function collectNpmPackages(npm) {
  if (npm instanceof Error) throw npm;
  requireData(
    npm &&
      typeof npm === "object" &&
      !Array.isArray(npm) &&
      Object.keys(npm).length > 0,
    "pnpm licenses 不是许可分组对象",
  );
  const packages = new Map();
  for (const entries of Object.values(npm)) {
    requireData(
      Array.isArray(entries) && entries.length > 0,
      "pnpm 许可组无效",
    );
    for (const pkg of entries) {
      requireData(
        typeof pkg?.name === "string" &&
          pkg.name.length > 0 &&
          Array.isArray(pkg.versions) &&
          pkg.versions.length > 0 &&
          pkg.versions.every((v) => typeof v === "string" && v.length > 0) &&
          Array.isArray(pkg.paths) &&
          pkg.paths.length > 0 &&
          pkg.paths.every(
            (path) => typeof path === "string" && isAbsolute(path),
          ),
        "pnpm 包的 name / versions / paths 无效",
      );
      for (const version of pkg.versions) {
        const entry = {
          ...pkg,
          version,
          ecosystem: "npm",
          scope: "production",
        };
        const id = packageId(entry);
        requireData(!packages.has(id), `pnpm 包重复：${id}`);
        packages.set(id, entry);
      }
    }
  }
  return [...packages.values()];
}

export function scanLicenses(
  { metadata, npm, vendor, notices, manifest },
  root = repositoryRoot,
  exceptions = LICENSE_EXCEPTIONS,
) {
  const violations = [];
  const vendorKeys = new Map();
  function report(rule, pkg, message) {
    violations.push({ rule, package: pkg, message });
  }
  const ownLicenseError = checkOwnPackageLicense(manifest, root);
  if (ownLicenseError !== null) {
    const ownName =
      manifest &&
      typeof manifest === "object" &&
      typeof manifest.name === "string" &&
      manifest.name.trim().length > 0
        ? manifest.name.trim()
        : "package.json";
    const ownVersion =
      manifest &&
      typeof manifest === "object" &&
      typeof manifest.version === "string" &&
      manifest.version.trim().length > 0
        ? manifest.version.trim()
        : "?";
    report("L1", `${ownName}@${ownVersion}`, ownLicenseError);
  }
  for (const [ecosystem, collect] of [
    ["rust", () => collectRustPackages(metadata, root)],
    ["npm", () => collectNpmPackages(npm)],
  ]) {
    let packages;
    try {
      packages = collect();
    } catch (error) {
      report("L1", `${ecosystem}@?`, `无法解析依赖数据：${error.message}`);
      continue;
    }
    for (const pkg of packages) {
      const id = packageId(pkg);
      if (ecosystem === "rust" && pkg.local && !pkg.workspaceMember) {
        vendorKeys.set(
          dirname(pkg.manifest_path),
          `vendor: ${id} | ${pkg.license}`,
        );
      }
      if (ecosystem === "rust" && !pkg.local && pkg.source !== cratesIoSource)
        report(
          "L3",
          id,
          "来源不是 crates.io registry、本仓 workspace 或 vendor/**",
        );
      if (
        ecosystem === "npm" &&
        (typeof pkg.license !== "string" ||
          !pkg.license.trim() ||
          /^(?:UNLICENSED$|SEE LICENSE IN\b)/i.test(pkg.license.trim()))
      ) {
        report(
          "L4",
          id,
          "无法解析 npm 许可：缺少许可字段或为 UNLICENSED / SEE LICENSE IN",
        );
        continue;
      }
      if (pkg.workspaceMember) {
        const error = checkProjectLicense(
          `自有 crate ${pkg.name}`,
          pkg.license,
          root,
        );
        if (error !== null) report("L1", id, error);
        continue;
      }
      let allowed;
      try {
        allowed = isPermissiveLicense(pkg.license);
      } catch (error) {
        report("L1", id, `无法解析许可：${error.message}`);
        continue;
      }
      const exception = exceptions.some(
        (entry) =>
          entry.ecosystem === ecosystem &&
          entry.name === pkg.name &&
          entry.license === pkg.license,
      );
      if (!allowed && !exception)
        report("L2", id, `许可不在白名单且无例外：${pkg.license}`);
    }
    for (const entry of exceptions.filter((e) => e.ecosystem === ecosystem)) {
      if (!packages.some((pkg) => pkg.name === entry.name))
        report("L5", entry.name, `例外已过期：${entry.name}`);
    }
  }
  for (const { name, files, digests } of vendor) {
    const path = `vendor/${name}`;
    if (!files.some((file) => LICENSE_FILE_PATTERN.test(file)))
      report("L6", path, "缺少许可文件");
    else if (
      !(metadata instanceof Error) &&
      !matchesApprovedFiles(vendorKeys.get(join(root, path)), digests)
    )
      report("L6", path, "缺少核准的许可正文");
    if (!notices.includes(path))
      report("L6", path, "未在 THIRD_PARTY_NOTICES.md 声明");
  }
  return violations.sort((a, b) => {
    for (const key of ["rule", "package", "message"])
      if (a[key] !== b[key]) return a[key] < b[key] ? -1 : 1;
    return 0;
  });
}

function commandFailure(error, command) {
  const output = ["stdout", "stderr"].map(
    (stream) =>
      `${stream}: ${error[stream].slice(0, 400).replace(/\s+/g, " ").trim()}`,
  );
  const hint =
    command === "pnpm" || command === "pnpm.cmd"
      ? "（pnpm 存储与已安装的依赖不一致时会出现 ERR_PNPM_MISSING_PACKAGE_INDEX_FILE：请在安装依赖所用的同一环境与存储下运行）"
      : "";
  return new Error(
    `${error.message.split(/\r?\n/, 1)[0].trim()}；${output.join("；")}${hint}`,
    { cause: error },
  );
}

async function candidateType(entry, label) {
  if (!entry.isSymbolicLink()) return entry;
  const path = join(entry.parentPath, entry.name);
  try {
    return await stat(path);
  } catch (error) {
    throw new Error(
      `候选许可符号链接不可读（包：${label}，阶段：stat，路径：${path}）：${error.message}`,
      { cause: error },
    );
  }
}

async function readCandidateFile(entry, label) {
  const path = join(entry.parentPath, entry.name);
  requireData(
    (await candidateType(entry, label)).isFile() &&
      (!entry.isSymbolicLink() ||
        dirname(await realpath(path)) === entry.parentPath),
    `候选许可文件不是普通文件（包：${label}，阶段：file-type，文件：${path}）`,
  );
  let text;
  try {
    text = await readFile(path, "utf8");
  } catch (error) {
    throw new Error(
      `读取候选许可文件失败（包：${label}，阶段：readFile，文件：${path}）：${error.message}`,
      { cause: error },
    );
  }
  requireData(
    text.trim().length > 0,
    `无法解析 ${label} 的许可正文（阶段：license-text，正文为空，文件：${path}）`,
  );
  return text;
}

async function readVendor(root, name) {
  const entries = await readdir(join(root, "vendor", name), {
    withFileTypes: true,
  });
  const files = [];
  const digests = [];
  for (const entry of entries) {
    if (
      LICENSE_FILE_PATTERN.test(entry.name) ||
      NOTICE_FILE_PATTERN.test(entry.name)
    ) {
      const text = await readCandidateFile(entry, `vendor/${name}`);
      if (LICENSE_FILE_PATTERN.test(entry.name))
        digests.push(licenseDigest(text));
    }
    if (entry.isFile()) files.push(entry.name);
  }
  return { name, files, digests };
}

export async function readLicenseData(root = repositoryRoot, run = execute) {
  async function json(command, args) {
    try {
      // Windows .cmd 经 cmd.exe 执行；仅拼接下面固定的命令与参数。
      const executable = command === "pnpm.cmd" ? "cmd.exe" : command;
      const parameters =
        command === "pnpm.cmd"
          ? ["/d", "/s", "/c", [command, ...args].join(" ")]
          : args;
      const { stdout } = await run(executable, parameters, {
        cwd: root,
        encoding: "utf8",
        maxBuffer: 16 * 1024 * 1024,
        windowsHide: true,
      }).catch((error) => {
        throw commandFailure(error, command);
      });
      return JSON.parse(stdout);
    } catch (error) {
      return error; // 由纯扫描器转成 L1，读取或解析失败绝不视为空依赖。
    }
  }
  const [metadata, npm, vendor, notices, manifest] = await Promise.all([
    json("cargo", [
      "metadata",
      "--format-version",
      "1",
      "--locked",
      "--filter-platform",
      "x86_64-pc-windows-msvc",
    ]),
    json(process.platform === "win32" ? "pnpm.cmd" : "pnpm", [
      "licenses",
      "list",
      "--prod",
      "--json",
    ]),
    readdir(join(root, "vendor"), { withFileTypes: true })
      .catch((error) => {
        if (error.code === "ENOENT") return [];
        throw error;
      })
      .then((entries) =>
        Promise.all(
          entries
            .filter((entry) => entry.isDirectory())
            .map(({ name }) => readVendor(root, name)),
        ),
      ),
    readFile(join(root, "THIRD_PARTY_NOTICES.md"), "utf8"),
    readFile(join(root, "package.json"), "utf8").then(JSON.parse),
  ]);
  return { metadata, npm, vendor, notices, manifest };
}

// metadata 合并不同构建域的 features。发行集合须用 Cargo 的 normal 单元图，
// 否则 tauri-utils 的构建期 dom_query 等会沿 metadata normal 边误入清单。
export async function readReleaseTree(root = repositoryRoot, run = execute) {
  const { stdout } = await run(
    "cargo",
    [
      "tree",
      "--manifest-path",
      "src-tauri/Cargo.toml",
      "--locked",
      "--target",
      "x86_64-pc-windows-msvc",
      "--edges",
      "normal,no-proc-macro",
      "--prefix",
      "none",
      "--format",
      "{p}",
      "--color",
      "never",
    ],
    {
      cwd: root,
      encoding: "utf8",
      maxBuffer: 16 * 1024 * 1024,
      windowsHide: true,
    },
  ).catch((error) => {
    throw commandFailure(error, "cargo");
  });
  return stdout;
}

export function selectReleasePackages(metadata, tree, root = repositoryRoot) {
  requireData(
    typeof tree === "string" && tree.trim().length > 0,
    "normal 依赖树为空",
  );
  const packages = new Map(
    collectRustPackages(metadata, root).map((pkg) => [packageId(pkg), pkg]),
  );
  const selected = new Set();
  for (const line of tree.trim().split(/\r?\n/)) {
    const match = line.match(/^([^ ]+) v([^ ]+)(?: \(.*\))?$/);
    requireData(match, `无法解析 normal 依赖树：${line}`);
    const id = `${match[1]}@${match[2]}`;
    requireData(packages.has(id), `normal 依赖不在 metadata 图中：${id}`);
    selected.add(packages.get(id));
  }
  requireData(
    [...selected][0].manifest_path === join(root, "src-tauri/Cargo.toml"),
    "normal 依赖树未从 src-tauri 宿主开始",
  );
  return [...selected].filter((pkg) => !pkg.local);
}

export async function generateNotices(
  data,
  releaseTree,
  root = repositoryRoot,
) {
  const packages = selectReleasePackages(data.metadata, releaseTree, root);
  const manifests = new Map();
  for (const pkg of collectNpmPackages(data.npm)) {
    const paths = [];
    for (const path of pkg.paths) {
      if (!manifests.has(path))
        manifests.set(
          path,
          JSON.parse(await readFile(join(path, "package.json"), "utf8")),
        );
      const manifest = manifests.get(path);
      requireData(
        manifest.name === pkg.name &&
          pkg.versions.includes(manifest.version) &&
          manifest.license === pkg.license,
        `无法解析 ${packageId(pkg)} 的 package.json 身份或许可声明`,
      );
      if (manifest.version === pkg.version) paths.push(path);
    }
    requireData(paths.length > 0, `无法解析 ${packageId(pkg)} 的源码路径`);
    packages.push({ ...pkg, paths });
  }
  packages.sort((a, b) => {
    const left = `${a.ecosystem}:${packageId(a)}`;
    const right = `${b.ecosystem}:${packageId(b)}`;
    return left < right ? -1 : left > right ? 1 : 0;
  });
  const groups = new Map();
  const missing = [];
  const covered = [];
  const sections = new Set(
    data.notices
      .replaceAll(/\r\n?/g, "\n")
      .split(/(?=^#{1,6} )/m)
      .filter((section) => section.startsWith("### "))
      .map(licenseDigest),
  );
  const supplements = new Map();
  for (const [digest, ids] of APPROVED_SECTIONS) {
    for (const key of ids) supplements.set(key, sections.has(digest));
  }
  function include(text, member) {
    if (!groups.has(text)) groups.set(text, new Set());
    groups.get(text).add(member);
  }
  for (const pkg of packages) {
    const id = packageId(pkg);
    const member = `${pkg.ecosystem}: ${id}`;
    const key = `${member} | ${pkg.license}`;
    const texts = new Set();
    let valid = true;
    for (const packagePath of pkg.paths) {
      const path = await realpath(packagePath);
      const entries = await readdir(path, { withFileTypes: true });
      const reuse = entries.find((entry) => entry.name === "LICENSES");
      if (reuse) {
        requireData(
          (await candidateType(reuse, id)).isDirectory() &&
            !reuse.isSymbolicLink(),
          `候选许可目录类型无效（包：${id}，阶段：file-type，路径：${join(path, reuse.name)}）`,
        );
        entries.push(
          ...(await readdir(join(path, reuse.name), { withFileTypes: true })),
        );
      }
      const digests = [];
      for (const entry of entries.sort((a, b) =>
        a.name < b.name ? -1 : a.name > b.name ? 1 : 0,
      )) {
        const notice =
          NOTICE_FILE_PATTERN.test(entry.name) ||
          SUPPLEMENT_FILE_PATTERN.test(entry.name);
        const license =
          entry.parentPath === path
            ? LICENSE_FILE_PATTERN.test(entry.name) ||
              COPYING_FILE_PATTERN.test(entry.name)
            : REUSE_LICENSE_FILES.has(entry.name) &&
              pkg.license
                .split(/[\s()/]+/)
                .includes(basename(entry.name, ".txt"));
        if (!notice && !license) continue;
        const text = await readCandidateFile(entry, id);
        if (notice) {
          include(text, `${member} （附加声明：${entry.name}）`);
          continue;
        }
        digests.push(licenseDigest(text));
        texts.add(text);
      }
      if (!matchesApprovedFiles(key, digests)) valid = false;
      // 指定组件按核准路径和原文单列，不能用来抵充包自身的许可。
      if (Object.hasOwn(approved.bundled, key)) {
        for (const [name, digest] of Object.entries(approved.bundled[key])) {
          const file = join(path, name);
          let text;
          try {
            requireData(
              (await realpath(file)) === file && (await stat(file)).isFile(),
              "附带许可必须是指定路径的普通文件",
            );
            text = await readFile(file, "utf8");
          } catch (error) {
            throw new Error(
              `读取附带许可失败（包：${id}，阶段：readFile，文件：${name}）`,
              { cause: error },
            );
          }
          requireData(
            licenseDigest(text) === digest,
            `附带许可正文未核准（包：${id}，阶段：license-text，文件：${name}）`,
          );
          include(text, `${member} （附带组件：${name}）`);
        }
      }
    }
    if (!valid || (texts.size === 0 && !supplements.has(key))) {
      missing.push(pkg);
    } else if (supplements.has(key)) {
      // 有些包只带相对路径或授权通知，必须同时验证补录的完整条款。
      if (supplements.get(key)) covered.push(pkg);
      else missing.push(pkg);
    } else {
      for (const text of texts) include(text, member);
    }
  }
  const mpl = packages.filter((pkg) => /\bMPL-2\.0\b/.test(pkg.license));
  const lines = [
    "# 第三方许可清单",
    "",
    "范围：Windows x86_64-pc-windows-msvc 的 Rust normal 依赖（不含 build/dev/过程宏）与 pnpm 生产依赖；本仓 workspace 与 vendor 由仓库声明覆盖。",
    "",
    "## 分发义务摘要",
    "",
    "分发者须保留适用的版权、许可与 NOTICE 声明，随安装包提供本清单和仓库 THIRD_PARTY_NOTICES.md。OR 可选择获准分支，AND 须履行所有分支义务；以下保留源包中的全部许可正文。",
    "",
    "MPL-2.0 包须保留其许可与原声明，并告知接收者对应源码的获取方式。以下 crates.io 链接提供未修改包的同版本源码；若修改 MPL 文件，分发者还须提供对应修改源码。",
    "",
    "| MPL-2.0 包 | 许可 | 对应源码 |",
    "| --- | --- | --- |",
    ...mpl.map(
      (pkg) =>
        `| ${packageId(pkg)} | ${pkg.license} | https://crates.io/crates/${pkg.name}/${pkg.version} |`,
    ),
    ...(mpl.length === 0 ? ["| 无 | — | — |"] : []),
    "",
    "## 缺许可正文",
    "",
    "下列包缺少与版本及许可声明一致的核准正文，分发前须核对上游原文。仅核验包根许可文件、根 LICENSES/ 下的 REUSE 文本和明确补录。NOTICE 与内嵌组件的许可单独收录。",
    "",
    "| 包@版本 | 许可表达式 | 建议 |",
    "| --- | --- | --- |",
    ...missing.map(
      (pkg) =>
        `| ${pkg.ecosystem}: ${packageId(pkg)} | ${pkg.license} | 从上游补 |`,
    ),
    ...(missing.length === 0 ? ["| 无 | — | — |"] : []),
    "",
    "### 由仓库 THIRD_PARTY_NOTICES.md 提供正文的包",
    "",
    "| 包@版本 | 许可表达式 | 正文来源 |",
    "| --- | --- | --- |",
    ...covered.map(
      (pkg) =>
        `| ${pkg.ecosystem}: ${packageId(pkg)} | ${pkg.license} | [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) |`,
    ),
    ...(covered.length === 0 ? ["| 无 | — | — |"] : []),
    "",
    "## 许可正文（相同正文去重）",
  ];
  let number = 0;
  for (const [text, members] of groups) {
    let fence = "```";
    for (const match of text.matchAll(/`+/g))
      if (match[0].length >= fence.length)
        fence = "`".repeat(match[0].length + 1);
    lines.push(
      "",
      `### 正文 ${++number}`,
      "",
      ...[...members].map((member) => `- ${member}`),
      "",
      `${fence}text`,
      text,
      fence,
    );
  }
  return {
    markdown: `${lines.join("\n")}\n`,
    groups: groups.size,
    packages: packages.length,
    mpl,
    missing,
    covered,
  };
}

export async function checkLicenses(noticesPath, root = repositoryRoot) {
  console.log("\n[依赖许可策略]");
  const data = await readLicenseData(root);
  const violations = scanLicenses(data, root);
  for (const rule of ["L1", "L2", "L3", "L4", "L5", "L6"])
    console.log(
      `${rule}: ${violations.filter((item) => item.rule === rule).length}`,
    );
  for (const { rule, package: pkg, message } of violations)
    console.error(`${rule} ${pkg} ${message}`);
  if (violations.length > 0)
    throw new Error(`许可检查失败：${violations.length} 项违规`);
  console.log("L1–L6 许可检查通过");
  if (noticesPath !== undefined) {
    let result;
    try {
      result = await generateNotices(data, await readReleaseTree(root), root);
    } catch (error) {
      console.error(`L1 notices@? 无法解析发行许可数据：${error.message}`);
      throw new Error(`许可清单生成失败：${error.message}`, { cause: error });
    }
    const destination = resolve(noticesPath);
    await mkdir(dirname(destination), { recursive: true });
    await writeFile(destination, result.markdown, "utf8");
    console.log(
      `许可清单：${destination}（${result.packages} 包，${result.groups} 组正文，${result.mpl.length} 个 MPL 包，${result.missing.length} 个缺许可正文，${result.covered.length} 个由仓库声明覆盖）`,
    );
    return result;
  }
}

const help = `用法: node scripts/check-licenses.mjs [--notices <输出路径>]
  不带参数       检查 Windows Rust normal/build 与 npm 生产依赖许可
  --notices      检查通过后用 cargo tree 排除 build/dev/过程宏，生成发行许可清单
  --help         显示此帮助
默认清单路径示例: node scripts/check-licenses.mjs --notices Temp/licenses/THIRD_PARTY_LICENSES.md
先加载项目隔离环境；离线查询由调用环境的 CARGO_NET_OFFLINE 控制。`;

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  try {
    const args = process.argv.slice(2);
    if (args.length === 1 && args[0] === "--help") console.log(help);
    else if (args.length === 0) await checkLicenses();
    else if (args.length === 2 && args[0] === "--notices" && args[1].trim())
      await checkLicenses(args[1]);
    else throw new Error(help);
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
