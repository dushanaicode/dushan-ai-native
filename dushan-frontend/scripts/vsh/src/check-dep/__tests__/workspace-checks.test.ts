import { spawn } from 'node:child_process';
import {
  copyFile,
  mkdir,
  mkdtemp,
  readFile,
  rm,
  writeFile,
} from 'node:fs/promises';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const require = createRequire(import.meta.url);
const currentDir = dirname(fileURLToPath(import.meta.url));
const frontendRoot = resolve(currentDir, '../../../../..');
const knipCli = join(dirname(require.resolve('knip')), '..', 'bin', 'knip.js');
const cspellCli = join(frontendRoot, 'node_modules', 'cspell', 'bin.mjs');

interface CommandResult {
  code: number;
  stderr: string;
  stdout: string;
}

function runNodeCommand(
  args: string[],
  options: {
    cwd: string;
    env?: NodeJS.ProcessEnv;
    timeoutMs?: number;
  },
): Promise<CommandResult> {
  const timeoutMs = options.timeoutMs ?? 90_000;
  return new Promise((resolvePromise, rejectPromise) => {
    const child = spawn(process.execPath, args, {
      cwd: options.cwd,
      env: options.env ?? process.env,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    let stdout = '';
    let stderr = '';
    let settled = false;

    const timer = setTimeout(() => {
      if (settled) {
        return;
      }
      settled = true;
      child.kill();
      rejectPromise(
        new Error(`Command timed out after ${timeoutMs}ms: ${args.join(' ')}`),
      );
    }, timeoutMs);

    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (chunk: string) => {
      stdout += chunk;
    });
    child.stderr.on('data', (chunk: string) => {
      stderr += chunk;
    });

    child.on('error', (error) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      rejectPromise(error);
    });

    child.on('close', (code, signal) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      if (code === null) {
        const signalName = signal === null ? 'unknown' : signal;
        rejectPromise(new Error(`Process terminated by signal ${signalName}`));
        return;
      }
      resolvePromise({
        code,
        stderr,
        stdout,
      });
    });
  });
}

function runShellCommand(
  command: string,
  options: {
    cwd: string;
    env: NodeJS.ProcessEnv;
    timeoutMs?: number;
  },
): Promise<CommandResult> {
  const timeoutMs = options.timeoutMs ?? 15_000;
  return new Promise((resolvePromise, rejectPromise) => {
    const child = spawn(command, {
      cwd: options.cwd,
      env: options.env,
      shell: true,
      stdio: ['ignore', 'pipe', 'pipe'],
      windowsHide: true,
    });

    let stdout = '';
    let stderr = '';
    let settled = false;

    const timer = setTimeout(() => {
      if (settled) {
        return;
      }
      settled = true;
      child.kill();
      rejectPromise(new Error(`Shell command timed out after ${timeoutMs}ms`));
    }, timeoutMs);

    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (chunk: string) => {
      stdout += chunk;
    });
    child.stderr.on('data', (chunk: string) => {
      stderr += chunk;
    });

    child.on('error', (error) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      rejectPromise(error);
    });

    child.on('close', (code, signal) => {
      if (settled) {
        return;
      }
      settled = true;
      clearTimeout(timer);
      if (code === null) {
        const signalName = signal === null ? 'unknown' : signal;
        rejectPromise(new Error(`Process terminated by signal ${signalName}`));
        return;
      }
      resolvePromise({
        code,
        stderr,
        stdout,
      });
    });
  });
}

function stripJsonComments(raw: string): string {
  return raw
    .split(/\r?\n/)
    .filter((line) => !line.trimStart().startsWith('//'))
    .join('\n');
}

async function readWorkspaceKnipConfig(): Promise<Record<string, unknown>> {
  const raw = await readFile(join(frontendRoot, 'knip.jsonc'), 'utf8');
  return JSON.parse(stripJsonComments(raw)) as Record<string, unknown>;
}

