import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import {
  mkdir,
  mkdtemp,
  readFile,
  realpath,
  rm,
  symlink,
  writeFile,
} from "node:fs/promises";
import { dirname, join, resolve } from "node:path";
import { after, before, test } from "node:test";
import { promisify } from "node:util";
import {
  collectNpmPackages,
  collectRustPackages,
  generateNotices,
  isPermissiveLicense,
  LICENSE_EXCEPTIONS,
  PERMISSIVE_LICENSES,
  parseLicenseExpression,
  readLicenseData,
  readReleaseTree,
  scanLicenses,
  selectReleasePackages,
} from "./check-licenses.mjs";

const fixtureParent = resolve("Temp/test/check-licenses");
const fixtureRepo = join(fixtureParent, "inline-repo");
const root = join(fixtureRepo, "dushan-deskbase");
const registry = "registry+https://github.com/rust-lang/crates.io-index";

before(async () => {
  await mkdir(fixtureRepo, { recursive: true });
  await writeFile(join(fixtureRepo, "LICENSE"), "MIT License\n", "utf8");
});

after(async () => {
  assert.equal(
    dirname(await realpath(fixtureRepo)),
    await realpath(fixtureParent),
  );
  await rm(fixtureRepo, { recursive: true });
});

test("licenses: runtime exception matches only its approved expression", () => {
  const entry = LICENSE_EXCEPTIONS.find((item) => item.name === "option-ext");
  assert.equal(entry.license, "MPL-2.0");
  const data = fixture();
  const pkg = addRust(
    data,
    rustPackage(entry.name, join(root, "registry", entry.name), entry.license),
  );
  assert.deepEqual(scan(data, [entry]), []);
  pkg.license = "MIT AND MPL-2.0";
  hasRule(data, "L2", packageId(pkg), [entry]);
});

function rustPackage(name, directory, license = "MIT") {
  return {
    id: `${name}@1.0.0`,
    name,
    version: "1.0.0",
    license,
    manifest_path: join(directory, "Cargo.toml"),
    source: registry,
    targets: [{ kind: ["lib"] }],
  };
}

function addRust(data, pkg, kind = null, parent = "host@1.0.0") {
  data.metadata.packages.push(pkg);
  data.metadata.resolve.nodes.push({ id: pkg.id, deps: [] });
  data.metadata.resolve.nodes
    .find((node) => node.id === parent)
    .deps.push({ pkg: pkg.id, dep_kinds: [{ kind }] });
  return pkg;
}

function fixture(directory = root) {
  const host = rustPackage("host", join(directory, "src-tauri"));
  host.source = null;
  const data = {
    vendor: [],
    notices: "",
    manifest: {
      name: "dushan-deskbase",
      version: "0.1.0",
      license: "MIT",
    },
    metadata: {
      packages: [host],
      workspace_members: [host.id],
      resolve: { nodes: [{ id: host.id, deps: [] }] },
    },
    npm: {
      MIT: [
        {
          name: "npm-example",
          versions: ["1.0.0"],
          paths: [join(directory, "npm-example")],
          license: "MIT",
        },
      ],
    },
  };
  addRust(data, rustPackage("normal", join(directory, "registry/normal")));
  addRust(
    data,
    rustPackage("builder", join(directory, "registry/builder")),
    "build",
  );
  addRust(
    data,
    rustPackage(
      "test-helper",
      join(directory, "registry/test-helper"),
      "GPL-3.0-only",
    ),
    "dev",
  );
  return data;
}

function scan(data, exceptions = []) {
  return scanLicenses(data, root, exceptions);
}

function hasRule(data, rule, pkg, exceptions = []) {
  const violations = scan(data, exceptions);
  assert.ok(
    violations.some((v) => v.rule === rule && v.package === pkg),
    JSON.stringify(violations),
  );
}

function packageId(pkg) {
  return `${pkg.name}@${pkg.version}`;
}

for (const license of PERMISSIVE_LICENSES) {
  test(`licenses: approved identifier ${license}`, () => {
    assert.equal(isPermissiveLicense(license), true);
  });
}

for (const [expression, allowed] of [
  ["MIT OR GPL-3.0-only", true],
  ["GPL-3.0-only OR MIT", true],
  ["MIT AND MPL-2.0", false],
  ["MIT AND Apache-2.0", true],
  ["MIT OR GPL-3.0-only AND MPL-2.0", true],
  ["(MIT OR GPL-3.0-only) AND MPL-2.0", false],
  ["(Apache-2.0 OR MIT) AND BSD-3-Clause", true],
  ["(MIT OR Apache-2.0) AND Unicode-3.0", true],
  ["MIT/Apache-2.0", true],
  ["Unlicense / MIT", true],
  ["GPL-3.0-only / (MIT AND Apache-2.0)", true],
  ["Apache-2.0 WITH LLVM-exception OR MIT", true],
  ["Apache-2.0 WITH Unknown-exception", false],
  ["MIT WITH LLVM-exception", false],
  ["MPL-2.0", false],
  ["LGPL-2.1-or-later", false],
  ["LicenseRef-private", false],
]) {
  test(`licenses: expression ${expression}`, () => {
    assert.equal(isPermissiveLicense(expression), allowed);
  });
}

test("licenses: WITH binds to one license, not an entire expression", () => {
  assert.deepEqual(parseLicenseExpression("Apache-2.0 WITH LLVM-exception"), {
    type: "license",
    id: "Apache-2.0 WITH LLVM-exception",
  });
  assert.throws(() =>
    parseLicenseExpression("(MIT OR Apache-2.0) WITH LLVM-exception"),
  );
});

test("L1: malformed branches are parsed even when another OR branch is allowed", () => {
  for (const expression of [
    undefined,
    null,
    "",
    " ",
    "MIT OR",
    "MIT AND",
    "(MIT",
    "MIT)",
    "MIT Apache-2.0",
    "MIT OR ()",
    "MIT OR @bad",
    "MIT OR Apache-2.0 WITH",
    "MIT // Apache-2.0",
    "MIT AND OR Apache-2.0",
    "MIT, Apache-2.0",
  ]) {
    assert.throws(() => parseLicenseExpression(expression));
    const data = fixture();
    data.metadata.packages[1].license = expression;
    hasRule(data, "L1", "normal@1.0.0");
  }
});

