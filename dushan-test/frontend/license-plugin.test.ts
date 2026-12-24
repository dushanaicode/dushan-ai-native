// @vitest-environment node

import type { Plugin } from 'vite';

import {
  mkdir,
  mkdtemp,
  readFile,
  rm,
  symlink,
  writeFile,
} from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { afterEach, assert, describe, expect, it, vi } from 'vitest';

import {
  loadApplicationPlugins,
  loadLibraryPlugins,
} from '../../dushan-frontend/internal/vite-config/src/plugins';
import { viteLicensePlugin } from '../../dushan-frontend/internal/vite-config/src/plugins/license';

const repoRoot = fileURLToPath(new URL('../../', import.meta.url));

const installed = resolve(
  repoRoot,
  'dushan-frontend/apps/web-ele/node_modules',
);
const tempDirs: string[] = [];

async function createTempDir() {
  const dir = await mkdtemp(join(tmpdir(), 'dushan-license-plugin-'));
  tempDirs.push(dir);
  return dir;
}

async function writeJson(filePath: string, data: unknown) {
  await writeFile(filePath, `${JSON.stringify(data, null, 2)}\n`, 'utf8');
}

function resolveGenerateBundleHandler(plugin: Plugin) {
  const hook = plugin.generateBundle;
  if (typeof hook === 'function') {
    return hook;
  }
  if (hook && typeof hook === 'object' && typeof hook.handler === 'function') {
    return hook.handler;
  }
  throw new TypeError('vite:license 缺少 generateBundle 处理器');
}

async function createMinimalRepoFixture(options?: {
  appLicense?: string;
  licenseContent?: null | string;
  noticesContent?: null | string;
}) {
  const tempRepoRoot = await createTempDir();
  const frontendWorkspaceRoot = join(tempRepoRoot, 'dushan-frontend');
  const appRoot = join(frontendWorkspaceRoot, 'apps', 'web-ele');
  const nodeModulesDir = join(frontendWorkspaceRoot, 'node_modules');

  await mkdir(join(appRoot, 'src'), { recursive: true });
  await mkdir(nodeModulesDir, { recursive: true });
  await writeFile(
    join(frontendWorkspaceRoot, 'pnpm-lock.yaml'),
    'lockfileVersion: 9\n',
  );
  await writeJson(join(appRoot, 'package.json'), {
    description: 'Dushan Console',
    homepage: 'https://github.com/dushanaicode/dushan-ai-native',
    license: options?.appLicense ?? 'MIT',
    name: '@vben/web-ele',
    version: '5.7.0',
  });

  if (options?.licenseContent !== null) {
    const licenseText =
      options?.licenseContent ??
      (await readFile(resolve(repoRoot, 'LICENSE'), 'utf8'));
    await writeFile(join(tempRepoRoot, 'LICENSE'), licenseText, 'utf8');
  }

  if (options?.noticesContent !== null) {
    const content =
      options?.noticesContent ??
      (await readFile(resolve(repoRoot, 'THIRD-PARTY-NOTICES'), 'utf8'));
    await writeFile(
      join(tempRepoRoot, 'THIRD-PARTY-NOTICES'),
      content,
      'utf8',
    );
  }

  return { appRoot, frontendWorkspaceRoot, nodeModulesDir, tempRepoRoot };
}

afterEach(async () => {
  while (tempDirs.length > 0) {
    const dir = tempDirs.pop();
    if (dir) {
      await rm(dir, { force: true, recursive: true });
    }
  }
});

