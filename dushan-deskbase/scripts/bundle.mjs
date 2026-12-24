import { createHash, createPublicKey, randomBytes, verify } from "node:crypto";
import {
  lstat,
  mkdir,
  readdir,
  readFile,
  realpath,
  rename,
  rm,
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
import { pathToFileURL } from "node:url";
import { checkLicenses, checkOwnPackageLicense } from "./check-licenses.mjs";
import { checkRelease } from "./check-release.mjs";
import { root, runBin } from "./common.mjs";
import { productFromCargo } from "./product.mjs";

export const BUNDLE_TARGET = "windows-x86_64-nsis";

const GITHUB_LATEST =
  /^(https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/releases)\/latest\/download\/latest\.json$/;
const ED25519_SPKI_PREFIX = Buffer.from("302a300506032b6570032100", "hex");
const BASE64_PATTERN = /^[A-Za-z0-9+/]+={0,2}$/;
const GENERATED_RESOURCE_PREFIX = "../Temp/release/";
const RESERVED_RELEASE_NAMES = new Set([
  "target",
  "deskbase-installed.marker",
  "third_party_licenses.md",
  "tauri.bundle.json",
]);

const HELP_TEXT = `用法: pnpm bundle [--out <目录>]
  --out <目录>   指定本轮独立输出目录（必须位于 Temp/release/ 下且尚不存在；默认 Temp/release/out）
  --help         显示此帮助`;

export function bundleConfig() {
  return {
    bundle: {
      targets: ["nsis"],
      useLocalToolsDir: true,
      resources: {
        "../Temp/release/deskbase-installed.marker":
          "deskbase-installed.marker",
        "../Temp/release/THIRD_PARTY_LICENSES.md": "THIRD_PARTY_LICENSES.md",
        "../THIRD_PARTY_NOTICES.md": "THIRD_PARTY_NOTICES.md",
        "../../THIRD-PARTY-NOTICES": "THIRD-PARTY-NOTICES",
        "../../LICENSE": "LICENSE",
      },
    },
  };
}

export function installerName(program, version) {
  return `${program}-${version}-x64-setup.exe`;
}

export function tauriInstallerName(productName, version) {
  return `${productName}_${version}_x64-setup.exe`;
}

export function parseBundleArgs(args, rootDir = root) {
  let outDir = null;
  for (let index = 0; index < args.length; index++) {
    const arg = args[index];
    if (arg === "--help" || arg === "-h") {
      if (args.length !== 1) {
        throw new Error(`参数组合无效\n${HELP_TEXT}`);
      }
      return { help: true, outDir: null };
    }
    if (arg === "--out") {
      if (outDir !== null) {
        throw new Error(`重复指定 --out\n${HELP_TEXT}`);
      }
      const next = args[++index];
      if (typeof next !== "string" || next.trim() === "") {
        throw new Error(`--out 需要非空目录路径\n${HELP_TEXT}`);
      }
      outDir = next;
      continue;
    }
    if (arg.startsWith("--out=")) {
      if (outDir !== null) {
        throw new Error(`重复指定 --out\n${HELP_TEXT}`);
      }
      const value = arg.slice("--out=".length);
      if (value.trim() === "") {
        throw new Error(`--out 需要非空目录路径\n${HELP_TEXT}`);
      }
      outDir = value;
      continue;
    }
    throw new Error(`不支持的参数：${arg}\n${HELP_TEXT}`);
  }
  return {
    help: false,
    outDir: outDir === null ? join(rootDir, "Temp/release/out") : outDir,
  };
}

export function validateProductServer(config) {
  const module = config.match(
    /^[ \t]*\[modules\.server\][ \t]*(?:#.*)?$([\s\S]*?)(?=^[ \t]*\[|(?![\s\S]))/m,
  );
  if (module) {
    const enabled = module[1].match(
      /^[ \t]*enabled[ \t]*=[ \t]*(true|false)[ \t]*(?:#.*)?$/m,
    );
    if (!enabled)
      throw new Error("无法解析 config.toml 的 modules.server.enabled");
    if (enabled[1] === "false") return;
  }
  const section = config.match(
    /^[ \t]*\[server\][ \t]*(?:#.*)?$([\s\S]*?)(?=^[ \t]*\[|(?![\s\S]))/m,
  );
  const address = section?.[1].match(
    /^[ \t]*url[ \t]*=[ \t]*(["'])([^"'\r\n]+)\1[ \t]*(?:#.*)?$/m,
  )?.[2];
  if (!address || !URL.canParse(address)) {
    throw new Error("请在 config.toml 里配置有效的 server.url 再打包。");
  }
  const { hostname, protocol } = new URL(address);
  if (
    hostname === "localhost" ||
    hostname === "localhost." ||
    hostname === "[::1]" ||
    /^127\.\d+\.\d+\.\d+$/.test(hostname)
  ) {
    throw new Error(
      "config.toml 里的 server.url 还是本机地址，会员装上后连不到你的服务器。请改成正式地址再打包；只在本机试用就运行 pnpm build。",
    );
  }
  if (protocol !== "https:")
    throw new Error("config.toml 的 server.url 必须用 https。");
}

export function validateBundleTarget(release) {
  if (release === null) return null;
  if (typeof release !== "object" || Array.isArray(release)) {
    throw new Error("发行配置必须为对象或 null");
  }
  if (release.target !== BUNDLE_TARGET) {
    throw new Error(
      `Windows x64 NSIS 打包入口仅支持发行目标 ${BUNDLE_TARGET}，当前为 ${String(release.target)}`,
    );
  }
  if (
    !Array.isArray(release.endpoints) ||
    !Array.isArray(release.downloadHosts)
  ) {
    throw new Error("发行配置缺少 endpoints 或 downloadHosts");
  }
  let base = null;
  for (let index = 0; index < release.endpoints.length; index++) {
    const endpoint = release.endpoints[index];
    if (typeof endpoint !== "string") {
      throw new Error(
        `发行配置 endpoints[${index}] 必须为字符串，当前类型为 ${endpoint === null ? "null" : typeof endpoint}`,
      );
    }
    if (base === null) {
      const matched = GITHUB_LATEST.exec(endpoint);
      if (matched !== null) {
        base = matched[1];
      }
    }
  }
  if (base === null) {
    throw new Error(
      "发行端点不是 GitHub Releases 的 latest/download/latest.json",
    );
  }
  const host = new URL(base).host;
  if (!release.downloadHosts.includes(host)) {
    throw new Error(`安装包地址的主机不在 downloadHosts：${base}`);
  }
  return { base, target: BUNDLE_TARGET };
}

/**
 * 按 GitHub Releases 的地址约定生成更新清单：端点是
 * `…/releases/latest/download/latest.json`，安装包在 `…/releases/download/v<版本>/`。
 * 换用其他发行源时改这里。
 */
export function updateManifest({ release, version, name, signature, date }) {
  const validated = validateBundleTarget(release);
  if (validated === null) {
    throw new Error("未启用自动更新，不能生成更新清单");
  }
  if (
    typeof version !== "string" ||
    version.trim() === "" ||
    version !== version.trim()
  ) {
    throw new Error(`发行版本无效：${String(version)}`);
  }
  if (typeof name !== "string" || !/^[^/\\]+-x64-setup\.exe$/.test(name)) {
    throw new Error(
      `安装包文件名不是 Windows x64 NSIS 安装包：${String(name)}`,
    );
  }
  if (typeof signature !== "string" || signature.trim() === "") {
    throw new Error("安装包签名不能为空");
  }
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) {
    throw new Error("发行时间戳无效");
  }
  const url = `${validated.base}/download/v${version}/${name}`;
  if (!release.downloadHosts.includes(new URL(url).host)) {
    throw new Error(`安装包地址的主机不在 downloadHosts：${url}`);
  }
  return {
    version,
    notes: `${validated.base}/tag/v${version}`,
    pub_date: date.toISOString(),
    platforms: { [BUNDLE_TARGET]: { signature: signature.trim(), url } },
  };
}

function decodeBase64Strict(value, label) {
  if (typeof value !== "string") {
    throw new Error(`${label}必须为字符串`);
  }
  const trimmed = value.trim();
  if (
    trimmed.length === 0 ||
    trimmed.length % 4 !== 0 ||
    !BASE64_PATTERN.test(trimmed)
  ) {
    throw new Error(`${label}不是有效的 Base64`);
  }
  return Buffer.from(trimmed, "base64");
}

const UTF8_DECODER = new TextDecoder("utf-8", { fatal: true });

function decodeUtf8Strict(buffer, label) {
  try {
    return UTF8_DECODER.decode(buffer);
  } catch {
    throw new Error(`${label}不是有效的 UTF-8 文本`);
  }
}

export function verifyInstallerSignature({ data, signature, pubkey, version }) {
  if (!Buffer.isBuffer(data) || data.length === 0) {
    throw new Error("待校验的安装包字节为空");
  }
  const pubText = decodeUtf8Strict(
    decodeBase64Strict(pubkey, "发行公钥"),
    "发行公钥",
  );
  const pubLines = pubText.trimEnd().split(/\r?\n/);
  if (pubLines.length !== 2 || !pubLines[0].startsWith("untrusted comment: ")) {
    throw new Error("发行公钥格式无效");
  }
  const pubRaw = decodeBase64Strict(pubLines[1], "发行公钥主体");
  if (
    pubRaw.length !== 42 ||
    pubRaw.subarray(0, 2).toString("ascii") !== "Ed"
  ) {
    throw new Error("发行公钥不是 Ed25519 minisign 公钥");
  }
  const pubKeyId = pubRaw.subarray(2, 10);
  const publicKey = createPublicKey({
    key: Buffer.concat([ED25519_SPKI_PREFIX, pubRaw.subarray(10, 42)]),
    format: "der",
    type: "spki",
  });

  const sigText = decodeUtf8Strict(
    decodeBase64Strict(signature, "安装包签名"),
    "安装包签名",
  );
  const sigLines = sigText.trimEnd().split(/\r?\n/);
  if (
    sigLines.length !== 4 ||
    !sigLines[0].startsWith("untrusted comment: ") ||
    !sigLines[2].startsWith("trusted comment: ")
  ) {
    throw new Error("安装包签名格式无效");
  }
  const sigRaw = decodeBase64Strict(sigLines[1], "安装包签名主体");
  if (sigRaw.length !== 74) {
    throw new Error("安装包签名长度无效");
  }
  const alg = sigRaw.subarray(0, 2).toString("ascii");
  if (alg !== "ED" && alg !== "Ed") {
    throw new Error(`不支持的签名算法标识：${alg}`);
  }
  const sigKeyId = sigRaw.subarray(2, 10);
  if (!sigKeyId.equals(pubKeyId)) {
    throw new Error("安装包签名与发行公钥不匹配");
  }
  const sigBytes = sigRaw.subarray(10, 74);
  const payload =
    alg === "ED" ? createHash("blake2b512").update(data).digest() : data;
  if (!verify(null, payload, publicKey, sigBytes)) {
    throw new Error("安装包数据签名校验失败");
  }
  const trustedComment = sigLines[2].slice("trusted comment: ".length);
  const globalSig = decodeBase64Strict(sigLines[3], "安装包全局签名");
  if (
    globalSig.length !== 64 ||
    !verify(
      null,
      Buffer.concat([sigBytes, Buffer.from(trustedComment, "utf8")]),
      publicKey,
      globalSig,
    )
  ) {
    throw new Error("安装包签名受信任注释校验失败");
  }
  const versionField = trustedComment
    .split("\t")
    .find((field) => field.startsWith("version:"));
  if (versionField === undefined) {
    throw new Error("安装包签名缺少 version 受信任注释字段");
  }
  const signedVersion = versionField.slice("version:".length);
  const normalizedSigned = signedVersion.startsWith("v")
    ? signedVersion.slice(1)
    : signedVersion;
  const normalizedExpected = version.startsWith("v")
    ? version.slice(1)
    : version;
  if (normalizedSigned !== normalizedExpected) {
    throw new Error(
      `安装包签名版本（${signedVersion}）与当前构建版本（${version}）不一致`,
    );
  }
  return { keyId: pubKeyId.toString("hex"), signedVersion };
}

export function checksumFile(artifacts) {
  return artifacts.map(({ name, sha256 }) => `${sha256}  ${name}\n`).join("");
}

function normalizeForCompare(pathValue) {
  return process.platform === "win32" ? pathValue.toLowerCase() : pathValue;
}

function relativeInside(parentDir, childPath) {
  const rel = relative(
    normalizeForCompare(parentDir),
    normalizeForCompare(childPath),
  );
  if (
    rel === "" ||
    rel === "." ||
    rel === ".." ||
    rel.startsWith(`..${sep}`) ||
    isAbsolute(rel)
  ) {
    return null;
  }
  return relative(parentDir, childPath);
}

async function lstatIfExists(targetPath) {
  try {
    return await lstat(targetPath);
  } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}

async function assertNoSymlinkAncestors(baseDir, targetDir) {
  if (normalizeForCompare(baseDir) === normalizeForCompare(targetDir)) {
    return;
  }
  const rel = relativeInside(baseDir, targetDir);
  if (rel === null) {
    throw new Error(`路径越出允许根目录：${targetDir}`);
  }
  let current = baseDir;
  for (const segment of rel.split(sep)) {
    current = join(current, segment);
    const stat = await lstatIfExists(current);
    if (stat === null) return;
    if (stat.isSymbolicLink()) {
      throw new Error(`路径包含符号链接或联接点，拒绝使用：${current}`);
    }
    if (!stat.isDirectory()) {
      throw new Error(`路径上级不是目录：${current}`);
    }
  }
}

async function assertNotSymlinkOrDirIfExists(filePath) {
  const stat = await lstatIfExists(filePath);
  if (stat === null) return;
  if (stat.isSymbolicLink()) {
    throw new Error(`禁止写入符号链接或联接点：${filePath}`);
  }
  if (!stat.isFile()) {
    throw new Error(`目标路径已存在且不是普通文件：${filePath}`);
  }
}

async function assertRegularNonEmptyFile(
  filePath,
  { requireText = false } = {},
) {
  const stat = await lstatIfExists(filePath);
  if (stat === null) {
    throw new Error(`缺少打包必需文件：${filePath}`);
  }
  if (stat.isSymbolicLink()) {
    throw new Error(`打包必需文件不得为符号链接或联接点：${filePath}`);
  }
  if (!stat.isFile()) {
    throw new Error(`打包必需输入不是普通文件：${filePath}`);
  }
  if (stat.size === 0) {
    throw new Error(`打包必需文件为空：${filePath}`);
  }
  if (requireText) {
    const content = await readFile(filePath, "utf8");
    if (content.trim().length === 0) {
      throw new Error(`打包必需文本文件仅含空白字符：${filePath}`);
    }
  }
}

export async function validateOutputPath(rootDir, outputDir) {
  if (typeof outputDir !== "string" || outputDir.trim() === "") {
    throw new Error("输出目录路径不能为空");
  }
  if (outputDir !== outputDir.trim()) {
    throw new Error(`输出目录路径首尾不得包含空白字符：${outputDir}`);
  }
  if (outputDir.split(/[/\\]/).includes("..")) {
    throw new Error(`输出目录路径不得包含父级跳转：${outputDir}`);
  }
  const canonicalRoot = await realpath(rootDir);
  const tempDir = join(canonicalRoot, "Temp");
  const releaseDir = join(tempDir, "release");
  const targetDir = join(releaseDir, "target");
  const candidate = isAbsolute(outputDir)
    ? resolve(outputDir)
    : resolve(canonicalRoot, outputDir);

  const relFromRelease = relativeInside(releaseDir, candidate);
  if (relFromRelease === null) {
    throw new Error(
      `输出目录必须位于 ${releaseDir} 子目录内，当前为：${candidate}`,
    );
  }
  const segments = relFromRelease.split(sep);
  if (
    segments.some(
      (segment) => segment.endsWith(".") || segment !== segment.trim(),
    )
  ) {
    throw new Error(
      `输出目录路径段不得以点号结尾或首尾包含空白字符：${outputDir}`,
    );
  }
  const firstSegment = segments[0].toLowerCase();
  if (
    RESERVED_RELEASE_NAMES.has(firstSegment) ||
    segments.some((segment) => segment.startsWith("."))
  ) {
    throw new Error(`输出目录与打包保留路径冲突：${candidate}`);
  }

  await assertNoSymlinkAncestors(canonicalRoot, dirname(candidate));

  const targetStat = await lstatIfExists(targetDir);
  if (targetStat !== null) {
    if (targetStat.isSymbolicLink()) {
      throw new Error(`构建目标目录为符号链接或联接点，拒绝使用：${targetDir}`);
    }
    if (!targetStat.isDirectory()) {
      throw new Error(`构建目标路径不是目录：${targetDir}`);
    }
  }

  const outStat = await lstatIfExists(candidate);
  if (outStat !== null) {
    if (outStat.isSymbolicLink()) {
      throw new Error(`输出路径为符号链接或联接点，拒绝使用：${candidate}`);
    }
    if (outStat.isDirectory()) {
      const entries = await readdir(candidate);
      if (entries.length > 0) {
        throw new Error(
          `输出目录已存在且包含旧文件，拒绝复用：${candidate}；请先清理旧目录或通过 --out 指定新的独立目录`,
        );
      }
      throw new Error(
        `输出目录已存在，拒绝复用：${candidate}；请先移除旧目录或通过 --out 指定新的独立目录`,
      );
    }
    throw new Error(`输出路径已存在且不是目录：${candidate}`);
  }

  return {
    canonicalRoot,
    tempDir,
    releaseDir,
    targetDir,
    outputDir: candidate,
  };
}

export async function validateBundleResources(
  rootDir,
  tauriConfig,
  { includeGenerated = false } = {},
) {
  const canonicalRoot = await realpath(rootDir);
  const srcTauriDir = join(canonicalRoot, "src-tauri");
  const overlay = bundleConfig();
  for (const sourceKey of Object.keys(overlay.bundle.resources)) {
    const resolvedPath = resolve(srcTauriDir, sourceKey);
    const isGenerated = sourceKey.startsWith(GENERATED_RESOURCE_PREFIX);
    if (isGenerated && !includeGenerated) {
      await assertNotSymlinkOrDirIfExists(resolvedPath);
      continue;
    }
    if (relativeInside(canonicalRoot, resolvedPath) !== null) {
      await assertNoSymlinkAncestors(canonicalRoot, dirname(resolvedPath));
    }
    await assertRegularNonEmptyFile(resolvedPath, { requireText: true });
  }
  if (
    !tauriConfig.bundle ||
    typeof tauriConfig.bundle !== "object" ||
    tauriConfig.bundle.active !== true
  ) {
    throw new Error("tauri.conf.json 缺少有效的 bundle.active=true 配置");
  }
  const icons = tauriConfig.bundle.icon;
  if (!Array.isArray(icons) || icons.length === 0) {
    throw new Error("tauri.conf.json 缺少 bundle.icon 配置");
  }
  for (const icon of icons) {
    if (typeof icon !== "string" || icon.trim() === "") {
      throw new Error("tauri.conf.json 的 bundle.icon 包含无效路径");
    }
    if (icon.split(/[/\\]/).includes("..")) {
      throw new Error(`图标路径不得跳出 src-tauri：${icon}`);
    }
    const iconPath = resolve(srcTauriDir, icon);
    if (relativeInside(srcTauriDir, iconPath) === null) {
      throw new Error(`图标路径越出 src-tauri：${icon}`);
    }
    await assertNoSymlinkAncestors(srcTauriDir, dirname(iconPath));
    await assertRegularNonEmptyFile(iconPath);
  }
}

async function defaultPrepareReleaseEnv(releaseDir) {
  await mkdir(releaseDir, { recursive: true });
  return {
    TEMP: releaseDir,
    TMP: releaseDir,
    TMPDIR: releaseDir,
  };
}

async function defaultRunBuild({ configPath, env }) {
  await runBin(
    "Windows NSIS 安装包",
    "@tauri-apps/cli",
    "tauri",
    ["build", "--bundles", "nsis", "--config", configPath],
    env,
  );
}

async function stageAndPublish({
  paths,
  release,
  name,
  installerBytes,
  noticesPath,
  signature,
  manifest,
}) {
  const parentDir = dirname(paths.outputDir);
  await assertNoSymlinkAncestors(paths.canonicalRoot, parentDir);
  await mkdir(parentDir, { recursive: true });
  const realReleaseDir = await realpath(paths.releaseDir);
  const realParentDir = await realpath(parentDir);
  if (
    normalizeForCompare(realParentDir) !==
      normalizeForCompare(realReleaseDir) &&
    relativeInside(realReleaseDir, realParentDir) === null
  ) {
    throw new Error(`输出目录上级越出受控发行目录：${realParentDir}`);
  }

  const stagingDir = join(
    parentDir,
    `.${basename(paths.outputDir)}.staging-${randomBytes(8).toString("hex")}`,
  );
  await mkdir(stagingDir, { recursive: false });
  try {
    const noticesBytes = await readFile(noticesPath);
    if (noticesBytes.length === 0) {
      throw new Error(`第三方许可清单为空：${noticesPath}`);
    }
    await writeFile(join(stagingDir, name), installerBytes);
    await writeFile(join(stagingDir, "THIRD_PARTY_LICENSES.md"), noticesBytes);
    const published = [name, "THIRD_PARTY_LICENSES.md"];
    if (release !== null) {
      await writeFile(join(stagingDir, `${name}.sig`), signature);
      await writeFile(
        join(stagingDir, "latest.json"),
        `${JSON.stringify(manifest, null, 2)}\n`,
      );
      published.push(`${name}.sig`, "latest.json");
    }

    const artifacts = [];
    for (const fileName of published) {
      const data = await readFile(join(stagingDir, fileName));
      artifacts.push({
        name: fileName,
        bytes: data.length,
        sha256: createHash("sha256").update(data).digest("hex"),
      });
    }
    const sums = checksumFile(artifacts);
    await writeFile(join(stagingDir, "SHA256SUMS.txt"), sums);
    artifacts.push({
      name: "SHA256SUMS.txt",
      bytes: Buffer.byteLength(sums),
      sha256: createHash("sha256").update(sums).digest("hex"),
    });

    const expectedNames = [...published, "SHA256SUMS.txt"].sort();
    const actualNames = (await readdir(stagingDir)).sort();
    if (
      actualNames.length !== expectedNames.length ||
      actualNames.some((entry, index) => entry !== expectedNames[index])
    ) {
      throw new Error(
        `暂存产物清单与预期不一致（实际：${actualNames.join(", ")}）`,
      );
    }

    const existingOut = await lstatIfExists(paths.outputDir);
    if (existingOut !== null) {
      throw new Error(`发布前输出目录已出现，拒绝覆盖：${paths.outputDir}`);
    }
    await rename(stagingDir, paths.outputDir);
    return artifacts;
  } catch (error) {
    await rm(stagingDir, { recursive: true, force: true });
    throw error;
  }
}

export async function bundleRelease({
  rootDir = root,
  outDir,
  platform = process.platform,
  arch = process.arch,
  env = process.env,
  now = () => new Date(),
  runLicenses = checkLicenses,
  runBuild = defaultRunBuild,
} = {}) {
  if (platform !== "win32" || arch !== "x64") {
    throw new Error("安装包仅支持在 Windows x64 环境构建");
  }
  const canonicalRoot = await realpath(rootDir);
  validateProductServer(
    await readFile(join(canonicalRoot, "config.toml"), "utf8"),
  );
  await checkRelease(canonicalRoot);

  const tauriConfig = JSON.parse(
    await readFile(join(canonicalRoot, "src-tauri/tauri.conf.json"), "utf8"),
  );
  const release = JSON.parse(
    await readFile(join(canonicalRoot, "src-tauri/release.json"), "utf8"),
  );
  const { hostPackage } = productFromCargo(
    await readFile(join(canonicalRoot, "src-tauri/Cargo.toml"), "utf8"),
  );
  if (tauriConfig.mainBinaryName !== hostPackage) {
    throw new Error(
      `tauri.conf.json 的 mainBinaryName（${tauriConfig.mainBinaryName}）与 Cargo 包名（${hostPackage}）不一致`,
    );
  }
  if (
    typeof tauriConfig.productName !== "string" ||
    tauriConfig.productName.trim() === ""
  ) {
    throw new Error("tauri.conf.json 缺少有效的 productName");
  }
  const { version, productName } = tauriConfig;

  validateBundleTarget(release);
  if (
    release !== null &&
    (typeof env.TAURI_SIGNING_PRIVATE_KEY !== "string" ||
      env.TAURI_SIGNING_PRIVATE_KEY.trim() === "")
  ) {
    throw new Error(
      "已配置自动更新：请先设置 TAURI_SIGNING_PRIVATE_KEY（私钥文件路径）与 TAURI_SIGNING_PRIVATE_KEY_PASSWORD",
    );
  }

  const requestedOut =
    outDir === undefined ? join(canonicalRoot, "Temp/release/out") : outDir;
  const paths = await validateOutputPath(canonicalRoot, requestedOut);
  await validateBundleResources(canonicalRoot, tauriConfig, {
    includeGenerated: false,
  });
  const packageManifest = JSON.parse(
    await readFile(join(canonicalRoot, "package.json"), "utf8"),
  );
  const ownLicenseError = checkOwnPackageLicense(
    packageManifest,
    canonicalRoot,
  );
  if (ownLicenseError !== null) {
    throw new Error(
      `应用 package.json 许可配置无效（阶段：own-license）：${ownLicenseError}`,
    );
  }

  const runtimeEnv = {
    ...env,
    ...(await defaultPrepareReleaseEnv(paths.releaseDir)),
  };
  const releaseDirStat = await lstatIfExists(paths.releaseDir);
  if (
    releaseDirStat === null ||
    releaseDirStat.isSymbolicLink() ||
    !releaseDirStat.isDirectory()
  ) {
    throw new Error(`发行工作目录无效：${paths.releaseDir}`);
  }

  const noticesPath = join(paths.releaseDir, "THIRD_PARTY_LICENSES.md");
  const markerPath = join(paths.releaseDir, "deskbase-installed.marker");
  const configPath = join(paths.releaseDir, "tauri.bundle.json");
  await assertNotSymlinkOrDirIfExists(noticesPath);
  await assertNotSymlinkOrDirIfExists(markerPath);
  await assertNotSymlinkOrDirIfExists(configPath);

  const licenseResult = await runLicenses(noticesPath);
  if (!licenseResult || !Array.isArray(licenseResult.missing)) {
    throw new Error("许可清单检查未返回有效的缺失列表，无法打包");
  }
  const { missing } = licenseResult;
  if (missing.length > 0) {
    throw new Error(
      `缺许可正文，无法打包：\n${missing
        .map((pkg) => `${pkg.ecosystem}: ${pkg.name}@${pkg.version}`)
        .join("\n")}`,
    );
  }
  await writeFile(markerPath, "installed\n");
  await writeFile(configPath, `${JSON.stringify(bundleConfig(), null, 2)}\n`);
  await validateBundleResources(canonicalRoot, tauriConfig, {
    includeGenerated: true,
  });

  await runBuild({
    configPath,
    targetDir: paths.targetDir,
    rootDir: canonicalRoot,
    env: { ...runtimeEnv, CARGO_TARGET_DIR: paths.targetDir },
  });

  const nsisDir = join(paths.targetDir, "release/bundle/nsis");
  await assertNoSymlinkAncestors(paths.releaseDir, nsisDir);
  const expectedRawName = tauriInstallerName(productName, version);
  const installers = (await readdir(nsisDir)).filter((entry) =>
    entry.endsWith(`_${version}_x64-setup.exe`),
  );
  if (installers.length !== 1 || installers[0] !== expectedRawName) {
    throw new Error(
      `预期唯一的当前产品与版本 x64 NSIS 安装包（${expectedRawName}），实际命中 ${JSON.stringify(installers)}，请核对 ${nsisDir}`,
    );
  }
  const rawInstallerPath = join(nsisDir, expectedRawName);
  await assertRegularNonEmptyFile(rawInstallerPath);
  const installerBytes = await readFile(rawInstallerPath);
  if (
    installerBytes.length < 2 ||
    installerBytes[0] !== 0x4d ||
    installerBytes[1] !== 0x5a
  ) {
    throw new Error(
      `构建产物不是有效的 Windows PE 安装包：${rawInstallerPath}`,
    );
  }

  const name = installerName(hostPackage, version);
  let signature = null;
  let manifest = null;
  if (release !== null) {
    const rawSigPath = join(nsisDir, `${expectedRawName}.sig`);
    await assertRegularNonEmptyFile(rawSigPath, { requireText: true });
    signature = await readFile(rawSigPath, "utf8");
    verifyInstallerSignature({
      data: installerBytes,
      signature,
      pubkey: release.pubkey,
      version,
    });
    manifest = updateManifest({
      release,
      version,
      name,
      signature,
      date: now(),
    });
  }

  const artifacts = await stageAndPublish({
    paths,
    release,
    name,
    installerBytes,
    noticesPath,
    signature,
    manifest,
  });
  return { outDir: paths.outputDir, artifacts };
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(resolve(process.argv[1])).href
) {
  try {
    const parsed = parseBundleArgs(process.argv.slice(2), root);
    if (parsed.help) {
      console.log(HELP_TEXT);
    } else {
      const { outDir, artifacts } = await bundleRelease({
        rootDir: root,
        outDir: parsed.outDir,
      });
      for (const { name, bytes, sha256 } of artifacts) {
        console.log(
          `${join(outDir, name)}\n  ${bytes} bytes\n  SHA-256 ${sha256}`,
        );
      }
    }
  } catch (error) {
    console.error(`[release] ${error.message}`);
    process.exitCode = 1;
  }
}