test("licenses: normal/build transitive traversal excludes dev and unrelated workspace roots", () => {
  const data = fixture();
  addRust(
    data,
    rustPackage("build-child", join(root, "registry/build-child")),
    null,
    "builder@1.0.0",
  );
  addRust(
    data,
    rustPackage(
      "build-test",
      join(root, "registry/build-test"),
      "GPL-3.0-only",
    ),
    "dev",
    "builder@1.0.0",
  );
  const unrelated = rustPackage(
    "other-workspace",
    join(root, "other"),
    "GPL-3.0-only",
  );
  unrelated.source = null;
  data.metadata.packages.push(unrelated);
  data.metadata.workspace_members.push(unrelated.id);
  data.metadata.resolve.nodes.push({ id: unrelated.id, deps: [] });
  const before = structuredClone(data);
  assert.deepEqual(scan(data), []);
  assert.deepEqual(data, before);
  assert.deepEqual(
    collectRustPackages(data.metadata, root)
      .map((pkg) => pkg.name)
      .sort(),
    ["build-child", "builder", "host", "normal"],
  );
  data.metadata.packages.find((pkg) => pkg.name === "build-child").license =
    "GPL-3.0-only";
  hasRule(data, "L2", "build-child@1.0.0");
});

test("licenses: all dep_kinds are considered and graph cycles terminate", () => {
  const data = fixture();
  const node = data.metadata.resolve.nodes[0];
  node.deps[0].dep_kinds = [{ kind: "dev" }, { kind: null }];
  data.metadata.resolve.nodes[1].deps.push({
    pkg: "host@1.0.0",
    dep_kinds: [{ kind: null }],
  });
  assert.deepEqual(scan(data), []);
  assert.equal(collectRustPackages(data.metadata, root).length, 3);
});

test("L1: missing and malformed dependency data fail closed", () => {
  for (const metadata of [null, {}, new Error("cargo failed")]) {
    hasRule({ ...fixture(), metadata }, "L1", "rust@?");
  }
  for (const npm of [
    null,
    {},
    [],
    { error: {} },
    { MIT: [{}] },
    new Error("pnpm failed"),
  ]) {
    hasRule({ ...fixture(), npm }, "L1", "npm@?");
  }
  const data = fixture();
  data.metadata.resolve.nodes[0].deps[0].pkg = "missing-node";
  hasRule(data, "L1", "rust@?");
  data.metadata.resolve.nodes[0].deps[0].dep_kinds = [];
  hasRule(data, "L1", "rust@?");
});

test("L2: an unapproved expression cannot be rescued by a similarly named package", () => {
  const data = fixture();
  data.metadata.packages[1].license = "GPL-3.0-only";
  hasRule(data, "L2", "normal@1.0.0");
  data.npm.MIT[0].license = "MIT AND MPL-2.0";
  hasRule(data, "L2", "npm-example@1.0.0");
});

test("L3: git, non-crates registries, external paths and arbitrary in-repo paths fail", () => {
  for (const [source, manifest] of [
    ["git+https://example.test/project", join(root, "vendor/git/Cargo.toml")],
    [
      "registry+https://example.test/index",
      join(root, "registry/other/Cargo.toml"),
    ],
    [null, resolve(root, "../outside/Cargo.toml")],
    [null, `${root}-sibling/Cargo.toml`],
    [null, join(root, "not-a-workspace/Cargo.toml")],
  ]) {
    const data = fixture();
    Object.assign(data.metadata.packages[1], {
      source,
      manifest_path: manifest,
    });
    hasRule(data, "L3", "normal@1.0.0");
  }
});

test("L3: source=null workspace/vendor packages inside the repository are allowed", () => {
  const data = fixture();
  const normal = data.metadata.packages[1];
  normal.source = null;
  data.metadata.workspace_members.push(normal.id);
  assert.deepEqual(scan(data), []);
  data.metadata.workspace_members.pop();
  normal.manifest_path = join(root, "vendor/normal/Cargo.toml");
  assert.deepEqual(scan(data), []);
});

test("L4: npm requires its own license field, never the group label", () => {
  for (const license of [
    undefined,
    null,
    "",
    "  ",
    "UNLICENSED",
    "SEE LICENSE IN LICENSE.txt",
  ]) {
    const data = fixture();
    data.npm.MIT[0].license = license;
    hasRule(data, "L4", "npm-example@1.0.0");
  }
});

test("licenses: npm grouped versions are all checked", () => {
  const data = fixture();
  data.npm.MIT[0].versions.push("2.0.0");
  data.npm.MIT[0].license = "GPL-3.0-only";
  assert.deepEqual(
    collectNpmPackages(data.npm).map((pkg) => pkg.version),
    ["1.0.0", "2.0.0"],
  );
  assert.deepEqual(
    scan(data).map((v) => v.package),
    ["npm-example@1.0.0", "npm-example@2.0.0"],
  );
});

test("licenses: exceptions carry reason/scope and match exact package + expression across upgrades", () => {
  for (const entry of LICENSE_EXCEPTIONS) {
    assert.ok(entry.reason.length > 0);
    assert.ok(entry.scope.length > 0);
    const data = fixture();
    const pkg = addRust(
      data,
      rustPackage(
        entry.name,
        join(root, "registry", entry.name),
        entry.license,
      ),
      entry.scope.startsWith("构建期") ? "build" : null,
    );
    assert.deepEqual(scan(data, [entry]), []);
    pkg.version = "9.0.0";
    assert.deepEqual(scan(data, [entry]), []);
    for (const license of [
      "GPL-3.0-only",
      `(${entry.license})`,
      `${entry.license} `,
      `${entry.license} OR GPL-3.0-only`,
    ]) {
      pkg.license = license;
      const violations = scan(data, [entry]);
      assert.deepEqual(
        violations.map((v) => v.rule),
        ["L2"],
      );
    }
    pkg.license = entry.license;
    pkg.name += "-different";
    hasRule(data, "L2", `${entry.name}-different@9.0.0`, [entry]);
  }
});

test("L5: an absent or dev-only exception is stale", () => {
  const entry = LICENSE_EXCEPTIONS[0];
  const data = fixture();
  hasRule(data, "L5", entry.name, [entry]);
  addRust(
    data,
    rustPackage(entry.name, join(root, "registry", entry.name), "MPL-2.0"),
    "dev",
  );
  hasRule(data, "L5", entry.name, [entry]);
  assert.match(scan(data, [entry])[0].message, /^例外已过期：option-ext$/);
});