describe('viteLicensePlugin 第三方许可声明', () => {
  it('复制根 LICENSE 到产物、提取 Vben MIT 全文并输出依赖正文，且在入口头注明双许可来源', async () => {
    const { appRoot, frontendWorkspaceRoot, nodeModulesDir } =
      await createMinimalRepoFixture();
    const expectedRootLicense = await readFile(
      resolve(repoRoot, 'LICENSE'),
      'utf8',
    );

    const vue = await readFile(join(installed, 'vue/LICENSE'), 'utf8');
    const designer = await readFile(
      join(installed, '@form-create/designer/LICENSE'),
      'utf8',
    );
    const vueUse = await readFile(
      join(installed, '@vueuse/core/LICENSE'),
      'utf8',
    );
    const jsqr = await readFile(join(installed, 'jsqr/LICENSE'), 'utf8');

    // 1. 普通包（将被两个模块、file URL 及 query 重复引用，验证去重与排序）
    const zetaDir = join(nodeModulesDir, 'vue');
    await mkdir(join(zetaDir, 'dist'), { recursive: true });
    await writeJson(join(zetaDir, 'package.json'), {
      license: 'MIT',
      name: 'vue',
      version: '3.5.34',
    });
    await writeFile(join(zetaDir, 'LICENSE'), vue, 'utf8');
    await writeFile(
      join(zetaDir, 'license-check.js'),
      'export const fake = 1;',
    );
    await writeFile(join(zetaDir, 'dist', 'a.js'), 'export const a = 1;\n');
    await writeFile(join(zetaDir, 'dist', 'b.js'), 'export const b = 2;\n');

    // 2. scoped 包只读取根 LICENSE.md 和 NOTICE，跳过子目录元数据及无关链接
    const alphaDir = join(nodeModulesDir, '@form-create', 'designer');
    await mkdir(join(alphaDir, 'es'), { recursive: true });
    await mkdir(join(alphaDir, 'licenses'), { recursive: true });
    await writeJson(join(alphaDir, 'package.json'), {
      license: 'MIT',
      name: '@form-create/designer',
      version: '3.4.0',
    });
    await writeJson(join(alphaDir, 'es', 'package.json'), { type: 'module' });
    await writeFile(join(alphaDir, 'LICENSE.md'), designer, 'utf8');
    await writeFile(
      join(alphaDir, 'NOTICE'),
      'Alpha Core Notice: Includes work developed by Alpha Team.\n',
      'utf8',
    );
    await symlink(
      join(alphaDir, 'licenses'),
      join(alphaDir, 'notice-dir-link'),
      'junction',
    );
    await writeFile(
      join(alphaDir, 'es', 'index.mjs'),
      'export const alpha = true;\n',
    );

    // 3. 同名不同版本（模拟 pnpm .pnpm 目录布局）
    const dupV1Dir = join(
      nodeModulesDir,
      '.pnpm',
      '@vueuse+core@13.9.0',
      'node_modules',
      '@vueuse/core',
    );
    const dupV2Dir = join(
      nodeModulesDir,
      '.pnpm',
      '@vueuse+core@14.3.0',
      'node_modules',
      '@vueuse/core',
    );
    await mkdir(dupV1Dir, { recursive: true });
    await mkdir(dupV2Dir, { recursive: true });
    await writeJson(join(dupV1Dir, 'package.json'), {
      license: 'MIT',
      name: '@vueuse/core',
      version: '13.9.0',
    });
    await writeFile(join(dupV1Dir, 'LICENSE.txt'), vueUse, 'utf8');
    await writeFile(join(dupV1Dir, 'index.js'), 'export const v = 1;\n');
    await writeJson(join(dupV2Dir, 'package.json'), {
      license: 'MIT',
      name: '@vueuse/core',
      version: '14.3.0',
    });
    await writeFile(join(dupV2Dir, 'LICENSE.txt'), vueUse, 'utf8');
    await writeFile(join(dupV2Dir, 'index.js'), 'export const v = 2;\n');

    // 4. 通过 asset originalFileNames 纳入的第三方包（同时验证英式拼写 LICENCE.md）
    const assetFontDir = join(nodeModulesDir, 'jsqr');
    await mkdir(assetFontDir, { recursive: true });
    await writeJson(join(assetFontDir, 'package.json'), {
      license: 'Apache-2.0',
      name: 'jsqr',
      version: '1.4.0',
    });
    await writeFile(join(assetFontDir, 'LICENCE.md'), jsqr, 'utf8');
    await writeFile(join(assetFontDir, 'font.woff2'), 'dummy');

    // 5. 内部 workspace 包（经由 node_modules 软链到 packages/，声明 MIT 许可），不得当作第三方 npm 包
    const internalPkgDir = join(
      frontendWorkspaceRoot,
      'packages',
      'internal-pkg',
    );
    await mkdir(internalPkgDir, { recursive: true });
    await writeJson(join(internalPkgDir, 'package.json'), {
      license: 'MIT',
      name: '@vben/internal-pkg',
      version: '5.7.0',
    });
    await writeFile(join(internalPkgDir, 'index.ts'), 'export const ws = 1;\n');
    await mkdir(join(nodeModulesDir, '@vben'), { recursive: true });
    await symlink(
      internalPkgDir,
      join(nodeModulesDir, '@vben', 'internal-pkg'),
      'junction',
    );

    const appEntryFile = join(appRoot, 'src', 'main.ts');
    await writeFile(appEntryFile, 'console.log("app");\n');

    const plugin = (await viteLicensePlugin(appRoot)) as Plugin;
    expect(plugin).toBeDefined();
    expect(plugin.apply).toBe('build');

    const emitFile = vi.fn();
    const bundle: Record<string, any> = {
      'jse/index-main.js': {
        code: 'console.log("entry");',
        fileName: 'jse/index-main.js',
        isEntry: true,
        moduleIds: [
          '\0vite/preload-helper.js',
          appEntryFile,
          join(nodeModulesDir, '@vben', 'internal-pkg', 'index.ts'),
          join(zetaDir, 'dist', 'a.js'),
          pathToFileURL(join(zetaDir, 'dist', 'a.js')).href,
          `${join(zetaDir, 'dist', 'b.js')}?used`,
          `${join(alphaDir, 'es', 'index.mjs')}?vue&type=script`,
        ],
        modules: {
          [join(zetaDir, 'dist', 'a.js')]: { renderedLength: 10 },
          [join(dupV1Dir, 'index.js')]: { renderedLength: 10 },
        },
        type: 'chunk',
      },
      'js/vendor.js': {
        code: 'console.log("vendor");',
        fileName: 'js/vendor.js',
        isEntry: false,
        moduleIds: [
          join(zetaDir, 'dist', 'a.js'),
          join(dupV1Dir, 'index.js'),
          join(dupV2Dir, 'index.js'),
        ],
        modules: {},
        type: 'chunk',
      },
      'woff2/font.woff2': {
        fileName: 'woff2/font.woff2',
        originalFileNames: [join(assetFontDir, 'font.woff2')],
        source: 'dummy',
        type: 'asset',
      },
    };

    const handler = resolveGenerateBundleHandler(plugin);
    await handler.call(
      { emitFile } as never,
      {} as never,
      bundle as never,
      false,
    );

    // 断言入口 chunk 声明 dushan-ai-native 自有许可与上游 MIT 来源
    const entryCode: string = bundle['jse/index-main.js'].code;
    expect(entryCode).toContain('dushan-ai-native');
    expect(entryCode).toContain('Version: 5.7.0');
    expect(entryCode).toContain('Copyright (c) 2026 渡山 (DuShan)');
    expect(entryCode).toContain('License: MIT (see /LICENSE)');
    expect(entryCode).toContain(
      'Based on Vue Vben Admin (MIT) — see /THIRD_PARTY_LICENSES.txt',
    );
    expect(entryCode).not.toContain('Copyright (C) 2024 Vben');
    expect(entryCode).not.toContain('ann.vben@gmail.com');
    expect(entryCode).toContain('console.log("entry");');

    // 非入口 chunk 不注入入口头
    expect(bundle['js/vendor.js'].code).toBe('console.log("vendor");');

    // 断言产物根目录同时生成 LICENSE 与 THIRD_PARTY_LICENSES.txt
    expect(emitFile).toHaveBeenCalledTimes(2);
    const emittedAssets = emitFile.mock.calls.map((call) => call[0]);
    const emittedLicense = emittedAssets.find(
      (asset) => asset?.fileName === 'LICENSE',
    );
    const emittedNotices = emittedAssets.find(
      (asset) => asset?.fileName === 'THIRD_PARTY_LICENSES.txt',
    );
    expect(emittedLicense).toEqual({
      fileName: 'LICENSE',
      source: expectedRootLicense,
      type: 'asset',
    });
    expect(emittedNotices).toMatchObject({
      fileName: 'THIRD_PARTY_LICENSES.txt',
      type: 'asset',
    });

    const output = String(emittedNotices.source);

    // 开头含自有条款说明与完整的 Vben MIT 许可全文
    expect(output).toContain('采用 MIT 许可证，完整条款见同目录 LICENSE');
    expect(output).toContain('@vben/web-ele');
    expect(output).toContain('5.7.0');
    expect(output).toContain(
      'License: MIT (see repository root THIRD-PARTY-NOTICES)',
    );
    expect(output).toContain('Copyright (c) 2024-present, Vben');
    expect(output).toContain(
      'Permission is hereby granted, free of charge, to any person obtaining a copy',
    );
    expect(output).not.toContain('dushan-frontend/LICENSE');

    // 按包名排序（同名按版本升序）
    const orderedMarkers = [
      'Package: @form-create/designer\nVersion: 3.4.0',
      'Package: @vueuse/core\nVersion: 13.9.0',
      'Package: @vueuse/core\nVersion: 14.3.0',
      'Package: jsqr\nVersion: 1.4.0',
      'Package: vue\nVersion: 3.5.34',
    ];
    let lastIndex = -1;
    for (const marker of orderedMarkers) {
      const idx = output.indexOf(marker);
      expect(idx, `缺少条目：${marker}`).toBeGreaterThan(lastIndex);
      lastIndex = idx;
    }

    // 同一个包的多个入口只列一次，两个版本各自带完整正文。
    expect(output.match(/Package: vue\nVersion: 3\.5\.34/g)).toHaveLength(1);
    expect(output.match(/Package: @vueuse\/core\n/g)).toHaveLength(2);
    for (const body of [vue, designer, jsqr]) {
      expect(output).toContain(body.replaceAll('\r\n', '\n').trim());
    }
    expect(output.split(vueUse.replaceAll('\r\n', '\n').trim())).toHaveLength(
      3,
    );
    expect(output).toContain(
      'Alpha Core Notice: Includes work developed by Alpha Team.',
    );
    expect(output).not.toContain('包内未附许可证文件');
    expect(output).not.toContain('未声明');
    expect(output).not.toContain('export const fake');

    // 不包含虚拟模块、应用自身或 workspace 内部包
    expect(output).not.toContain('Package: @vben/internal-pkg');
    expect(output).not.toContain('preload-helper');
  });

  it('第三方依赖缺少许可声明、缺少许可正文、仅有 NOTICE 或许可正文为空时中止构建', async () => {
    // 1. 既缺 license 字段又缺许可证文件
    const missingAllFixture = await createMinimalRepoFixture();
    const missingAllDir = join(missingAllFixture.nodeModulesDir, 'missing-all');
    await mkdir(missingAllDir, { recursive: true });
    await writeJson(join(missingAllDir, 'package.json'), {
      name: 'missing-all',
      version: '0.1.0',
    });
    await writeFile(join(missingAllDir, 'index.js'), 'export const y = 2;\n');
    const missingAllPlugin = (await viteLicensePlugin(
      missingAllFixture.appRoot,
    )) as Plugin;
    const emitMissingAll = vi.fn();
    await expect(
      resolveGenerateBundleHandler(missingAllPlugin).call(
        { emitFile: emitMissingAll } as never,
        {} as never,
        {
          'js/vendor.js': {
            code: '',
            fileName: 'js/vendor.js',
            isEntry: false,
            moduleIds: [join(missingAllDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/missing-all@0\.1\.0.*metadata/);
    expect(emitMissingAll).not.toHaveBeenCalled();

    // 2. 有 license 字段但包内无许可正文文件
    const noLicFileFixture = await createMinimalRepoFixture();
    const noLicFileDir = join(
      noLicFileFixture.nodeModulesDir,
      'no-license-file',
    );
    await mkdir(noLicFileDir, { recursive: true });
    await writeJson(join(noLicFileDir, 'package.json'), {
      license: 'ISC',
      name: 'no-license-file',
      version: '0.5.0',
    });
    await writeFile(join(noLicFileDir, 'index.js'), 'export const x = 1;\n');
    const noLicFilePlugin = (await viteLicensePlugin(
      noLicFileFixture.appRoot,
    )) as Plugin;
    const emitNoLicFile = vi.fn();
    await expect(
      resolveGenerateBundleHandler(noLicFilePlugin).call(
        { emitFile: emitNoLicFile } as never,
        {} as never,
        {
          'js/vendor.js': {
            code: '',
            fileName: 'js/vendor.js',
            isEntry: false,
            moduleIds: [join(noLicFileDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/no-license-file@0\.5\.0.*license-text/);
    expect(emitNoLicFile).not.toHaveBeenCalled();

    // 3. 包内只有 NOTICE 文件、没有 LICENSE 正文文件
    const noticeOnlyFixture = await createMinimalRepoFixture();
    const noticeOnlyDir = join(noticeOnlyFixture.nodeModulesDir, 'notice-only');
    await mkdir(noticeOnlyDir, { recursive: true });
    await writeJson(join(noticeOnlyDir, 'package.json'), {
      license: 'Apache-2.0',
      name: 'notice-only',
      version: '1.0.0',
    });
    await writeFile(
      join(noticeOnlyDir, 'NOTICE'),
      'Notice attribution only.\n',
      'utf8',
    );
    await writeFile(join(noticeOnlyDir, 'index.js'), 'export const n = 1;\n');
    const noticeOnlyPlugin = (await viteLicensePlugin(
      noticeOnlyFixture.appRoot,
    )) as Plugin;
    const emitNoticeOnly = vi.fn();
    await expect(
      resolveGenerateBundleHandler(noticeOnlyPlugin).call(
        { emitFile: emitNoticeOnly } as never,
        {} as never,
        {
          'js/vendor.js': {
            code: '',
            fileName: 'js/vendor.js',
            isEntry: false,
            moduleIds: [join(noticeOnlyDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/notice-only@1\.0\.0.*license-text/);
    expect(emitNoticeOnly).not.toHaveBeenCalled();

    // 4. 包内 LICENSE 文件为空白文本
    const emptyLicenseFixture = await createMinimalRepoFixture();
    const emptyLicenseDir = join(
      emptyLicenseFixture.nodeModulesDir,
      'empty-license',
    );
    await mkdir(emptyLicenseDir, { recursive: true });
    await writeJson(join(emptyLicenseDir, 'package.json'), {
      license: 'MIT',
      name: 'empty-license',
      version: '1.0.0',
    });
    await writeFile(join(emptyLicenseDir, 'LICENSE'), '   \n\t\n', 'utf8');
    await writeFile(join(emptyLicenseDir, 'index.js'), 'export const e = 1;\n');
    const emptyLicensePlugin = (await viteLicensePlugin(
      emptyLicenseFixture.appRoot,
    )) as Plugin;
    const emitEmptyLicense = vi.fn();
    await expect(
      resolveGenerateBundleHandler(emptyLicensePlugin).call(
        { emitFile: emitEmptyLicense } as never,
        {} as never,
        {
          'js/vendor.js': {
            code: '',
            fileName: 'js/vendor.js',
            isEntry: false,
            moduleIds: [join(emptyLicenseDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/empty-license@1\.0\.0.*license-text/);
    expect(emitEmptyLicense).not.toHaveBeenCalled();
  });

  it.each([
    ['仅标题', 'LICENSE', () => 'MIT License'],
    ['无关文件', 'LICENSE.md', () => 'Release instructions'],
    ['删去末字', 'LICENSE', (text: string) => text.trimEnd().slice(0, -1)],
    [
      '等长篡改',
      'LICENSE',
      (text: string) => text.replace('granted', 'refused'),
    ],
    ['嵌套示例', 'examples/unrelated/LICENSE', (text: string) => text],
    ['嵌套 REUSE', 'examples/LICENSES/MIT.txt', (text: string) => text],
    ['错误许可名', 'LICENSES/Apache-2.0.txt', (text: string) => text],
  ] as const)('已知依赖不能用%s替代许可正文', async (_, name, change) => {
    const { appRoot, nodeModulesDir } = await createMinimalRepoFixture();
    const dir = join(nodeModulesDir, 'vue');
    const file = join(dir, name);
    await mkdir(dirname(file), { recursive: true });
    await writeJson(join(dir, 'package.json'), {
      license: 'MIT',
      name: 'vue',
      version: '3.5.34',
    });
    await writeFile(
      file,
      change(await readFile(join(installed, 'vue/LICENSE'), 'utf8')),
    );
    const plugin = (await viteLicensePlugin(appRoot)) as Plugin;
    const emitFile = vi.fn();
    await expect(
      resolveGenerateBundleHandler(plugin).call(
        { emitFile } as never,
        {} as never,
        {
          'vendor.js': { moduleIds: [join(dir, 'index.js')], type: 'chunk' },
        } as never,
        false,
      ),
    ).rejects.toThrow(/vue@3\.5\.34.*license-text/);
    expect(emitFile).not.toHaveBeenCalled();
  });

  it('根 REUSE 正文须与包名、版本和许可声明同时匹配', async () => {
    const { appRoot, nodeModulesDir } = await createMinimalRepoFixture();
    const dir = join(nodeModulesDir, 'vue');
    await mkdir(join(dir, 'LICENSES'), { recursive: true });
    const body = await readFile(join(installed, 'vue/LICENSE'), 'utf8');
    await writeFile(
      join(dir, 'LICENSES/MIT.txt'),
      body.replaceAll(/\r?\n/g, '\r\n'),
    );
    const plugin = (await viteLicensePlugin(appRoot)) as Plugin;
    const emitFile = vi.fn();
    const generate = () =>
      resolveGenerateBundleHandler(plugin).call(
        { emitFile } as never,
        {} as never,
        {
          'vendor.js': { moduleIds: [join(dir, 'index.js')], type: 'chunk' },
        } as never,
        false,
      );
    const manifest = { license: 'MIT', name: 'vue', version: '3.5.34' };
    for (const change of [
      { version: '3.5.35' },
      { name: 'unknown' },
      { license: 'ISC' },
    ]) {
      await writeJson(join(dir, 'package.json'), { ...manifest, ...change });
      await expect(generate()).rejects.toThrow(/license-text/);
      expect(emitFile).not.toHaveBeenCalled();
    }
    await writeJson(join(dir, 'package.json'), manifest);
    await generate();
    expect(emitFile).toHaveBeenCalledWith(
      expect.objectContaining({
        source: expect.stringContaining(body.replaceAll('\r\n', '\n').trim()),
      }),
    );
  });

  it('按 dijkstrajs 的 MIT 声明保留原文并附上完整授权条款', async () => {
    const { appRoot } = await createMinimalRepoFixture();
    const app = createRequire(resolve(installed, '../package.json'));
    const dir = dirname(
      createRequire(app.resolve('qrcode')).resolve('dijkstrajs/package.json'),
    );
    const body = await readFile(join(dir, 'LICENSE.md'), 'utf8');
    const plugin = (await viteLicensePlugin(appRoot)) as Plugin;
    const emitFile = vi.fn();
    await resolveGenerateBundleHandler(plugin).call(
      { emitFile } as never,
      {} as never,
      {
        'vendor.js': { moduleIds: [join(dir, 'index.js')], type: 'chunk' },
      } as never,
      false,
    );
    const output = emitFile.mock.calls.find(
      ([file]) => file.fileName === 'THIRD_PARTY_LICENSES.txt',
    );
    assert.isDefined(output);
    const section = output[0].source.split('Package: dijkstrajs\n')[1];
    expect(section).toContain(body.replaceAll('\r\n', '\n').trim());
    expect(section).toContain('Permission is hereby granted, free of charge');
    expect(section).toContain('OTHER DEALINGS IN THE SOFTWARE.');
    expect(section).not.toContain('Vben');
  });

  it.each([
    ['license-check.js', 'license-text'],
    ['license-check.txt', 'license-text'],
    ['LICENSE.spdx', 'license-text'],
    ['LICENSES/NOTICE', 'license-text'],
    ['LICENSE', 'file-type'],
    ['NOTICE.md', 'file-type'],
  ])('候选项 %s 无效时中止构建且不发布残缺清单', async (name, stage) => {
    const { appRoot, nodeModulesDir } = await createMinimalRepoFixture();
    const dir = join(nodeModulesDir, 'vue');
    const file = join(dir, name);
    const body = await readFile(join(installed, 'vue/LICENSE'), 'utf8');
    await mkdir(dirname(file), { recursive: true });
    await writeJson(join(dir, 'package.json'), {
      license: 'MIT',
      name: 'vue',
      version: '3.5.34',
    });
    if (stage === 'file-type') {
      await writeFile(join(dir, 'LICENSE-MIT.txt'), body);
      await mkdir(file);
    } else {
      await writeFile(file, body);
    }
    const plugin = (await viteLicensePlugin(appRoot)) as Plugin;
    const emitFile = vi.fn();
    await expect(
      resolveGenerateBundleHandler(plugin).call(
        { emitFile } as never,
        {} as never,
        {
          'vendor.js': {
            moduleIds: [join(dir, 'index.js')],
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(new RegExp('vue@3\\.5\\.34.*' + stage));
    expect(emitFile).not.toHaveBeenCalled();
  });

  it('缺少根 THIRD-PARTY-NOTICES 或根 LICENSE、自有包许可无效或上游许可原文小节被截断/替换时中止构建', async () => {
    // 1. 缺少根 THIRD-PARTY-NOTICES（即便前端目录残留 LICENSE 或同名 THIRD-PARTY-NOTICES 也必须失败）
    const missingNotices = await createMinimalRepoFixture({
      noticesContent: null,
    });
    const validNoticesContent = await readFile(
      resolve(repoRoot, 'THIRD-PARTY-NOTICES'),
      'utf8',
    );
    await writeFile(
      join(missingNotices.frontendWorkspaceRoot, 'LICENSE'),
      'MIT License\n\nCopyright (c) 2024-present, Vben\n',
      'utf8',
    );
    await writeFile(
      join(missingNotices.frontendWorkspaceRoot, 'THIRD-PARTY-NOTICES'),
      validNoticesContent,
      'utf8',
    );
    await writeFile(
      join(missingNotices.appRoot, 'THIRD-PARTY-NOTICES'),
      validNoticesContent,
      'utf8',
    );
    const missingPlugin = (await viteLicensePlugin(
      missingNotices.appRoot,
    )) as Plugin;
    const emitMissing = vi.fn();
    await expect(
      resolveGenerateBundleHandler(missingPlugin).call(
        { emitFile: emitMissing } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/THIRD-PARTY-NOTICES/);
    expect(emitMissing).not.toHaveBeenCalled();

    // 2. 缺少仓库根 LICENSE 或为空白时中止构建
    const missingRootLicense = await createMinimalRepoFixture({
      licenseContent: null,
    });
    const missingRootLicensePlugin = (await viteLicensePlugin(
      missingRootLicense.appRoot,
    )) as Plugin;
    const emitMissingRootLicense = vi.fn();
    await expect(
      resolveGenerateBundleHandler(missingRootLicensePlugin).call(
        { emitFile: emitMissingRootLicense } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/LICENSE/);
    expect(emitMissingRootLicense).not.toHaveBeenCalled();

    const emptyRootLicense = await createMinimalRepoFixture({
      licenseContent: '   \n',
    });
    const emptyRootLicensePlugin = (await viteLicensePlugin(
      emptyRootLicense.appRoot,
    )) as Plugin;
    const emitEmptyRootLicense = vi.fn();
    await expect(
      resolveGenerateBundleHandler(emptyRootLicensePlugin).call(
        { emitFile: emitEmptyRootLicense } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/LICENSE/);
    expect(emitEmptyRootLicense).not.toHaveBeenCalled();

    // 3. 脱离前端工作区（缺少 pnpm-lock.yaml）时即使当前目录放有 THIRD-PARTY-NOTICES 也必须直接抛错
    const orphanAppDir = await createTempDir();
    await writeJson(join(orphanAppDir, 'package.json'), {
      license: 'MIT',
      name: '@vben/orphan-app',
      version: '1.0.0',
    });
    await writeFile(
      join(orphanAppDir, 'THIRD-PARTY-NOTICES'),
      validNoticesContent,
      'utf8',
    );
    const orphanPlugin = (await viteLicensePlugin(orphanAppDir)) as Plugin;
    const emitOrphan = vi.fn();
    await expect(
      resolveGenerateBundleHandler(orphanPlugin).call(
        { emitFile: emitOrphan } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/pnpm-lock\.yaml/);
    expect(emitOrphan).not.toHaveBeenCalled();

    // 4. THIRD-PARTY-NOTICES 缺少 Vue Vben Admin 小节
    const missingSection = await createMinimalRepoFixture({
      noticesContent:
        '# THIRD-PARTY-NOTICES\n\n## 1. Other Library\n\n```text\nMIT\n```\n',
    });
    const sectionPlugin = (await viteLicensePlugin(
      missingSection.appRoot,
    )) as Plugin;
    const emitSection = vi.fn();
    await expect(
      resolveGenerateBundleHandler(sectionPlugin).call(
        { emitFile: emitSection } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/Vue Vben Admin/);
    expect(emitSection).not.toHaveBeenCalled();

    // 5. Vue Vben Admin 小节正文被错误替换为非 Vben MIT 原文
    const wrongText = await createMinimalRepoFixture({
      noticesContent:
        '# THIRD-PARTY-NOTICES\n\n## 1. Vue Vben Admin\n\n```text\nMIT License\nCopyright (c) 2026 渡山 (DuShan)\n```\n',
    });
    const wrongTextPlugin = (await viteLicensePlugin(
      wrongText.appRoot,
    )) as Plugin;
    const emitWrong = vi.fn();
    await expect(
      resolveGenerateBundleHandler(wrongTextPlugin).call(
        { emitFile: emitWrong } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/Vue Vben Admin/);
    expect(emitWrong).not.toHaveBeenCalled();

    // 6. Vue Vben Admin 小节正文被截断（仅保留局部片段）也必须中止构建
    const truncatedText = await createMinimalRepoFixture({
      noticesContent: [
        '## 1. Vue Vben Admin',
        '```text',
        'MIT License',
        'Copyright (c) 2024-present, Vben',
        'Permission is hereby granted',
        '```',
      ].join('\n'),
    });
    const truncatedPlugin = (await viteLicensePlugin(
      truncatedText.appRoot,
    )) as Plugin;
    const emitTruncated = vi.fn();
    await expect(
      resolveGenerateBundleHandler(truncatedPlugin).call(
        { emitFile: emitTruncated } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/Vue Vben Admin/);
    expect(emitTruncated).not.toHaveBeenCalled();

    // 7. 自有应用包或工作区内部包未声明 MIT 许可时中止构建
    const badAppFixture = await createMinimalRepoFixture({
      appLicense: 'ISC',
    });
    const badAppPlugin = (await viteLicensePlugin(
      badAppFixture.appRoot,
    )) as Plugin;
    const emitBadApp = vi.fn();
    await expect(
      resolveGenerateBundleHandler(badAppPlugin).call(
        { emitFile: emitBadApp } as never,
        {} as never,
        {} as never,
        false,
      ),
    ).rejects.toThrow(/@vben\/web-ele@5\.7\.0.*own-license/);
    expect(emitBadApp).not.toHaveBeenCalled();

    const badInternalFixture = await createMinimalRepoFixture();
    const badInternalDir = join(
      badInternalFixture.frontendWorkspaceRoot,
      'packages',
      'bad-internal',
    );
    await mkdir(badInternalDir, { recursive: true });
    await writeJson(join(badInternalDir, 'package.json'), {
      license: 'SEE LICENSE IN LICENSE',
      name: '@vben/bad-internal',
      version: '5.7.0',
    });
    await writeFile(
      join(badInternalDir, 'index.ts'),
      'export const bad = 1;\n',
    );
    await mkdir(join(badInternalFixture.nodeModulesDir, '@vben'), {
      recursive: true,
    });
    await symlink(
      badInternalDir,
      join(badInternalFixture.nodeModulesDir, '@vben', 'bad-internal'),
      'junction',
    );
    const badInternalPlugin = (await viteLicensePlugin(
      badInternalFixture.appRoot,
    )) as Plugin;
    const emitBadInternal = vi.fn();
    await expect(
      resolveGenerateBundleHandler(badInternalPlugin).call(
        { emitFile: emitBadInternal } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [
              join(
                badInternalFixture.nodeModulesDir,
                '@vben',
                'bad-internal',
                'index.ts',
              ),
            ],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/@vben\/bad-internal@5\.7\.0.*own-license/);
    expect(emitBadInternal).not.toHaveBeenCalled();
  });

  it('已识别依赖遇到损坏元数据、无效 file URL、坏包路径或断裂许可符号链接时中止构建且不输出残缺清单', async () => {
    // 1. 损坏的 package.json JSON
    const badJson = await createMinimalRepoFixture();
    const badJsonPkg = join(badJson.nodeModulesDir, 'broken-json');
    await mkdir(badJsonPkg, { recursive: true });
    await writeFile(join(badJsonPkg, 'package.json'), '{ invalid json', 'utf8');
    await writeFile(join(badJsonPkg, 'index.js'), 'export const a = 1;\n');
    const badJsonPlugin = (await viteLicensePlugin(badJson.appRoot)) as Plugin;
    const emitBadJson = vi.fn();
    await expect(
      resolveGenerateBundleHandler(badJsonPlugin).call(
        { emitFile: emitBadJson } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(badJsonPkg, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/JSON\.parse.*broken-json/);
    expect(emitBadJson).not.toHaveBeenCalled();

    // 2. 缺少 package.json 的已识别包
    const noPkgJson = await createMinimalRepoFixture();
    const noPkgDir = join(noPkgJson.nodeModulesDir, 'missing-manifest');
    await mkdir(noPkgDir, { recursive: true });
    await writeFile(join(noPkgDir, 'index.js'), 'export const b = 2;\n');
    const noPkgPlugin = (await viteLicensePlugin(noPkgJson.appRoot)) as Plugin;
    const emitNoPkg = vi.fn();
    await expect(
      resolveGenerateBundleHandler(noPkgPlugin).call(
        { emitFile: emitNoPkg } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(noPkgDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(
      /missing-manifest.*package\.json|package\.json.*missing-manifest/,
    );
    expect(emitNoPkg).not.toHaveBeenCalled();

    // 3. package.json 缺少 name、version 或 license 字段类型错误
    const badFields = await createMinimalRepoFixture();
    const noNameDir = join(badFields.nodeModulesDir, 'nameless-pkg');
    await mkdir(noNameDir, { recursive: true });
    await writeJson(join(noNameDir, 'package.json'), { version: '1.0.0' });
    await writeFile(join(noNameDir, 'index.js'), 'export const c = 3;\n');
    const badFieldsPlugin = (await viteLicensePlugin(
      badFields.appRoot,
    )) as Plugin;
    await expect(
      resolveGenerateBundleHandler(badFieldsPlugin).call(
        { emitFile: vi.fn() } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(noNameDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/name/);

    const noVersionDir = join(badFields.nodeModulesDir, 'versionless-pkg');
    await mkdir(noVersionDir, { recursive: true });
    await writeJson(join(noVersionDir, 'package.json'), {
      license: 'MIT',
      name: 'versionless-pkg',
    });
    await writeFile(join(noVersionDir, 'index.js'), 'export const v = 0;\n');
    await expect(
      resolveGenerateBundleHandler(badFieldsPlugin).call(
        { emitFile: vi.fn() } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(noVersionDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/version/);

    const badLicenseTypeDir = join(
      badFields.nodeModulesDir,
      'bad-license-type',
    );
    await mkdir(badLicenseTypeDir, { recursive: true });
    await writeJson(join(badLicenseTypeDir, 'package.json'), {
      license: 123,
      name: 'bad-license-type',
      version: '1.0.0',
    });
    await writeFile(join(badLicenseTypeDir, 'index.js'), 'export const l = 1;\n');
    await expect(
      resolveGenerateBundleHandler(badFieldsPlugin).call(
        { emitFile: vi.fn() } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(badLicenseTypeDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/license 字段格式无效/);

    // 4. 无效的 file:// URL
    const badUrl = await createMinimalRepoFixture();
    const badUrlPlugin = (await viteLicensePlugin(badUrl.appRoot)) as Plugin;
    await expect(
      resolveGenerateBundleHandler(badUrlPlugin).call(
        { emitFile: vi.fn() } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: ['file://[invalid-host]/node_modules/pkg/index.js'],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/file URL/);

    // 5. node_modules 中不存在的包目录（realpath 失败）
    const ghostPkg = await createMinimalRepoFixture();
    const ghostPlugin = (await viteLicensePlugin(ghostPkg.appRoot)) as Plugin;
    await expect(
      resolveGenerateBundleHandler(ghostPlugin).call(
        { emitFile: vi.fn() } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(ghostPkg.nodeModulesDir, 'ghost-pkg', 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/realpath.*ghost-pkg/);

    // 6. 已识别包内的 LICENSE 为断裂符号链接（stat 失败）
    const brokenLink = await createMinimalRepoFixture();
    const linkPkgDir = join(brokenLink.nodeModulesDir, 'broken-link-pkg');
    await mkdir(linkPkgDir, { recursive: true });
    await writeJson(join(linkPkgDir, 'package.json'), {
      license: 'MIT',
      name: 'broken-link-pkg',
      version: '1.2.3',
    });
    await writeFile(join(linkPkgDir, 'index.js'), 'export const d = 4;\n');
    const danglingTarget = join(
      brokenLink.tempRepoRoot,
      'nonexistent-license-target',
    );
    await symlink(danglingTarget, join(linkPkgDir, 'LICENSE'), 'junction');
    const linkPlugin = (await viteLicensePlugin(brokenLink.appRoot)) as Plugin;
    const emitLink = vi.fn();
    await expect(
      resolveGenerateBundleHandler(linkPlugin).call(
        { emitFile: emitLink } as never,
        {} as never,
        {
          'js/index.js': {
            code: '',
            fileName: 'js/index.js',
            isEntry: false,
            moduleIds: [join(linkPkgDir, 'index.js')],
            modules: {},
            type: 'chunk',
          },
        } as never,
        false,
      ),
    ).rejects.toThrow(/broken-link-pkg@1\.2\.3.*stat/);
    expect(emitLink).not.toHaveBeenCalled();
  });

  it('仅在应用构建配置启用，库构建配置不加载 vite:license', async () => {
    const { appRoot } = await createMinimalRepoFixture();
    const cwdSpy = vi.spyOn(process, 'cwd').mockReturnValue(appRoot);
    try {
      const appPlugins = await loadApplicationPlugins({
        injectMetadata: false,
        isBuild: true,
        license: true,
        mode: 'production',
      });
      const libPlugins = await loadLibraryPlugins({
        dts: false,
        injectMetadata: false,
        isBuild: true,
        mode: 'production',
      });

      const flattenNames = (plugins: unknown[]): string[] =>
        plugins.flatMap((item) => {
          if (Array.isArray(item)) return flattenNames(item);
          if (item && typeof item === 'object' && 'name' in item) {
            return [String((item as { name: unknown }).name)];
          }
          return [];
        });

      expect(flattenNames(appPlugins)).toContain('vite:license');
      expect(flattenNames(libPlugins)).not.toContain('vite:license');
    } finally {
      cwdSpy.mockRestore();
    }
  });
});