describe('workspace dependency check configuration', () => {
  it('passes knip across all workspaces without suppressing templates or binaries', async () => {
    const config = await readWorkspaceKnipConfig();
    expect(config.ignoreBinaries).toBeUndefined();
    expect(config.ignoreWorkspaces).toBeUndefined();

    const result = await runNodeCommand(
      [
        knipCli,
        '--include',
        'dependencies,unlisted,unresolved,binaries',
        '--no-config-hints',
      ],
      { cwd: frontendRoot, timeoutMs: 90_000 },
    );

    expect(result.code).toBe(0);
  }, 100_000);

  it('enforces pnpm in preinstall without calling external npx binaries', async () => {
    const pkg = JSON.parse(
      await readFile(join(frontendRoot, 'package.json'), 'utf8'),
    ) as { scripts: Record<string, string> };
    const preinstall = pkg.scripts.preinstall;
    if (typeof preinstall !== 'string') {
      throw new TypeError('Missing scripts.preinstall in package.json');
    }
    expect(preinstall).not.toContain('only-allow');

    const baseEnv: NodeJS.ProcessEnv = { ...process.env };
    delete baseEnv.npm_config_user_agent;

    const pnpmRun = await runShellCommand(preinstall, {
      cwd: frontendRoot,
      env: {
        ...baseEnv,
        npm_config_user_agent: 'pnpm/10.33.4 npm/? node/v24.11.1',
      },
    });
    expect(pnpmRun.code).toBe(0);

    const npmRun = await runShellCommand(preinstall, {
      cwd: frontendRoot,
      env: {
        ...baseEnv,
        npm_config_user_agent: 'npm/10.9.0 node/v24.11.1',
      },
    });
    expect(npmRun.code).toBe(1);
    expect(npmRun.stderr).toContain('Use pnpm to install dependencies.');

    const unsetRun = await runShellCommand(preinstall, {
      cwd: frontendRoot,
      env: baseEnv,
    });
    expect(unsetRun.code).toBe(1);
    expect(unsetRun.stderr).toContain('Use pnpm to install dependencies.');
  }, 30_000);

  it('still fails when a Nitro alias, VitePress config, or demo import is broken', async () => {
    const config = await readWorkspaceKnipConfig();
    const workspaces = config.workspaces as Record<
      string,
      Record<string, unknown>
    >;
    const mockConfig = workspaces['apps/backend-mock'];
    const docsConfig = workspaces.docs;

    if (!mockConfig || !docsConfig) {
      throw new Error(
        'Missing workspace configs for apps/backend-mock or docs',
      );
    }

    const fixtureRoot = await mkdtemp(join(tmpdir(), 'check-dep-templates-'));
    try {
      await mkdir(join(fixtureRoot, 'api'), { recursive: true });
      await mkdir(join(fixtureRoot, 'utils'), { recursive: true });
      await mkdir(join(fixtureRoot, '.vitepress', 'config'), {
        recursive: true,
      });
      await mkdir(join(fixtureRoot, '.vitepress', 'build'), {
        recursive: true,
      });
      await mkdir(join(fixtureRoot, 'src', 'demos', 'sample'), {
        recursive: true,
      });

      await writeFile(
        join(fixtureRoot, 'package.json'),
        JSON.stringify({
          name: 'template-check-fixture',
          private: true,
          type: 'module',
          devDependencies: {
            vue: '3.5.34',
          },
        }),
      );
      await writeFile(
        join(fixtureRoot, 'utils', 'ok.ts'),
        'export const ok = 1;\n',
      );
      await writeFile(
        join(fixtureRoot, 'api', 'route.ts'),
        "import { ok } from '~/utils/ok';\nexport default ok;\n",
      );
      await writeFile(
        join(fixtureRoot, '.vitepress', 'config', 'index.mts'),
        'export default {};\n',
      );
      await writeFile(
        join(fixtureRoot, '.vitepress', 'build', 'dayjs-loader.mjs'),
        'export {};\n',
      );
      await writeFile(
        join(fixtureRoot, 'src', 'demos', 'sample', 'index.vue'),
        '<script setup lang="ts">\nimport { ref } from \'vue\';\nexport const demo = ref(1);\n</script>\n',
      );

      const mockPaths = mockConfig.paths;
      const docsEntries = docsConfig.entry;
      await writeFile(
        join(fixtureRoot, 'knip.json'),
        JSON.stringify({
          entry: [
            'api/**/*.ts',
            ...(Array.isArray(docsEntries) ? docsEntries : []),
          ],
          oxlint: false,
          paths: mockPaths,
        }),
      );

      const clean = await runNodeCommand(
        [
          knipCli,
          '--include',
          'dependencies,unlisted,unresolved,binaries',
          '--no-config-hints',
        ],
        { cwd: fixtureRoot, timeoutMs: 30_000 },
      );
      expect(clean.code).toBe(0);

      await writeFile(
        join(fixtureRoot, 'api', 'route.ts'),
        "import { broken } from '~/utils/nonexistent';\nexport default broken;\n",
      );
      const brokenAlias = await runNodeCommand(
        [
          knipCli,
          '--include',
          'dependencies,unlisted,unresolved,binaries',
          '--no-config-hints',
        ],
        { cwd: fixtureRoot, timeoutMs: 30_000 },
      );
      expect(brokenAlias.code).toBe(1);
      expect(`${brokenAlias.stdout}\n${brokenAlias.stderr}`).toContain(
        '~/utils/nonexistent',
      );

      await writeFile(
        join(fixtureRoot, 'api', 'route.ts'),
        "import { ok } from '~/utils/ok';\nexport default ok;\n",
      );
      await writeFile(
        join(fixtureRoot, '.vitepress', 'config', 'index.mts'),
        "import { shared } from './missing-shared.mts';\nexport default shared;\n",
      );
      const brokenConfig = await runNodeCommand(
        [
          knipCli,
          '--include',
          'dependencies,unlisted,unresolved,binaries',
          '--no-config-hints',
        ],
        { cwd: fixtureRoot, timeoutMs: 30_000 },
      );
      expect(brokenConfig.code).toBe(1);
      expect(`${brokenConfig.stdout}\n${brokenConfig.stderr}`).toContain(
        './missing-shared.mts',
      );

      await writeFile(
        join(fixtureRoot, '.vitepress', 'config', 'index.mts'),
        'export default {};\n',
      );
      await writeFile(
        join(fixtureRoot, 'src', 'demos', 'sample', 'index.vue'),
        "<script setup lang=\"ts\">\nimport { ref } from 'vue';\nimport { ghost } from './missing-demo-helper';\nexport const demo = ref(ghost);\n</script>\n",
      );
      const brokenDemo = await runNodeCommand(
        [
          knipCli,
          '--include',
          'dependencies,unlisted,unresolved,binaries',
          '--no-config-hints',
        ],
        { cwd: fixtureRoot, timeoutMs: 30_000 },
      );
      expect(brokenDemo.code).toBe(1);
      expect(`${brokenDemo.stdout}\n${brokenDemo.stderr}`).toContain(
        './missing-demo-helper',
      );
    } finally {
      await rm(fixtureRoot, { force: true, recursive: true });
    }
  }, 120_000);
});