test("L6: vendor approval binds the declared path, version and complete text", async (t) => {
  const { deskbaseRoot, data } = await createWorkspaceRepoFixture(t);
  const dir = join(deskbaseRoot, "vendor/calamine");
  const pkg = rustPackage("calamine", dir);
  pkg.version = "0.37.0";
  pkg.id = packageId(pkg);
  pkg.source = null;
  addRust(data, pkg);
  await mkdir(dir, { recursive: true });
  const license = await readFile(
    new URL("../vendor/calamine/LICENSE-MIT.md", import.meta.url),
    "utf8",
  );
  const path = join(dir, "LICENSE-MIT.md");
  await writeFile(path, license);
  await writeFile(
    join(deskbaseRoot, "THIRD_PARTY_NOTICES.md"),
    "vendor/calamine",
  );
  await writeFile(
    join(deskbaseRoot, "package.json"),
    JSON.stringify(data.manifest),
  );
  const run = async (command) => ({
    stdout: JSON.stringify(command === "cargo" ? data.metadata : data.npm),
  });
  const valid = await readLicenseData(deskbaseRoot, run);
  assert.deepEqual(scanLicenses(valid, deskbaseRoot, []), []);
  assert.deepEqual(
    scanLicenses({ ...valid, notices: "calamine" }, deskbaseRoot, []),
    [
      {
        rule: "L6",
        package: "vendor/calamine",
        message: "未在 THIRD_PARTY_NOTICES.md 声明",
      },
    ],
  );
  await mkdir(join(deskbaseRoot, "vendor/missing"));
  const multiple = await readLicenseData(deskbaseRoot, run);
  assert.deepEqual(scanLicenses(multiple, deskbaseRoot, []), [
    {
      rule: "L6",
      package: "vendor/missing",
      message: "未在 THIRD_PARTY_NOTICES.md 声明",
    },
    { rule: "L6", package: "vendor/missing", message: "缺少许可文件" },
  ]);
  await writeFile(path, license.trimEnd().slice(0, -1));
  const truncated = await readLicenseData(deskbaseRoot, run);
  const expected = {
    rule: "L6",
    package: "vendor/calamine",
    message: "缺少核准的许可正文",
  };
  assert.deepEqual(scanLicenses(truncated, deskbaseRoot, [])[0], expected);
  valid.metadata.packages.find((entry) => entry.id === pkg.id).version =
    "0.37.1";
  assert.deepEqual(scanLicenses(valid, deskbaseRoot, []), [expected]);
});

test("L6: a vendor missing a license file is reported", () => {
  const data = fixture();
  data.vendor = [
    {
      name: "updater",
      files: ["COPYING", "NOTICE", "license-check.js", "LICENSE.spdx"],
    },
  ];
  data.notices = "vendor/updater";
  assert.deepEqual(scan(data), [
    {
      rule: "L6",
      package: "vendor/updater",
      message: "缺少许可文件",
    },
  ]);
});

for (const state of ["absent vendor", "vendor is a file", "absent notices"]) {
  test(`licenses: reads ${state} without hiding other filesystem errors`, async (t) => {
    const parent = resolve("Temp/test/check-licenses/read-tests");
    await mkdir(parent, { recursive: true });
    assert.equal(await realpath(parent), parent);
    const repoDirectory = await realpath(await mkdtemp(join(parent, "input-")));
    assert.equal(dirname(repoDirectory), parent);
    t.after(async () => {
      assert.equal(dirname(await realpath(repoDirectory)), parent);
      await rm(repoDirectory, { recursive: true });
    });
    const directory = join(repoDirectory, "dushan-deskbase");
    await mkdir(directory, { recursive: true });
    await writeFile(join(repoDirectory, "LICENSE"), "MIT License\n", "utf8");
    await writeFile(
      join(directory, "package.json"),
      JSON.stringify({
        name: "dushan-deskbase",
        version: "0.1.0",
        license: "MIT",
      }),
      "utf8",
    );
    const fixtureData = fixture(directory);
    const run = async (command) => ({
      stdout: JSON.stringify(
        command === "cargo" ? fixtureData.metadata : fixtureData.npm,
      ),
    });
    if (state !== "absent notices")
      await writeFile(
        join(directory, "THIRD_PARTY_NOTICES.md"),
        "# 第三方依赖声明\n",
      );
    if (state === "vendor is a file")
      await writeFile(join(directory, "vendor"), "not a directory");
    if (state === "absent vendor") {
      const data = await readLicenseData(directory, run);
      assert.deepEqual(data.vendor, []);
      assert.deepEqual(scanLicenses(data, directory, []), []);
    } else {
      await assert.rejects(readLicenseData(directory, run), {
        code: state === "vendor is a file" ? "ENOTDIR" : "ENOENT",
      });
    }
  });
}

test("L6: a valid vendor license cannot hide a damaged candidate", async (t) => {
  const { deskbaseRoot, data } = await createWorkspaceRepoFixture(t);
  const dir = join(deskbaseRoot, "vendor/updater");
  await mkdir(join(dir, "LICENSE"), { recursive: true });
  await writeFile(join(dir, "LICENSE_MIT"), "License text\n");
  await writeFile(
    join(deskbaseRoot, "THIRD_PARTY_NOTICES.md"),
    "vendor/updater",
  );
  await writeFile(
    join(deskbaseRoot, "package.json"),
    JSON.stringify(data.manifest),
  );
  const run = async () => ({ stdout: "{}" });
  await assert.rejects(
    readLicenseData(deskbaseRoot, run),
    /vendor\/updater.*file-type.*LICENSE/,
  );
});

test("L5: a missing npm exception is reported independently of Rust packages", () => {
  const entry = {
    ecosystem: "npm",
    name: "removed-package",
    license: "MPL-2.0",
    scope: "生产依赖",
    reason: "已移除的直接依赖",
  };
  assert.deepEqual(scan(fixture(), [entry]), [
    { rule: "L5", package: entry.name, message: `例外已过期：${entry.name}` },
  ]);
});

test("licenses: published exception table matches the checker", async () => {
  const notices = await readFile(
    new URL("../THIRD_PARTY_NOTICES.md", import.meta.url),
    "utf8",
  );
  const table = notices.split(/\r?\n/).filter((line) => /^\| [a-z]/.test(line));
  assert.deepEqual(
    table,
    LICENSE_EXCEPTIONS.map(
      (entry) =>
        `| ${entry.name} | ${entry.license} | ${entry.scope} | ${entry.reason} |`,
    ),
  );
});

test("notices: Cargo normal graph excludes feature-unified build packages and deduplicates rows", () => {
  const data = fixture();
  // metadata 把构建域 feature 依赖也挂在共享节点的 normal 边上。
  data.metadata.resolve.nodes[0].deps[1].dep_kinds = [{ kind: null }];
  assert.ok(
    collectRustPackages(data.metadata, root).some(
      (pkg) => pkg.name === "builder",
    ),
  );
  const tree =
    "host v1.0.0 (C:\\path with spaces)\nnormal v1.0.0\nnormal v1.0.0 (*)\n";
  assert.deepEqual(
    selectReleasePackages(data.metadata, tree, root).map((pkg) => pkg.name),
    ["normal"],
  );
});

