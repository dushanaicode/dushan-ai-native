import {
  createRouter,
  createWebHashHistory,
  createWebHistory,
} from 'vue-router';

import { afterEach, expect, it, vi } from 'vitest';

import {
  isMobileWeb,
  parseQrLoginUrl,
  qrLoginUrl,
  routerBasePath,
} from '../../dushan-frontend/apps/web-ele/src/services/qr-login';

afterEach(() => vi.unstubAllEnvs());

it.each([
  ['Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X)', 5, true],
  ['Mozilla/5.0 (Linux; Android 15)', 5, true],
  ['Mozilla/5.0 (Macintosh; Intel Mac OS X)', 5, true],
  ['Mozilla/5.0 (Macintosh; Intel Mac OS X)', 0, false],
  ['Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 10, false],
])('设备识别 %s', (ua, touches, expected) => {
  expect(isMobileWeb(ua, touches)).toBe(expected);
});

const ticket = 'a'.repeat(43);
it('本机电脑二维码使用配置的手机可访问地址，手机仍只接受本站二维码', () => {
  vi.stubEnv('VITE_APP_QR_LOGIN_ORIGIN', 'http://192.168.1.10:5777');
  const href = `/console/#/auth/qr-scan?ticket=${ticket}`;
  const url = qrLoginUrl(href);
  expect(url).toBe(`http://192.168.1.10:5777${href}`);
  expect(
    parseQrLoginUrl(url, '/console/#/auth/qr-scan', 'http://192.168.1.10:5777'),
  ).toEqual({ ticket });
  expect(() =>
    parseQrLoginUrl(url, '/console/#/auth/qr-scan', 'https://another.example'),
  ).toThrow('invalid QR origin');
});

it('未配置手机入口时沿用当前站点地址', () => {
  vi.stubEnv('VITE_APP_QR_LOGIN_ORIGIN', '');
  expect(qrLoginUrl('/auth/qr-scan')).toBe(
    `${window.location.origin}/auth/qr-scan`,
  );
});
it.each(['/auth/qr-scan', '/console/auth/qr-scan', '/console/#/auth/qr-scan'])(
  '传入完整路径时保留端口及部署目录 %s',
  (href) => {
    const url = qrLoginUrl(
      `${href}?ticket=${ticket}`,
      'https://demo.example:7443',
    );
    expect(url).toBe(`https://demo.example:7443${href}?ticket=${ticket}`);
    expect(parseQrLoginUrl(url, href, 'https://demo.example:7443')).toEqual({
      ticket,
    });
  },
);

it.each([
  `https://evil.example/auth/qr-scan?ticket=${ticket}`,
  `https://demo.example:7443/profile?ticket=${ticket}`,
  `https://demo.example:7443/auth/qr-scan?ticket=${ticket}&ticket=${ticket}`,
  `https://demo.example:7443/auth/qr-scan?ticket=${ticket}&extra=1`,
  `https://demo.example:7443/auth/qr-scan?ticket=short`,
  `https://demo.example:7443/auth/qr-scan?ticket=${'!'.repeat(43)}`,
  `https://demo.example:7443/auth/qr-scan?ticket=${ticket}#fragment`,
  `https://demo.example:7443/auth/qr-scan?ticket=${ticket}&redirect=https://evil.example`,
  `javascript:alert(1)`,
])('拒绝外站、其他路由及非法扫码参数 %s', (url) => {
  expect(() =>
    parseQrLoginUrl(url, '/auth/qr-scan', 'https://demo.example:7443'),
  ).toThrow(/invalid QR/);
});

it.each([
  `https://demo.example/console/?extra=1#/auth/qr-scan?ticket=${ticket}`,
  `https://demo.example/console/#//evil.example/auth/qr-scan?ticket=${ticket}`,
])('拒绝带外层查询或内层跨站的 hash 地址 %s', (url) => {
  expect(() =>
    parseQrLoginUrl(url, '/console/#/auth/qr-scan', 'https://demo.example'),
  ).toThrow(/invalid QR/);
});

it.each([
  ['hash', '/', '/#/auth/qr-scan'],
  ['hash', '/console/', '/console/#/auth/qr-scan'],
  ['history', '/', '/auth/qr-scan'],
  ['history', '/console/', '/console/auth/qr-scan'],
] as const)(
  '真实 %s 路由在基路径 %s 下经 router.resolve 生成与解析均保留部署路径',
  (mode, base, expectedPath) => {
    vi.stubEnv('BASE_URL', base);
    const router = createRouter({
      history:
        mode === 'hash' ? createWebHashHistory(base) : createWebHistory(base),
      routes: [
        {
          name: 'QrLoginScan',
          path: '/auth/qr-scan',
          component: { render: () => null },
        },
      ],
    });
    try {
      const resolvedBase = routerBasePath(router.options.history.base);
      expect(resolvedBase).toBe(base);
      const createdHref = router.resolve({
        name: 'QrLoginScan',
        query: { ticket },
      }).href;
      const scanHref = router.resolve({ name: 'QrLoginScan' }).href;
      const generated = qrLoginUrl(
        createdHref,
        'https://demo.example:7443',
        resolvedBase,
      );
      expect(generated).toBe(
        `https://demo.example:7443${expectedPath}?ticket=${ticket}`,
      );
      expect(
        parseQrLoginUrl(
          generated,
          scanHref,
          'https://demo.example:7443',
          resolvedBase,
        ),
      ).toEqual({ ticket });
      expect(() =>
        parseQrLoginUrl(
          generated,
          scanHref,
          'https://evil.example:7443',
          resolvedBase,
        ),
      ).toThrow('invalid QR origin');
      if (base !== '/') {
        const rootOnlyUrl =
          mode === 'hash'
            ? `https://demo.example:7443/#/auth/qr-scan?ticket=${ticket}`
            : `https://demo.example:7443/auth/qr-scan?ticket=${ticket}`;
        expect(() =>
          parseQrLoginUrl(
            rootOnlyUrl,
            scanHref,
            'https://demo.example:7443',
            resolvedBase,
          ),
        ).toThrow(/invalid QR/);
      }
    } finally {
      router.options.history.destroy();
    }
  },
);

it.each([
  ['带路径的 origin', '#/auth/qr-scan', 'https://demo.example/console', '/'],
  ['外站 href', 'https://evil.example/auth/qr-scan', 'https://demo.example', '/'],
  ['协议相对 href', '//evil.example/auth/qr-scan', 'https://demo.example', '/'],
  ['非法 base', '#/auth/qr-scan', 'https://demo.example', 'console/'],
  ['带查询的 base', '#/auth/qr-scan', 'https://demo.example', '/console?a=1'],
])('拒绝非法生成参数（%s）', (_label, href, origin, base) => {
  expect(() => qrLoginUrl(href, origin, base)).toThrow(/invalid QR/);
});