describe('workspace spell check configuration', () => {
  it('checks real workspace files and passes with zero unknown words', async () => {
    const result = await runNodeCommand(
      [
        cspellCli,
        'lint',
        '**/*.ts',
        '**/README.md',
        '.changeset/*.md',
        '--no-progress',
      ],
      { cwd: frontendRoot, timeoutMs: 90_000 },
    );

    expect(result.code).toBe(0);
    const checkedMatch = /Files checked:\s*(\d+)/.exec(result.stderr);
    expect(checkedMatch).not.toBeNull();
    expect(Number(checkedMatch?.[1])).toBeGreaterThan(0);
  }, 100_000);

  it('still rejects misspelled words while ignoring workspace-local Temp files', async () => {
    const fixtureRoot = await mkdtemp(join(tmpdir(), 'cspell-config-'));
    try {
      const nestedRoot = join(fixtureRoot, 'Temp', 'workspace');
      await mkdir(join(nestedRoot, 'Temp'), { recursive: true });
      await copyFile(
        join(frontendRoot, 'cspell.json'),
        join(nestedRoot, 'cspell.json'),
      );
      await writeFile(
        join(nestedRoot, 'sample.ts'),
        'export const tehMisspeldIdentifer = 1;\n',
      );
      await writeFile(
        join(nestedRoot, 'Temp', 'scratch.ts'),
        'export const tehMisspeldIdentifer = 1;\n',
      );

      const misspelled = await runNodeCommand(
        [cspellCli, 'lint', '**/*.ts', '--no-config-search', '--no-progress'],
        { cwd: nestedRoot, timeoutMs: 30_000 },
      );

      expect(misspelled.code).toBe(1);
      expect(misspelled.stdout).toContain('sample.ts');
      expect(misspelled.stdout).toContain('Misspeld');
      expect(misspelled.stdout).not.toContain('scratch.ts');

      const ignoredLocalTemp = await runNodeCommand(
        [
          cspellCli,
          'lint',
          'Temp/*.ts',
          '--no-config-search',
          '--no-progress',
          '--no-must-find-files',
        ],
        { cwd: nestedRoot, timeoutMs: 30_000 },
      );

      expect(ignoredLocalTemp.code).toBe(0);
      expect(ignoredLocalTemp.stderr).toContain('Files checked: 0');
    } finally {
      await rm(fixtureRoot, { force: true, recursive: true });
    }
  }, 60_000);
});