test("notices: empty, malformed, mismatched and non-host Cargo trees fail closed", () => {
  for (const tree of [
    undefined,
    "",
    " ",
    "invalid",
    "host v1.0.0\nunknown v1.0.0",
    "normal v1.0.0",
    "host v2.0.0",
  ]) {
    assert.throws(() => selectReleasePackages(fixture().metadata, tree, root));
  }
});

test("L1: subprocess read failures become violations, not empty inventories", async () => {
  const execute = promisify(execFile);
  const data = await readLicenseData(undefined, (command, args, options) =>
    execute(command, args, {
      ...options,
      cwd: resolve("Temp/test/check-licenses/nonexistent-command-cwd"),
    }),
  );
  const violations = scanLicenses(data);
  assert.equal(violations.length, 2);
  assert.ok(
    violations.every((v) => v.rule === "L1" && v.message.includes("无法解析")),
  );
});

test("L1: command failures include bounded stdout/stderr and the pnpm store hint", async () => {
  const stdoutJson = JSON.stringify({
    error: {
      code: "ERR_PNPM_MISSING_PACKAGE_INDEX_FILE",
      message: "Failed to find package index file for example@1.0.0",
    },
  });
  const stdoutHead = ` \n${stdoutJson}\r\n`;
  const stderrHead = " \r\n stderr\n details\t ";
  const stdoutFill = "o".repeat(400 - stdoutHead.length);
  const stderrFill = "e".repeat(400 - stderrHead.length);
  const failure = Object.assign(
    new Error("Command failed: injected\nUNTRUNCATED_STDERR"),
    {
      stdout: `${stdoutHead}${stdoutFill}STDOUT_AFTER_400`,
      stderr: `${stderrHead}${stderrFill}STDERR_AFTER_400`,
    },
  );
  const run = async () => {
    throw failure;
  };
  const hint =
    "（pnpm 存储与已安装的依赖不一致时会出现 ERR_PNPM_MISSING_PACKAGE_INDEX_FILE：请在安装依赖所用的同一环境与存储下运行）";
  function assertOutput(message) {
    assert.ok(message.includes(`stdout: ${stdoutJson} ${stdoutFill}`));
    assert.ok(message.includes(`stderr: stderr details ${stderrFill}`));
    assert.doesNotMatch(
      message,
      /[\r\n\t]|STDOUT_AFTER_400|STDERR_AFTER_400|UNTRUNCATED_STDERR/,
    );
  }
  const violations = scan(await readLicenseData(undefined, run));
  assert.deepEqual(
    violations.map(({ rule, package: pkg }) => [rule, pkg]),
    [
      ["L1", "npm@?"],
      ["L1", "rust@?"],
    ],
  );
  for (const violation of violations) assertOutput(violation.message);
  assert.ok(violations[0].message.endsWith(hint));
  assert.ok(!violations[1].message.includes(hint));
  await assert.rejects(readReleaseTree(root, run), (error) => {
    assertOutput(error.message);
    assert.ok(!error.message.includes(hint));
    return true;
  });
});

