import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import {
  lstat,
  mkdir,
  mkdtemp,
  readdir,
  readFile,
  realpath,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { test } from "node:test";
import {
  BUNDLE_TARGET,
  bundleConfig,
  bundleRelease,
  checksumFile,
  installerName,
  parseBundleArgs,
  tauriInstallerName,
  updateManifest,
  validateBundleResources,
  validateBundleTarget,
  validateOutputPath,
  validateProductServer,
  verifyInstallerSignature,
} from "./bundle.mjs";
import { generateRelease } from "./check-release.mjs";
import { root } from "./common.mjs";

const FIXTURES_DIR = join(root, "vendor/tauri-plugin-updater/tests/fixtures");
const FIXTURE_PUBKEY = (
  await readFile(join(FIXTURES_DIR, "public-key.txt"), "utf8")
).trim();
const FIXTURE_PAYLOAD = await readFile(join(FIXTURES_DIR, "payload.bin"));
const FIXTURE_VALID_SIG = await readFile(
  join(FIXTURES_DIR, "valid.sig"),
  "utf8",
);
const FIXTURE_WRONG_KEY_SIG = await readFile(
  join(FIXTURES_DIR, "wrong-key.sig"),
  "utf8",
);

async function makeTempDir(t, prefix = "bundle-") {
  const base = resolve(process.env.TEMP, "bundle-test");
  await mkdir(base, { recursive: true });
  const parent = await realpath(base);
  const directory = await realpath(await mkdtemp(join(parent, prefix)));
  assert.equal(dirname(directory), parent);
  t.after(() => rm(directory, { recursive: true, force: true }));
  return directory;
}

async function exists(targetPath) {
  try {
    await lstat(targetPath);
    return true;
  } catch (error) {
    if (error.code === "ENOENT") return false;
    throw error;
  }
}

async function createFixtureRepo(
  t,
  {
    version = "0.2.0",
    productName = "Fixture App",
    mainBinaryName = "fixture-app",
    identifier = "com.example.fixture",
    releaseConfig = null,
    includeLicense = true,
    includeRootNotices = true,
    includeNotices = true,
    includeIcons = true,
  } = {},
) {
  t.mock.method(console, "log", () => {});
  const repoRoot = await makeTempDir(t, "bundle-repo-");
  const dir = join(repoRoot, "dushan-deskbase");
  await mkdir(join(dir, "src-tauri/icons"), { recursive: true });
  await writeFile(
    join(dir, "config.toml"),
    '[server]\nurl = "https://api.example.org"\n',
  );
  await writeFile(
    join(dir, "Cargo.toml"),
    `[workspace]\n[workspace.package]\nversion = "${version}"\n`,
  );
  await writeFile(
    join(dir, "src-tauri/Cargo.toml"),
    `[package]\nname = "${mainBinaryName}"\nversion.workspace = true\n`,
  );
  await writeFile(
    join(dir, "package.json"),
    `${JSON.stringify({ name: mainBinaryName, version, license: "MIT" }, null, 2)}\n`,
  );
  const tauriConf = {
    productName,
    mainBinaryName,
    identifier,
    version,
    bundle: {
      active: true,
      icon: ["icons/32x32.png", "icons/icon.ico"],
    },
  };
  await writeFile(
    join(dir, "src-tauri/tauri.conf.json"),
    `${JSON.stringify(tauriConf, null, 2)}\n`,
  );
  await writeFile(
    join(dir, "src-tauri/release.json"),
    `${JSON.stringify(releaseConfig, null, 2)}\n`,
  );
  if (releaseConfig !== null) {
    await generateRelease(dir);
  }
  if (includeLicense) {
    await writeFile(join(repoRoot, "LICENSE"), "Fixture Product License\n");
  }
  if (includeRootNotices) {
    await writeFile(
      join(repoRoot, "THIRD-PARTY-NOTICES"),
      "# Root Third-Party Notices\n",
    );
  }
  if (includeNotices) {
    await writeFile(
      join(dir, "THIRD_PARTY_NOTICES.md"),
      "# Third Party Notices\n",
    );
  }
  if (includeIcons) {
    await writeFile(
      join(dir, "src-tauri/icons/32x32.png"),
      Buffer.from([137, 80, 78, 71]),
    );
    await writeFile(
      join(dir, "src-tauri/icons/icon.ico"),
      Buffer.from([0, 0, 1, 0]),
    );
  }
  return dir;
}

function signedReleaseFixture(overrides = {}) {
  return {
    channel: "stable",
    downloadHosts: ["github.com", "release-assets.githubusercontent.com"],
    endpoints: [
      "https://github.com/fixture/app/releases/latest/download/latest.json",
    ],
    productId: "com.example.fixture",
    pubkey: FIXTURE_PUBKEY,
    target: BUNDLE_TARGET,
    ...overrides,
  };
}

function stubLicenses({
  text = "# Third Party Licenses\n",
  missing = [],
  write = true,
  onCall,
} = {}) {
  return async (noticesPath) => {
    if (onCall) onCall(noticesPath);
    if (write) {
      await mkdir(dirname(noticesPath), { recursive: true });
      await writeFile(noticesPath, text, "utf8");
    }
    return { missing };
  };
}

function stubBuild({
  productName = "Fixture App",
  version = "0.2.0",
  installerBytes = FIXTURE_PAYLOAD,
  signature = null,
  extraFiles = [],
  onCall,
} = {}) {
  return async ({ targetDir }) => {
    if (onCall) onCall(targetDir);
    const nsisDir = join(targetDir, "release/bundle/nsis");
    await mkdir(nsisDir, { recursive: true });
    const rawName = tauriInstallerName(productName, version);
    await writeFile(join(nsisDir, rawName), installerBytes);
    if (signature !== null) {
      await writeFile(join(nsisDir, `${rawName}.sig`), signature, "utf8");
    }
    for (const { name, data } of extraFiles) {
      await writeFile(join(nsisDir, name), data);
    }
  };
}

test("NSIS overlay maps root license, notices and runtime resources beside the executable", () => {
  assert.deepEqual(bundleConfig(), {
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
  });
});

test("validateBundleResources confirms repository root LICENSE and THIRD-PARTY-NOTICES exist for real checkout", async () => {
  const tauriConfig = JSON.parse(
    await readFile(join(root, "src-tauri/tauri.conf.json"), "utf8"),
  );
  await validateBundleResources(root, tauriConfig, {
    includeGenerated: false,
  });
  assert.equal(await exists(join(root, "LICENSE")), false);
  assert.equal(await exists(join(dirname(root), "LICENSE")), true);
  assert.equal(await exists(join(dirname(root), "THIRD-PARTY-NOTICES")), true);
});

test("installer name preserves prerelease version and reads the supplied program", () => {
  assert.equal(
    installerName("fixture-app", "0.1.0-alpha.1"),
    "fixture-app-0.1.0-alpha.1-x64-setup.exe",
  );
  assert.equal(
    tauriInstallerName("Fixture App", "0.1.0-alpha.1"),
    "Fixture App_0.1.0-alpha.1_x64-setup.exe",
  );
});

test("SHA256SUMS uses lowercase SHA-256, two spaces, basenames and a final newline", () => {
  const name = installerName("fixture-app", "0.1.0-alpha.1");
  const sha256 = createHash("sha256").update("fixture installer").digest("hex");
  const licenseHash = createHash("sha256")
    .update("fixture license")
    .digest("hex");
  const result = checksumFile([
    { name, sha256 },
    { name: "THIRD_PARTY_LICENSES.md", sha256: licenseHash },
  ]);
  assert.equal(
    result,
    `${sha256}  ${name}\n${licenseHash}  THIRD_PARTY_LICENSES.md\n`,
  );
  assert.match(result, /^(?:[0-9a-f]{64} {2}[^/\\\r\n]+\n){2}$/);
});

const release = {
  channel: "stable",
  downloadHosts: ["github.com", "release-assets.githubusercontent.com"],
  endpoints: [
    "https://github.com/fixture/app/releases/latest/download/latest.json",
  ],
  productId: "com.example.fixture",
  pubkey: "unused",
  target: "windows-x86_64-nsis",
};

test("update manifest points at the tagged GitHub asset under the release target", () => {
  assert.deepEqual(
    updateManifest({
      release,
      version: "0.1.0",
      name: "fixture-app-0.1.0-x64-setup.exe",
      signature: "c2lnbmF0dXJl\n",
      date: new Date("2026-11-26T00:00:00Z"),
    }),
    {
      version: "0.1.0",
      notes: "https://github.com/fixture/app/releases/tag/v0.1.0",
      pub_date: "2026-11-26T00:00:00.000Z",
      platforms: {
        "windows-x86_64-nsis": {
          signature: "c2lnbmF0dXJl",
          url: "https://github.com/fixture/app/releases/download/v0.1.0/fixture-app-0.1.0-x64-setup.exe",
        },
      },
    },
  );
});

test("update manifest refuses other endpoints and unlisted download hosts", () => {
  const input = {
    version: "0.1.0",
    name: "fixture-app-0.1.0-x64-setup.exe",
    signature: "c2lnbmF0dXJl",
    date: new Date(),
  };
  assert.throws(
    () =>
      updateManifest({
        ...input,
        release: {
          ...release,
          endpoints: ["https://updates.example.test/latest.json"],
        },
      }),
    /GitHub Releases/,
  );
  assert.throws(
    () =>
      updateManifest({
        ...input,
        release: {
          ...release,
          downloadHosts: ["release-assets.githubusercontent.com"],
        },
      }),
    /downloadHosts/,
  );
});

test("update manifest rejects non windows-x86_64-nsis targets and invalid inputs", () => {
  const input = {
    version: "0.1.0",
    name: "fixture-app-0.1.0-x64-setup.exe",
    signature: "c2lnbmF0dXJl",
    date: new Date("2026-12-14T00:00:00Z"),
  };
  for (const target of [
    "windows-x86_64-msi",
    "windows-aarch64-nsis",
    "windows-i686-nsis",
    "darwin-x86_64-app",
    "darwin-aarch64-app",
    "linux-x86_64-appimage",
  ]) {
    assert.throws(
      () =>
        updateManifest({
          ...input,
          release: { ...release, target },
        }),
      /windows-x86_64-nsis/,
      `target ${target} must be rejected`,
    );
    assert.throws(
      () => validateBundleTarget({ ...release, target }),
      /windows-x86_64-nsis/,
    );
  }
  assert.equal(validateBundleTarget(null), null);
  assert.throws(
    () => updateManifest({ ...input, release: null }),
    /未启用自动更新/,
  );
  assert.throws(
    () =>
      updateManifest({ ...input, release, name: "fixture-app-0.1.0-x64.msi" }),
    /Windows x64 NSIS/,
  );
  assert.throws(
    () => updateManifest({ ...input, release, signature: "   \n" }),
    /签名不能为空/,
  );
  assert.throws(
    () => updateManifest({ ...input, release, date: new Date("invalid") }),
    /时间戳无效/,
  );
});

test("validateBundleTarget and updateManifest fail fast on non-string endpoints", () => {
  const validEndpoint = release.endpoints[0];
  const input = {
    version: "0.1.0",
    name: "fixture-app-0.1.0-x64-setup.exe",
    signature: "c2lnbmF0dXJl",
    date: new Date("2026-12-14T00:00:00Z"),
  };
  const cases = [
    { endpoints: [123, validEndpoint], expected: /endpoints\[0\].*字符串/ },
    { endpoints: [validEndpoint, 123], expected: /endpoints\[1\].*字符串/ },
    { endpoints: [null], expected: /endpoints\[0\].*字符串/ },
    { endpoints: [{ url: validEndpoint }], expected: /endpoints\[0\].*字符串/ },
  ];
  for (const { endpoints, expected } of cases) {
    assert.throws(
      () => validateBundleTarget({ ...release, endpoints }),
      expected,
    );
    assert.throws(
      () =>
        updateManifest({
          ...input,
          release: { ...release, endpoints },
        }),
      expected,
    );
  }
});

test("minisign signature verification accepts valid fixture and rejects wrong key, tamper and version mismatch", () => {
  const verified = verifyInstallerSignature({
    data: FIXTURE_PAYLOAD,
    signature: FIXTURE_VALID_SIG,
    pubkey: FIXTURE_PUBKEY,
    version: "0.2.0",
  });
  assert.equal(verified.signedVersion, "0.2.0");

  assert.throws(
    () =>
      verifyInstallerSignature({
        data: FIXTURE_PAYLOAD,
        signature: FIXTURE_WRONG_KEY_SIG,
        pubkey: FIXTURE_PUBKEY,
        version: "0.2.0",
      }),
    /发行公钥不匹配/,
  );
  assert.throws(
    () =>
      verifyInstallerSignature({
        data: Buffer.from("MZtampered-installer"),
        signature: FIXTURE_VALID_SIG,
        pubkey: FIXTURE_PUBKEY,
        version: "0.2.0",
      }),
    /数据签名校验失败/,
  );
  assert.throws(
    () =>
      verifyInstallerSignature({
        data: FIXTURE_PAYLOAD,
        signature: FIXTURE_VALID_SIG,
        pubkey: FIXTURE_PUBKEY,
        version: "0.3.0",
      }),
    /签名版本/,
  );
  assert.throws(
    () =>
      verifyInstallerSignature({
        data: FIXTURE_PAYLOAD,
        signature: "not-valid-base64!",
        pubkey: FIXTURE_PUBKEY,
        version: "0.2.0",
      }),
    /Base64/,
  );
});

test("parseBundleArgs supports default output, --out, --help and rejects invalid arguments", () => {
  const base = resolve("D:/fixture-root");
  assert.deepEqual(parseBundleArgs([], base), {
    help: false,
    outDir: join(base, "Temp/release/out"),
  });
  assert.deepEqual(parseBundleArgs(["--out", "Temp/release/out-2"], base), {
    help: false,
    outDir: "Temp/release/out-2",
  });
  assert.deepEqual(parseBundleArgs(["--out=Temp/release/out-3"], base), {
    help: false,
    outDir: "Temp/release/out-3",
  });
  assert.deepEqual(parseBundleArgs(["--help"], base), {
    help: true,
    outDir: null,
  });
  for (const invalid of [
    ["--out"],
    ["--out", ""],
    ["--out="],
    ["--out", "a", "--out", "b"],
    ["--unknown"],
    ["positional"],
    ["--help", "--out", "Temp/release/out"],
  ]) {
    assert.throws(() => parseBundleArgs(invalid, base));
  }
});

test("validateOutputPath enforces release root ownership, rejects symlinks and forbids reusing directories", async (t) => {
  const repoDir = await createFixtureRepo(t);
  const valid = await validateOutputPath(repoDir, "Temp/release/out-clean");
  assert.equal(valid.outputDir, join(repoDir, "Temp/release/out-clean"));

  for (const badPath of [
    "Temp/out",
    "Temp/release",
    "Temp/release/target",
    "Temp/release/target/sub",
    "Temp/release/deskbase-installed.marker",
    "Temp/release/THIRD_PARTY_LICENSES.md",
    "Temp/release/tauri.bundle.json",
    "Temp/release/.hidden-staging",
    "Temp/release/../outside",
    join(dirname(repoDir), "outside-out"),
  ]) {
    await assert.rejects(validateOutputPath(repoDir, badPath));
  }

  const existingNonEmpty = join(repoDir, "Temp/release/out-old");
  await mkdir(existingNonEmpty, { recursive: true });
  await writeFile(join(existingNonEmpty, "latest.json"), "{}\n");
  await assert.rejects(
    validateOutputPath(repoDir, existingNonEmpty),
    /包含旧文件，拒绝复用/,
  );

  const existingEmpty = join(repoDir, "Temp/release/out-empty");
  await mkdir(existingEmpty, { recursive: true });
  await assert.rejects(
    validateOutputPath(repoDir, existingEmpty),
    /已存在，拒绝复用/,
  );

  const existingFile = join(repoDir, "Temp/release/out-file");
  await writeFile(existingFile, "not-a-dir");
  await assert.rejects(validateOutputPath(repoDir, existingFile), /不是目录/);

  const outsideTarget = await makeTempDir(t, "bundle-outside-");
  const linkedDir = join(repoDir, "Temp/release/link-parent");
  await symlink(
    outsideTarget,
    linkedDir,
    process.platform === "win32" ? "junction" : "dir",
  );
  await assert.rejects(
    validateOutputPath(repoDir, join(linkedDir, "out")),
    /符号链接或联接点/,
  );
});

test("validateOutputPath and bundleRelease reject paths with trailing dots or outer whitespace in segments", async (t) => {
  const repoDir = await createFixtureRepo(t);
  const versioned = await validateOutputPath(
    repoDir,
    "Temp/release/v0.2.0/out",
  );
  assert.equal(versioned.outputDir, join(repoDir, "Temp/release/v0.2.0/out"));

  for (const badPath of [
    "Temp/release/out.",
    "Temp/release/out ",
    " Temp/release/out",
    "Temp/release/out /",
    "Temp/release/target.",
    "Temp/release/target ",
    "Temp/release/target /sub",
    "Temp/release/sub./out",
    "Temp/release/sub /out",
    "Temp/release/ sub/out",
  ]) {
    await assert.rejects(
      validateOutputPath(repoDir, badPath),
      /点号结尾|空白字符/,
      `expected rejection for ${JSON.stringify(badPath)}`,
    );
  }

  for (const badOut of [
    "Temp/release/out.",
    "Temp/release/out ",
    "Temp/release/target.",
  ]) {
    let licenseCalls = 0;
    let buildCalls = 0;
    await assert.rejects(
      bundleRelease({
        rootDir: repoDir,
        outDir: badOut,
        platform: "win32",
        arch: "x64",
        env: {},
        runLicenses: stubLicenses({ onCall: () => licenseCalls++ }),
        runBuild: stubBuild({ onCall: () => buildCalls++ }),
      }),
      /点号结尾|空白字符/,
    );
    assert.equal(licenseCalls, 0);
    assert.equal(buildCalls, 0);
  }
  assert.equal(await exists(join(repoDir, "Temp/release")), false);
});

test("bundleRelease aborts before license generation or build when update target conflicts", async (t) => {
  for (const badTarget of [
    "windows-x86_64-msi",
    "windows-aarch64-nsis",
    "darwin-aarch64-app",
    "linux-x86_64-appimage",
  ]) {
    const repoDir = await createFixtureRepo(t, {
      releaseConfig: signedReleaseFixture({ target: badTarget }),
    });
    let licenseCalls = 0;
    let buildCalls = 0;
    await assert.rejects(
      bundleRelease({
        rootDir: repoDir,
        platform: "win32",
        arch: "x64",
        env: { TAURI_SIGNING_PRIVATE_KEY: "fixture-key" },
        runLicenses: stubLicenses({ onCall: () => licenseCalls++ }),
        runBuild: stubBuild({ onCall: () => buildCalls++ }),
      }),
      /windows-x86_64-nsis/,
    );
    assert.equal(licenseCalls, 0);
    assert.equal(buildCalls, 0);
    assert.equal(await exists(join(repoDir, "Temp/release/out")), false);
  }

  const missingKeyRepo = await createFixtureRepo(t, {
    releaseConfig: signedReleaseFixture(),
  });
  let buildCalls = 0;
  await assert.rejects(
    bundleRelease({
      rootDir: missingKeyRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /TAURI_SIGNING_PRIVATE_KEY/,
  );
  assert.equal(buildCalls, 0);
});

test("bundleRelease aborts before build when required license, notices, icons or generated notices are missing", async (t) => {
  const noLicenseRepo = await createFixtureRepo(t, { includeLicense: false });
  // 子目录即使放了局部 LICENSE 也不能替代仓库根目录 LICENSE。
  await writeFile(join(noLicenseRepo, "LICENSE"), "Stale Subdir License\n");
  let licenseCalls = 0;
  let buildCalls = 0;
  await assert.rejects(
    bundleRelease({
      rootDir: noLicenseRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({ onCall: () => licenseCalls++ }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /缺少打包必需文件.*LICENSE/,
  );
  assert.equal(licenseCalls, 0);
  assert.equal(buildCalls, 0);
  assert.equal(await exists(join(noLicenseRepo, "Temp/release")), false);

  const emptyLicenseRepo = await createFixtureRepo(t);
  await writeFile(join(dirname(emptyLicenseRepo), "LICENSE"), "   \n");
  await assert.rejects(
    bundleRelease({
      rootDir: emptyLicenseRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({ onCall: () => licenseCalls++ }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /空白字符.*LICENSE/,
  );
  assert.equal(buildCalls, 0);

  const noRootNoticesRepo = await createFixtureRepo(t, {
    includeRootNotices: false,
  });
  await assert.rejects(
    bundleRelease({
      rootDir: noRootNoticesRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({ onCall: () => licenseCalls++ }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /缺少打包必需文件.*THIRD-PARTY-NOTICES/,
  );
  assert.equal(licenseCalls, 0);
  assert.equal(buildCalls, 0);

  const emptyRootNoticesRepo = await createFixtureRepo(t);
  await writeFile(
    join(dirname(emptyRootNoticesRepo), "THIRD-PARTY-NOTICES"),
    "  \n",
  );
  await assert.rejects(
    bundleRelease({
      rootDir: emptyRootNoticesRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({ onCall: () => licenseCalls++ }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /空白字符.*THIRD-PARTY-NOTICES/,
  );
  assert.equal(buildCalls, 0);

  const noNoticesRepo = await createFixtureRepo(t, { includeNotices: false });
  await assert.rejects(
    bundleRelease({
      rootDir: noNoticesRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /THIRD_PARTY_NOTICES\.md/,
  );
  assert.equal(buildCalls, 0);

  const noIconsRepo = await createFixtureRepo(t, { includeIcons: false });
  await assert.rejects(
    bundleRelease({
      rootDir: noIconsRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /icons/,
  );
  assert.equal(buildCalls, 0);

  const missingGeneratedNoticesRepo = await createFixtureRepo(t);
  await assert.rejects(
    bundleRelease({
      rootDir: missingGeneratedNoticesRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({ write: false }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /THIRD_PARTY_LICENSES\.md/,
  );
  assert.equal(buildCalls, 0);

  const missingPkgLicenseRepo = await createFixtureRepo(t);
  await assert.rejects(
    bundleRelease({
      rootDir: missingPkgLicenseRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({
        missing: [{ ecosystem: "rust", name: "demo", version: "1.0.0" }],
      }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /缺许可正文/,
  );
  assert.equal(buildCalls, 0);

  const badOwnLicenseRepo = await createFixtureRepo(t);
  await writeFile(
    join(badOwnLicenseRepo, "package.json"),
    `${JSON.stringify({ name: "fixture-app", version: "0.2.0", license: "SEE LICENSE IN LICENSE" }, null, 2)}\n`,
  );
  let badOwnLicenseCalls = 0;
  await assert.rejects(
    bundleRelease({
      rootDir: badOwnLicenseRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses({ onCall: () => badOwnLicenseCalls++ }),
      runBuild: stubBuild({ onCall: () => buildCalls++ }),
    }),
    /own-license/,
  );
  assert.equal(badOwnLicenseCalls, 0);
  assert.equal(buildCalls, 0);
});

test("bundleRelease publishes clean signed and unsigned rounds without leaking stale manifests and blocks directory reuse", async (t) => {
  const repoDir = await createFixtureRepo(t, {
    version: "0.2.0",
    releaseConfig: signedReleaseFixture(),
  });
  const fixedDate = new Date("2026-12-14T00:00:00.000Z");

  // Round 1: updates enabled -> clean directory has exact 5 artifacts.
  const signedOut = join(repoDir, "Temp/release/out-signed");
  const round1 = await bundleRelease({
    rootDir: repoDir,
    outDir: signedOut,
    platform: "win32",
    arch: "x64",
    env: { TAURI_SIGNING_PRIVATE_KEY: "fixture-key" },
    now: () => fixedDate,
    runLicenses: stubLicenses({ text: "# Round 1 Licenses\n" }),
    runBuild: stubBuild({
      version: "0.2.0",
      installerBytes: FIXTURE_PAYLOAD,
      signature: FIXTURE_VALID_SIG,
    }),
  });
  assert.equal(round1.outDir, signedOut);
  const expectedExe = "fixture-app-0.2.0-x64-setup.exe";
  assert.deepEqual((await readdir(signedOut)).sort(), [
    "SHA256SUMS.txt",
    "THIRD_PARTY_LICENSES.md",
    expectedExe,
    `${expectedExe}.sig`,
    "latest.json",
  ]);
  const manifest = JSON.parse(
    await readFile(join(signedOut, "latest.json"), "utf8"),
  );
  assert.deepEqual(Object.keys(manifest.platforms), [BUNDLE_TARGET]);
  assert.equal(
    manifest.platforms[BUNDLE_TARGET].url,
    `https://github.com/fixture/app/releases/download/v0.2.0/${expectedExe}`,
  );
  assert.equal(
    manifest.platforms[BUNDLE_TARGET].signature,
    FIXTURE_VALID_SIG.trim(),
  );
  const sums1 = await readFile(join(signedOut, "SHA256SUMS.txt"), "utf8");
  const expectedExeHash = createHash("sha256")
    .update(FIXTURE_PAYLOAD)
    .digest("hex");
  assert.ok(sums1.includes(`${expectedExeHash}  ${expectedExe}\n`));
  assert.ok(sums1.includes(`  latest.json\n`));
  assert.ok(sums1.includes(`  ${expectedExe}.sig\n`));

  // Switch release.json back to null (updates disabled) and regenerate tauri.conf.json.
  await writeFile(join(repoDir, "src-tauri/release.json"), "null\n");
  await generateRelease(repoDir);

  // Round 2: attempting to reuse Round 1's output directory must abort before build and leave Round 1 untouched.
  let reuseBuildCalls = 0;
  await assert.rejects(
    bundleRelease({
      rootDir: repoDir,
      outDir: signedOut,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({ onCall: () => reuseBuildCalls++ }),
    }),
    /包含旧文件，拒绝复用/,
  );
  assert.equal(reuseBuildCalls, 0);
  assert.equal(
    await readFile(join(signedOut, "SHA256SUMS.txt"), "utf8"),
    sums1,
  );

  // Round 3: clean directory with updates disabled, even though Round 1 left a stale .sig in Temp/release/target/release/bundle/nsis.
  const unsignedOut = join(repoDir, "Temp/release/out-unsigned");
  const round3 = await bundleRelease({
    rootDir: repoDir,
    outDir: unsignedOut,
    platform: "win32",
    arch: "x64",
    env: {},
    now: () => fixedDate,
    runLicenses: stubLicenses({ text: "# Round 3 Licenses\n" }),
    runBuild: stubBuild({
      version: "0.2.0",
      installerBytes: FIXTURE_PAYLOAD,
      signature: null,
    }),
  });
  assert.equal(round3.outDir, unsignedOut);
  assert.deepEqual((await readdir(unsignedOut)).sort(), [
    "SHA256SUMS.txt",
    "THIRD_PARTY_LICENSES.md",
    expectedExe,
  ]);
  const sums3 = await readFile(join(unsignedOut, "SHA256SUMS.txt"), "utf8");
  assert.ok(sums3.includes(`${expectedExeHash}  ${expectedExe}\n`));
  assert.equal(sums3.includes("latest.json"), false);
  assert.equal(sums3.includes(".sig"), false);

  // No leftover staging directories in Temp/release.
  const releaseEntries = await readdir(join(repoDir, "Temp/release"));
  assert.equal(
    releaseEntries.some((entry) => entry.includes(".staging-")),
    false,
  );
});

test("bundleRelease leaves zero output and no staging dirs when signature, artifact identity or payload fails", async (t) => {
  // Wrong signing key
  const wrongKeyRepo = await createFixtureRepo(t, {
    version: "0.2.0",
    releaseConfig: signedReleaseFixture(),
  });
  await assert.rejects(
    bundleRelease({
      rootDir: wrongKeyRepo,
      platform: "win32",
      arch: "x64",
      env: { TAURI_SIGNING_PRIVATE_KEY: "fixture-key" },
      runLicenses: stubLicenses(),
      runBuild: stubBuild({
        version: "0.2.0",
        installerBytes: FIXTURE_PAYLOAD,
        signature: FIXTURE_WRONG_KEY_SIG,
      }),
    }),
    /发行公钥不匹配/,
  );
  assert.equal(await exists(join(wrongKeyRepo, "Temp/release/out")), false);

  // Missing .sig file when updates enabled
  const missingSigRepo = await createFixtureRepo(t, {
    version: "0.2.0",
    releaseConfig: signedReleaseFixture(),
  });
  await assert.rejects(
    bundleRelease({
      rootDir: missingSigRepo,
      platform: "win32",
      arch: "x64",
      env: { TAURI_SIGNING_PRIVATE_KEY: "fixture-key" },
      runLicenses: stubLicenses(),
      runBuild: stubBuild({
        version: "0.2.0",
        installerBytes: FIXTURE_PAYLOAD,
        signature: null,
      }),
    }),
    /缺少打包必需文件.*\.sig/,
  );
  assert.equal(await exists(join(missingSigRepo, "Temp/release/out")), false);

  // Ambiguous second installer left in nsis dir (e.g. after rename)
  const ambiguousRepo = await createFixtureRepo(t, { version: "0.2.0" });
  await assert.rejects(
    bundleRelease({
      rootDir: ambiguousRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({
        version: "0.2.0",
        installerBytes: FIXTURE_PAYLOAD,
        extraFiles: [
          {
            name: "Old Product_0.2.0_x64-setup.exe",
            data: FIXTURE_PAYLOAD,
          },
        ],
      }),
    }),
    /预期唯一的当前产品与版本 x64 NSIS 安装包/,
  );
  assert.equal(await exists(join(ambiguousRepo, "Temp/release/out")), false);

  // Non-PE payload (MSI magic bytes masquerading as NSIS .exe)
  const msiPayloadRepo = await createFixtureRepo(t, { version: "0.2.0" });
  await assert.rejects(
    bundleRelease({
      rootDir: msiPayloadRepo,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({
        version: "0.2.0",
        installerBytes: Buffer.from([
          0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1,
        ]),
      }),
    }),
    /有效的 Windows PE 安装包/,
  );
  assert.equal(await exists(join(msiPayloadRepo, "Temp/release/out")), false);

  // Concurrent race: outDir appears during build -> abort without touching outDir or leaving staging dirs
  const raceRepo = await createFixtureRepo(t, { version: "0.2.0" });
  const raceOut = join(raceRepo, "Temp/release/out-race");
  await assert.rejects(
    bundleRelease({
      rootDir: raceRepo,
      outDir: raceOut,
      platform: "win32",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: async (ctx) => {
        await stubBuild({
          version: "0.2.0",
          installerBytes: FIXTURE_PAYLOAD,
        })(ctx);
        await mkdir(raceOut, { recursive: true });
        await writeFile(join(raceOut, "preexisting.txt"), "keep-me\n");
      },
    }),
    /发布前输出目录已出现，拒绝覆盖/,
  );
  assert.equal(
    await readFile(join(raceOut, "preexisting.txt"), "utf8"),
    "keep-me\n",
  );
  const raceEntries = await readdir(join(raceRepo, "Temp/release"));
  assert.equal(
    raceEntries.some((entry) => entry.includes(".staging-")),
    false,
  );

  // Non-Windows x64 host rejected before license/build
  const nonWinRepo = await createFixtureRepo(t, { version: "0.2.0" });
  let nonWinBuildCalls = 0;
  await assert.rejects(
    bundleRelease({
      rootDir: nonWinRepo,
      platform: "linux",
      arch: "x64",
      env: {},
      runLicenses: stubLicenses(),
      runBuild: stubBuild({ onCall: () => nonWinBuildCalls++ }),
    }),
    /Windows x64/,
  );
  assert.equal(nonWinBuildCalls, 0);
});

test("bundle CLI supports --help without creating Temp/release and rejects unknown options", () => {
  const scriptPath = join(root, "scripts/bundle.mjs");
  const helpResult = spawnSync(process.execPath, [scriptPath, "--help"], {
    cwd: root,
    encoding: "utf8",
    windowsHide: true,
    timeout: 10000,
  });
  assert.equal(helpResult.status, 0, helpResult.stderr);
  assert.match(helpResult.stdout, /--out/);

  const badResult = spawnSync(process.execPath, [scriptPath, "--bad-flag"], {
    cwd: root,
    encoding: "utf8",
    windowsHide: true,
    timeout: 10000,
  });
  assert.notEqual(badResult.status, 0);
  assert.match(badResult.stderr, /不支持的参数/);
});

test("打包要求正式地址，停用 server 时可省略", () => {
  for (const host of ["127.0.0.1:1234", "127.2.3.4", "localhost", "[::1]"]) {
    assert.throws(
      () => validateProductServer(`  [server] # 地址\nurl = "https://${host}"`),
      /还是本机地址/,
    );
  }
  assert.throws(
    () => validateProductServer("[modules.server]\nenabled = true"),
    /server.url/,
  );
  assert.throws(
    () => validateProductServer("[modules.server]\nenabled = nope"),
    /modules.server/,
  );
  assert.throws(
    () => validateProductServer("[server]\nurl = 123"),
    /server.url/,
  );
  assert.throws(
    () =>
      validateProductServer(
        '[server]\nurl = "https://api.example.com"\n[modules.server]',
      ),
    /modules.server/,
  );
  validateProductServer("[modules.server]\nenabled = false # 本地工具");
  validateProductServer('[server]\nurl = "https://127.example.com"');
});
