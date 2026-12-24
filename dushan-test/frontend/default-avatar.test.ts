import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { preferences } from '@vben/preferences';

import { describe, expect, it, vi } from 'vitest';

import { overridesPreferences } from '../../dushan-frontend/apps/web-ele/src/preferences';

const startup = vi.hoisted(() => ({
  bootstrap: vi.fn(),
}));

vi.mock('@vben/preferences', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@vben/preferences')>();
  return {
    ...actual,
    initPreferences: async () => {
      actual.updatePreferences({
        app: {
          defaultAvatar:
            'https://unpkg.com/@vbenjs/static-source@0.1.7/source/avatar-v1.webp',
        },
      });
    },
  };
});

vi.mock('../../dushan-frontend/apps/web-ele/src/bootstrap', () => ({
  bootstrap: startup.bootstrap,
}));

describe('默认头像本地静态资源配置', () => {
  it('偏好配置指向本地默认头像 SVG 且不含外链，且静态文件存在合法', () => {
    const defaultAvatar = overridesPreferences.app?.defaultAvatar ?? '';
    expect(defaultAvatar).toMatch(/\/default-avatar\.svg$/);
    expect(defaultAvatar).not.toMatch(/^https?:\/\//i);
    expect(defaultAvatar).not.toContain('unpkg.com');

    const svgPath = resolve(
      import.meta.dirname,
      '../../dushan-frontend/apps/web-ele/public/default-avatar.svg',
    );
    expect(existsSync(svgPath)).toBe(true);

    const svg = readFileSync(svgPath, 'utf8');
    expect(new TextEncoder().encode(svg).length).toBeLessThan(10 * 1024);
    const parsed = new DOMParser().parseFromString(svg, 'image/svg+xml');
    expect(parsed.querySelector('parsererror')).toBeNull();
    expect(parsed.documentElement.getAttribute('viewBox')).not.toBeNull();
    expect(
      parsed.querySelector('script, image, text, foreignObject'),
    ).toBeNull();
    expect(svg).not.toMatch(/(?:href|onload|onclick)\s*=/i);
    expect(svg).not.toContain('unpkg.com');
  });

  it('应用启动时用本地默认头像覆盖旧缓存中的 unpkg 外链', async () => {
    startup.bootstrap.mockImplementation(
      async () => preferences.app.defaultAvatar,
    );

    await import('../../dushan-frontend/apps/web-ele/src/main');

    await vi.waitFor(() => expect(startup.bootstrap).toHaveBeenCalledOnce());
    const resolved = await startup.bootstrap.mock.results[0]?.value;
    expect(resolved).toMatch(/\/default-avatar\.svg$/);
    expect(resolved).not.toContain('unpkg.com');
  });
});