test("notices: exact text deduplication, missing bodies, MPL sources and release scope", async (t) => {
  const temporary = resolve("Temp/test/check-licenses/license-tests");
  await mkdir(temporary, { recursive: true });
  const parent = await realpath(temporary);
  assert.equal(parent, temporary);
  const directory = await realpath(await mkdtemp(join(parent, "notices-")));
  assert.equal(dirname(directory), parent);
  t.after(async () => {
    assert.equal(dirname(await realpath(directory)), parent);
    await rm(directory, { recursive: true });
  });
  const data = fixture(directory);
  const mpl = addRust(
    data,
    rustPackage(
      "option-ext",
      join(directory, "registry/option-ext"),
      "MPL-2.0",
    ),
  );
  const missing = addRust(
    data,
    rustPackage("missing-text", join(directory, "registry/missing")),
  );
  const vendor = addRust(
    data,
    rustPackage("local-vendor", join(directory, "vendor/local")),
  );
  vendor.source = null;
  const macro = addRust(
    data,
    rustPackage("macro", join(directory, "registry/macro")),
  );
  macro.targets = [{ kind: ["proc-macro"] }];
  addRust(
    data,
    rustPackage("macro-child", join(directory, "registry/macro-child")),
    null,
    macro.id,
  );

  const body = "Copyright fixture authors\nPermission fixture\n```\n";
  async function file(path, text) {
    await mkdir(dirname(path), { recursive: true });
    await writeFile(path, text, "utf8");
  }
  await file(
    join(dirname(data.metadata.packages[1].manifest_path), "NOTICE"),
    body,
  );
  await file(join(dirname(mpl.manifest_path), "NOTICE.txt"), body);
  await mkdir(dirname(missing.manifest_path), { recursive: true });
  const npm = data.npm.MIT[0];
  npm.name = "@radix-ui/react-dialog";
  npm.versions = ["1.1.23", "1.3.1"];
  npm.paths.unshift(join(directory, "npm-v2"));
  // 两个 react-dialog 版本与同一项目的 radix-ui 分发包使用相同的 MIT 原文。
  const license = await readFile(
    new URL("../node_modules/radix-ui/LICENSE", import.meta.url),
    "utf8",
  );
  for (const [index, version] of npm.versions.toReversed().entries()) {
    await file(
      join(npm.paths[index], "package.json"),
      JSON.stringify({ name: npm.name, version, license: "MIT" }),
    );
    await file(join(npm.paths[index], "licence.md"), license);
  }
  const tree = "host v1.0.0\nmissing-text v1.0.0\nlocal-vendor v1.0.0\n";
  const fullTree = `${tree}normal v1.0.0\noption-ext v1.0.0\n`;
  const result = await generateNotices(data, fullTree, directory);
  assert.equal(result.groups, 2);
  assert.equal(result.packages, 5);
  assert.equal(result.mpl.length, 1);
  assert.deepEqual(
    result.missing.map((pkg) => pkg.name),
    ["missing-text", "normal", "option-ext"],
  );
  assert.equal(result.markdown.split("Permission fixture").length - 1, 1);
  assert.ok(result.markdown.includes(`\`\`\`\`text\n${body}\n\`\`\`\``));
  assert.match(result.markdown, /@radix-ui\/react-dialog@1\.1\.23/);
  assert.match(result.markdown, /@radix-ui\/react-dialog@1\.3\.1/);
  assert.equal(result.markdown.split(license.trim()).length - 1, 1);
  assert.match(
    result.markdown,
    /https:\/\/crates.io\/crates\/option-ext\/1.0.0/,
  );
  assert.match(
    result.markdown,
    /缺许可正文[\s\S]*missing-text@1.0.0 \| MIT \| 从上游补/,
  );
  assert.doesNotMatch(
    result.markdown,
    /builder@|test-helper@|local-vendor@|host@|macro@|macro-child@/,
  );
  assert.equal(
    (await generateNotices(data, fullTree, directory)).markdown,
    result.markdown,
  );
  await t.test("notices: REUSE LICENSES files provide bodies", async () => {
    const reuseData = structuredClone(data);
    const path = join(directory, "registry/reuse");
    const reuse = rustPackage("quick-xml", path);
    reuse.version = "0.42.0";
    reuse.id = packageId(reuse);
    addRust(reuseData, reuse);
    // quick-xml 与随仓 calamine 的 MIT 原文摘要相同。
    const mit = await readFile(
      new URL("../vendor/calamine/LICENSE-MIT.md", import.meta.url),
      "utf8",
    );
    await file(join(path, "LICENSES/MIT.txt"), mit);
    await file(
      join(path, "nested/licenses/ignored.txt"),
      "lowercase directory body\n",
    );
    const generated = await generateNotices(
      reuseData,
      `${tree}quick-xml v0.42.0\n`,
      directory,
    );
    assert.equal(generated.groups, 2);
    assert.deepEqual(generated.missing.map(packageId), ["missing-text@1.0.0"]);
    assert.ok(generated.markdown.includes(mit.trim()));
    assert.doesNotMatch(generated.markdown, /lowercase directory body/);
  });
  await t.test("notices: headings alone never supply a license", async () => {
    for (const level of [1, 2, 3, 4]) {
      const generated = await generateNotices(
        {
          ...data,
          notices: `${"#".repeat(level)} missing-text 1.0.0 — LICENSE`,
        },
        tree,
        directory,
      );
      assert.deepEqual(generated.missing.map(packageId), [
        "missing-text@1.0.0",
      ]);
      assert.deepEqual(generated.covered, []);
    }
  });
  await t.test("notices: approved release sections", async (t) => {
    const declared = structuredClone(data);
    const expected = ["react-remove-scroll-bar@2.3.8"];
    const npm = {
      name: "react-remove-scroll-bar",
      versions: ["2.3.8"],
      paths: [join(directory, "scroll-bar")],
      license: "MIT",
    };
    declared.npm.MIT.push(npm);
    await file(
      join(npm.paths[0], "package.json"),
      JSON.stringify({
        name: npm.name,
        license: npm.license,
        version: "2.3.8",
      }),
    );
    let declaredTree = tree;
    for (const [name, version] of [
      ["alloc-stdlib", "0.3.0"],
      ["ts-rs", "12.0.1"],
      ["webview2-com-sys", "0.39.1"],
      ["webview2-com", "0.39.1"],
    ]) {
      const path = join(directory, "registry", name);
      await mkdir(path);
      const pkg = rustPackage(
        name,
        path,
        name === "alloc-stdlib" ? "BSD-3-Clause" : "MIT",
      );
      pkg.version = version;
      pkg.id = packageId(pkg);
      addRust(declared, pkg);
      expected.push(pkg.id);
      declaredTree += `${name} v${version}\n`;
    }
    const notices = (
      await readFile(
        new URL("../THIRD_PARTY_NOTICES.md", import.meta.url),
        "utf8",
      )
    ).replaceAll("\r\n", "\n");
    const generated = await generateNotices(
      { ...declared, notices: notices.replaceAll("\n", "\r\n") },
      declaredTree,
      directory,
    );
    assert.deepEqual(generated.covered.map(packageId), expected);
    assert.deepEqual(generated.missing.map(packageId), ["missing-text@1.0.0"]);
    assert.match(
      generated.markdown,
      /\| npm: react-remove-scroll-bar@2\.3\.8 .*THIRD_PARTY_NOTICES\.md/,
    );
    const heading = notices.indexOf("### react-remove-scroll-bar ");
    const body = notices.indexOf("```text", heading);
    const end = notices.indexOf("\n```", body);
    const next = notices.indexOf("### alloc-stdlib ", end);
    for (const [reason, invalid] of [
      ["missing body", notices.slice(0, body) + notices.slice(next)],
      ["truncated text", notices.slice(0, end - 1) + notices.slice(end)],
      [
        "changed version",
        notices.replace(
          "### react-remove-scroll-bar 2.3.8",
          "### react-remove-scroll-bar 2.3.80",
        ),
      ],
    ]) {
      await t.test(reason, async () => {
        const result = await generateNotices(
          { ...declared, notices: invalid },
          declaredTree,
          directory,
        );
        assert.deepEqual(result.covered.map(packageId), expected.slice(1));
        assert.deepEqual(result.missing.map(packageId), [
          expected[0],
          "missing-text@1.0.0",
        ]);
      });
    }
  });
  await t.test("notices: versions and heading levels must match", async () => {
    const upgraded = structuredClone(data);
    const upgradedMissing = upgraded.metadata.packages.find(
      (pkg) => pkg.name === missing.name,
    );
    upgradedMissing.version = "1.0.1";
    for (const notices of [
      "### missing-text 1.0.0 — LICENSE",
      "missing-text 1.0.1 — LICENSE",
      "##### missing-text 1.0.1 — LICENSE",
    ]) {
      const generated = await generateNotices(
        { ...upgraded, notices },
        tree.replace("missing-text v1.0.0", "missing-text v1.0.1"),
        directory,
      );
      assert.deepEqual(generated.missing.map(packageId), [
        "missing-text@1.0.1",
      ]);
      assert.deepEqual(generated.covered, []);
      assert.match(
        generated.markdown,
        /由仓库 THIRD_PARTY_NOTICES\.md 提供正文的包[\s\S]*\| 无 \| — \| — \|/,
      );
    }
  });
  for (const [label, name, version, notices] of [
    ["name suffix", "sys", "1.0.0", "### webview2-com-sys 1.0.0 — LICENSE"],
    ["name prefix", "missing-text", "1.0.0", "### xmissing-text 1.0.0"],
    ["version prefix", "missing-text", "1.0.1", "### missing-text 1.0.10"],
  ]) {
    await t.test(`notices: headings reject ${label} matches`, async () => {
      const exact = structuredClone(data);
      const target = exact.metadata.packages.find(
        (pkg) => pkg.name === missing.name,
      );
      target.name = name;
      target.version = version;
      exact.notices = notices;
      const output = await generateNotices(
        exact,
        tree.replace("missing-text v1.0.0", `${name} v${version}`),
        directory,
      );
      assert.deepEqual(output.missing.map(packageId), [`${name}@${version}`]);
      assert.deepEqual(output.covered, []);
    });
  }
  await t.test("notices: empty scoped npm heading", async () => {
    const scoped = structuredClone(data);
    const npm = {
      name: "@scope/name",
      versions: ["1.0.0"],
      paths: [join(directory, "scoped-package")],
      license: "MIT",
    };
    scoped.npm.MIT.push(npm);
    await file(
      join(npm.paths[0], "package.json"),
      JSON.stringify({
        name: npm.name,
        license: npm.license,
        version: "1.0.0",
      }),
    );
    scoped.notices = "### @scope/name 1.0.0 — LICENSE";
    const output = await generateNotices(scoped, tree, directory);
    assert.deepEqual(output.covered, []);
    assert.deepEqual(output.missing.map(packageId), [
      "@scope/name@1.0.0",
      "missing-text@1.0.0",
    ]);
    assert.match(output.markdown, /\| npm: @scope\/name@1\.0\.0 \| MIT \|/);
  });
  await file(join(dirname(missing.manifest_path), "UNLICENSE"), "\n");
  await assert.rejects(
    generateNotices(data, tree, directory),
    /无法解析.*许可正文/,
  );
});

async function createWorkspaceRepoFixture(t, { withRootLicense = true } = {}) {
  const parent = resolve("Temp/test/check-licenses/workspace-license-tests");
  await mkdir(parent, { recursive: true });
  const canonicalParent = await realpath(parent);
  assert.equal(canonicalParent, parent);
  const repoRoot = await realpath(await mkdtemp(join(parent, "repo-")));
  assert.equal(dirname(repoRoot), parent);
  t.after(async () => {
    assert.equal(dirname(await realpath(repoRoot)), parent);
    await rm(repoRoot, { recursive: true });
  });
  const deskbaseRoot = join(repoRoot, "dushan-deskbase");
  await mkdir(join(deskbaseRoot, "src-tauri"), { recursive: true });
  await mkdir(join(deskbaseRoot, "crates/backend"), { recursive: true });
  const rootLicense = join(repoRoot, "LICENSE");
  if (withRootLicense) {
    await writeFile(rootLicense, "MIT License\n", "utf8");
  }
  const data = fixture(deskbaseRoot);
  const host = data.metadata.packages[0];
  const member = addRust(
    data,
    rustPackage("deskbase-backend", join(deskbaseRoot, "crates/backend")),
  );
  member.source = null;
  data.metadata.workspace_members.push(member.id);
  return { repoRoot, deskbaseRoot, rootLicense, data, host, member };
}

test("L1: workspace member crates with MIT license pass", async (t) => {
  const { deskbaseRoot, data } = await createWorkspaceRepoFixture(t);
  assert.deepEqual(scanLicenses(data, deskbaseRoot, []), []);
});

test("L1: workspace member crates must declare MIT", async (t) => {
  const { deskbaseRoot, data, member } = await createWorkspaceRepoFixture(t);
  for (const license of [null, "", "ISC", "MIT OR ISC", "GPL-3.0-only"]) {
    member.license = license;
    const violations = scanLicenses(data, deskbaseRoot, []);
    assert.equal(violations.length, 1);
    assert.equal(violations[0].rule, "L1");
    assert.equal(violations[0].package, packageId(member));
    assert.match(violations[0].message, /MIT/);
  }
});

test("L1: workspace member crate whose root LICENSE target is missing fails", async (t) => {
  const { deskbaseRoot, rootLicense, data, host, member } =
    await createWorkspaceRepoFixture(t, { withRootLicense: false });
  const violations = scanLicenses(data, deskbaseRoot, []);
  assert.deepEqual(
    violations.map((v) => [v.rule, v.package]),
    [
      ["L1", packageId(member)],
      ["L1", "dushan-deskbase@0.1.0"],
      ["L1", packageId(host)],
    ],
  );
  for (const violation of violations) {
    assert.ok(violation.message.includes(rootLicense));
  }
  assert.ok(violations[0].message.includes(member.name));
  assert.ok(violations[1].message.includes("dushan-deskbase"));
  assert.ok(violations[2].message.includes(host.name));
});

test("L1: workspace member crate whose root LICENSE is a symlink or directory fails", async (t) => {
  const { repoRoot, deskbaseRoot, rootLicense, data, member } =
    await createWorkspaceRepoFixture(t, { withRootLicense: false });
  const otherFile = join(repoRoot, "OTHER_LICENSE");
  await writeFile(otherFile, "Other license\n", "utf8");
  await symlink(otherFile, rootLicense);
  const symlinkViolations = scanLicenses(data, deskbaseRoot, []);
  assert.equal(symlinkViolations.length, 3);
  assert.ok(
    symlinkViolations.every(
      (v) => v.rule === "L1" && v.message.includes(rootLicense),
    ),
  );
  assert.ok(symlinkViolations.some((v) => v.message.includes(member.name)));
  assert.ok(
    symlinkViolations.some((v) => v.message.includes("dushan-deskbase")),
  );
  await rm(rootLicense);
  await mkdir(rootLicense);
  const dirViolations = scanLicenses(data, deskbaseRoot, []);
  assert.equal(dirViolations.length, 3);
  assert.ok(
    dirViolations.every(
      (v) => v.rule === "L1" && v.message.includes(rootLicense),
    ),
  );
});

test("licenses: vendor crates still use their own SPDX rules", async (t) => {
  const { deskbaseRoot, data } = await createWorkspaceRepoFixture(t);
  const vendorPkg = addRust(
    data,
    rustPackage("vendored-crate", join(deskbaseRoot, "vendor/vendored-crate")),
  );
  vendorPkg.source = null;
  assert.deepEqual(scanLicenses(data, deskbaseRoot, []), []);

  vendorPkg.license = null;
  vendorPkg.license_file = "../../../LICENSE";
  const missingSpdx = scanLicenses(data, deskbaseRoot, []);
  assert.equal(missingSpdx.length, 1);
  assert.equal(missingSpdx[0].rule, "L1");
  assert.equal(missingSpdx[0].package, packageId(vendorPkg));

  vendorPkg.license = "GPL-3.0-only";
  const disallowedSpdx = scanLicenses(data, deskbaseRoot, []);
  assert.equal(disallowedSpdx.length, 1);
  assert.equal(disallowedSpdx[0].rule, "L2");
  assert.equal(disallowedSpdx[0].package, packageId(vendorPkg));

  data.metadata.workspace_members.push(vendorPkg.id);
  const vendorListedInWorkspace = scanLicenses(data, deskbaseRoot, []);
  assert.equal(vendorListedInWorkspace.length, 1);
  assert.equal(vendorListedInWorkspace[0].rule, "L2");
  assert.equal(vendorListedInWorkspace[0].package, packageId(vendorPkg));
});

const clsxLicense = new URL("../node_modules/clsx/license", import.meta.url);
const clsxPackage = { name: "clsx", version: "2.1.1", license: "MIT" };

async function createNoticeValidationFixture(t, manifest = clsxPackage) {
  const { name, version, license } = manifest;
  const parent = resolve("Temp/test/check-licenses/notice-validation-tests");
  await mkdir(parent, { recursive: true });
  const canonicalParent = await realpath(parent);
  assert.equal(canonicalParent, parent);
  const directory = await realpath(await mkdtemp(join(parent, "case-")));
  assert.equal(dirname(directory), parent);
  t.after(async () => {
    assert.equal(dirname(await realpath(directory)), parent);
    await rm(directory, { recursive: true, force: true });
  });
  const host = rustPackage("host", join(directory, "src-tauri"));
  host.source = null;
  const pkgDir = join(directory, "pkg-demo");
  await mkdir(pkgDir, { recursive: true });
  await writeFile(
    join(pkgDir, "package.json"),
    JSON.stringify(manifest),
    "utf8",
  );
  const data = {
    vendor: [],
    notices: "",
    manifest: {
      name: "dushan-deskbase",
      version: "0.1.0",
      license: "MIT",
    },
    metadata: {
      packages: [host],
      workspace_members: [host.id],
      resolve: { nodes: [{ id: host.id, deps: [] }] },
    },
    npm: {
      [license]: [{ name, versions: [version], paths: [pkgDir], license }],
    },
  };
  return { directory, pkgDir, data, tree: "host v1.0.0\n" };
}

for (const [label, path, change] of [
  ["title only", "LICENSE", () => "MIT License"],
  ["unrelated document", "LICENSE.md", () => "Release instructions"],
  ["last character lost", "license", (text) => text.trimEnd().slice(0, -1)],
  ["unrelated example", "examples/unrelated/LICENSE", (text) => text],
  ["nested REUSE", "examples/LICENSES/MIT.txt", (text) => text],
  ["changed grant", "LICENSE", (text) => text.replace("granted", "refused")],
  ["wrong REUSE identifier", "LICENSES/Apache-2.0.txt", (text) => text],
  ["another component", "LICENSE-LIBM-MIT", (text) => text],
]) {
  test(`notices: ${label} does not cover a known release`, async (t) => {
    const { directory, pkgDir, data, tree } =
      await createNoticeValidationFixture(t);
    const body = await readFile(clsxLicense, "utf8");
    const file = join(pkgDir, path);
    await mkdir(dirname(file), { recursive: true });
    await writeFile(file, change(body));
    const result = await generateNotices(data, tree, directory);
    assert.deepEqual(result.missing.map(packageId), ["clsx@2.1.1"]);
    assert.deepEqual(result.covered, []);
    assert.equal(result.groups, 0);
  });
}

test("notices: an approved body is bound to its package, version and declared license", async (t) => {
  const { directory, pkgDir, data, tree } =
    await createNoticeValidationFixture(t);
  await writeFile(join(pkgDir, "LICENSE"), await readFile(clsxLicense));
  for (const change of [
    { name: "unknown" },
    { version: "2.1.2" },
    { license: "ISC" },
  ]) {
    const manifest = { ...clsxPackage, ...change };
    const { name, version, license } = manifest;
    await writeFile(join(pkgDir, "package.json"), JSON.stringify(manifest));
    const npm = {
      [license]: [{ name, versions: [version], paths: [pkgDir], license }],
    };
    const result = await generateNotices({ ...data, npm }, tree, directory);
    assert.deepEqual(result.missing.map(packageId), [packageId(manifest)]);
  }
  await assert.rejects(
    generateNotices(data, tree, directory),
    /clsx@2\.1\.1.*package\.json/,
  );
});

test("notices: one complete license cannot hide a missing or truncated companion", async (t) => {
  const manifest = {
    name: "@tauri-apps/api",
    version: "2.12.4",
    license: "Apache-2.0 OR MIT",
  };
  const { directory, pkgDir, data, tree } = await createNoticeValidationFixture(
    t,
    manifest,
  );
  const files = new URL("../node_modules/@tauri-apps/api/", import.meta.url);
  await writeFile(
    join(pkgDir, "LICENSE-MIT"),
    await readFile(new URL("LICENSE-MIT", files)),
  );
  const single = await generateNotices(data, tree, directory);
  assert.deepEqual(single.missing.map(packageId), [packageId(manifest)]);
  const apache = await readFile(new URL("LICENSE-APACHE-2.0", files), "utf8");
  const path = join(pkgDir, "LICENSE-APACHE-2.0");
  await writeFile(path, apache.trimEnd().slice(0, -1));
  const truncated = await generateNotices(data, tree, directory);
  assert.deepEqual(truncated.missing.map(packageId), [packageId(manifest)]);
  await writeFile(path, apache);
  const complete = await generateNotices(data, tree, directory);
  assert.deepEqual(complete.missing, []);
  assert.equal(complete.groups, 2);
});

test("notices: an upstream pointer and an Apache notice require their full approved sections", async (t) => {
  const manifest = {
    name: "streamdown",
    version: "2.7.0",
    license: "Apache-2.0",
  };
  const { directory, pkgDir, data, tree } = await createNoticeValidationFixture(
    t,
    manifest,
  );
  const path = join(directory, "sqlx-core");
  const sql = rustPackage("sqlx-core", path, "MIT OR Apache-2.0");
  sql.version = "0.9.0";
  sql.id = packageId(sql);
  addRust(data, sql);
  await mkdir(path);
  for (const file of ["LICENSE-MIT", "LICENSE-APACHE"]) {
    await writeFile(join(path, file), `../${file}\n`);
  }
  const notice = await readFile(
    new URL("../node_modules/streamdown/LICENSE", import.meta.url),
    "utf8",
  );
  await writeFile(join(pkgDir, "LICENSE"), notice);
  const release = `${tree}sqlx-core v0.9.0\n`;
  const expected = [packageId(manifest), sql.id];
  const incomplete = await generateNotices(data, release, directory);
  assert.deepEqual(incomplete.missing.map(packageId), expected);
  assert.equal(incomplete.groups, 0);
  data.notices = await readFile(
    new URL("../THIRD_PARTY_NOTICES.md", import.meta.url),
    "utf8",
  );
  const complete = await generateNotices(data, release, directory);
  assert.deepEqual(complete.covered.map(packageId), expected);
  assert.deepEqual(complete.missing, []);
  await writeFile(join(pkgDir, "LICENSE"), notice.trimEnd().slice(0, -1));
  await writeFile(join(path, "LICENSE-MIT"), "../LICENSE");
  const altered = await generateNotices(data, release, directory);
  assert.deepEqual(altered.missing.map(packageId), expected);
});

test("notices: a bundled component is identified separately and cannot cover its parent", async (t) => {
  const manifest = {
    name: "typescript",
    version: "7.0.2",
    license: "Apache-2.0",
  };
  const { directory, pkgDir, data, tree } = await createNoticeValidationFixture(
    t,
    manifest,
  );
  const component = "vendor/vscode-jsonrpc/License.txt";
  const file = join(pkgDir, component);
  await mkdir(dirname(file), { recursive: true });
  await writeFile(
    file,
    await readFile(
      new URL(`../node_modules/typescript/${component}`, import.meta.url),
    ),
  );
  const linked = join(directory, "installed-typescript");
  await symlink(pkgDir, linked, "junction");
  data.npm[manifest.license][0].paths = [linked];
  const alone = await generateNotices(data, tree, directory);
  assert.deepEqual(alone.missing.map(packageId), [packageId(manifest)]);
  assert.ok(alone.markdown.includes(`附带组件：${component}`));
  await writeFile(
    join(pkgDir, "LICENSE"),
    await readFile(
      new URL("../node_modules/typescript/LICENSE", import.meta.url),
    ),
  );
  const full = await generateNotices(data, tree, directory);
  assert.deepEqual(full.missing, []);
  assert.equal(full.groups, 2);
  await writeFile(file, "MIT License");
  await assert.rejects(
    generateNotices(data, tree, directory),
    /typescript@7\.0\.2.*license-text.*vscode-jsonrpc/,
  );
});

test("notices: package with only NOTICE is reported as missing license text", async (t) => {
  const { directory, pkgDir, data, tree } =
    await createNoticeValidationFixture(t);
  await writeFile(
    join(pkgDir, "NOTICE"),
    "Attribution notice without license text.\n",
    "utf8",
  );
  const result = await generateNotices(data, tree, directory);
  assert.deepEqual(result.missing.map(packageId), ["clsx@2.1.1"]);
  assert.deepEqual(result.covered, []);
  assert.match(result.markdown, /Attribution notice without license text\./);
});

for (const file of [
  "LICENSES/NOTICE",
  "LICENSES/NOTICE.txt",
  "LICENSES/README.txt",
  "LICENSES/MIT.js",
  "license-check.js",
  "LICENSE.spdx",
]) {
  test(`notices: ${file} cannot replace a license`, async (t) => {
    const { directory, pkgDir, data, tree } =
      await createNoticeValidationFixture(t);
    const path = join(pkgDir, file);
    await mkdir(dirname(path), { recursive: true });
    const text = await readFile(clsxLicense, "utf8");
    await writeFile(path, text);
    const result = await generateNotices(data, tree, directory);
    assert.deepEqual(result.missing.map(packageId), ["clsx@2.1.1"]);
    assert.deepEqual(result.covered, []);
    if (file.includes("NOTICE")) assert.ok(result.markdown.includes(text));
    else if (file.endsWith(".js") || file.endsWith("README.txt"))
      assert.ok(!result.markdown.includes(text));
  });
}

test("notices: a valid license cannot mask a non-directory LICENSES", async (t) => {
  const { directory, pkgDir, data, tree } =
    await createNoticeValidationFixture(t);
  await writeFile(join(pkgDir, "LICENSE"), await readFile(clsxLicense));
  await writeFile(join(pkgDir, "LICENSES"), "Not a directory\n");
  await assert.rejects(
    generateNotices(data, tree, directory),
    /clsx@2\.1\.1.*file-type.*LICENSES/,
  );
});

test("notices: valid NOTICE with broken LICENSE symlink or LICENSE directory fails with package and stage", async (t) => {
  const brokenFixture = await createNoticeValidationFixture(t);
  await writeFile(
    join(brokenFixture.pkgDir, "NOTICE"),
    "Valid attribution notice.\n",
    "utf8",
  );
  await symlink(
    join(brokenFixture.directory, "nonexistent-license-target"),
    join(brokenFixture.pkgDir, "LICENSE"),
    process.platform === "win32" ? "junction" : "file",
  );
  await assert.rejects(
    generateNotices(
      brokenFixture.data,
      brokenFixture.tree,
      brokenFixture.directory,
    ),
    /clsx@2\.1\.1.*stat/,
  );

  const dirFixture = await createNoticeValidationFixture(t);
  await writeFile(
    join(dirFixture.pkgDir, "NOTICE"),
    "Valid attribution notice.\n",
    "utf8",
  );
  await mkdir(join(dirFixture.pkgDir, "LICENSE"));
  await assert.rejects(
    generateNotices(dirFixture.data, dirFixture.tree, dirFixture.directory),
    /clsx@2\.1\.1.*file-type/,
  );
});

test("notices: package with full LICENSE and NOTICE text succeeds with zero missing", async (t) => {
  const { directory, pkgDir, data, tree } =
    await createNoticeValidationFixture(t);
  await writeFile(
    join(pkgDir, "LICENSE"),
    (await readFile(clsxLicense, "utf8")).replaceAll(/\r?\n/g, "\r\n"),
    "utf8",
  );
  await writeFile(join(pkgDir, "NOTICE"), "Demo attribution notice.\n", "utf8");
  const result = await generateNotices(data, tree, directory);
  assert.deepEqual(result.missing, []);
  assert.deepEqual(result.covered, []);
  assert.equal(result.groups, 2);
  assert.match(result.markdown, /Permission is hereby granted/);
  assert.match(result.markdown, /Demo attribution notice\./);
});

test("L1: own package.json must declare MIT", async (t) => {
  const { deskbaseRoot, data } = await createWorkspaceRepoFixture(t);
  assert.deepEqual(scanLicenses(data, deskbaseRoot, []), []);

  for (const badLicense of [
    undefined,
    "",
    "ISC",
    "SEE LICENSE IN ../LICENSE",
  ]) {
    const mutated = structuredClone(data);
    mutated.manifest.license = badLicense;
    const violations = scanLicenses(mutated, deskbaseRoot, []);
    assert.equal(
      violations.length,
      1,
      `expected 1 violation for ${JSON.stringify(badLicense)}: ${JSON.stringify(violations)}`,
    );
    assert.equal(violations[0].rule, "L1");
    assert.equal(violations[0].package, "dushan-deskbase@0.1.0");
  }
});
