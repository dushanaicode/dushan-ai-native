/** UI 入口按设备识别；后端始终按账号会话授权。触屏 Windows PC 不视为手机。 */
export function isMobileWeb(
  userAgent = navigator.userAgent,
  touchPoints = navigator.maxTouchPoints,
) {
  return (
    /Android|iPhone|iPad|iPod/i.test(userAgent) ||
    (/Macintosh/i.test(userAgent) && touchPoints > 1)
  );
}

function normalizeQrBasePath(base: string): string {
  if (
    typeof base !== 'string' ||
    !base.startsWith('/') ||
    base.startsWith('//') ||
    base.includes('?') ||
    base.includes('#') ||
    base.includes('\\')
  ) {
    throw new TypeError('invalid QR base');
  }
  return base.endsWith('/') ? base : `${base}/`;
}

/** 从 Vue Router 历史基路径还原真实部署目录（根为 `/`、子路径如 `/console/`）。 */
export function routerBasePath(historyBase: string): string {
  if (typeof historyBase !== 'string') {
    throw new TypeError('invalid QR base');
  }
  if (historyBase.length === 0) return '/';
  const hashIndex = historyBase.indexOf('#');
  const path = hashIndex === -1 ? historyBase : historyBase.slice(0, hashIndex);
  return normalizeQrBasePath(path.length === 0 ? '/' : path);
}

function resolveQrOrigin(origin: string): URL {
  const originUrl = new URL(origin);
  if (
    (originUrl.protocol !== 'http:' && originUrl.protocol !== 'https:') ||
    originUrl.pathname !== '/' ||
    originUrl.search.length > 0 ||
    originUrl.hash.length > 0 ||
    originUrl.username.length > 0 ||
    originUrl.password.length > 0
  ) {
    throw new TypeError('invalid QR origin');
  }
  return originUrl;
}

function resolveQrHref(href: string, origin: string, base: string): URL {
  const originUrl = resolveQrOrigin(origin);
  const basePath = normalizeQrBasePath(base);
  if (href.startsWith('#/')) {
    return new URL(href, new URL(basePath, originUrl.origin));
  }
  if (!href.startsWith('/') || href.startsWith('//')) {
    throw new TypeError('invalid QR route');
  }
  return new URL(href, originUrl.origin);
}

export function qrLoginUrl(
  href: string,
  origin = import.meta.env.VITE_APP_QR_LOGIN_ORIGIN || window.location.origin,
  base = import.meta.env.BASE_URL,
) {
  return resolveQrHref(href, origin, base).href;
}

export function readQrLoginTicket(params: URLSearchParams) {
  const ticket = params.get('ticket');
  return params.size === 1 && ticket !== null && /^[\w-]{43}$/.test(ticket)
    ? ticket
    : null;
}

export function parseQrLoginUrl(
  value: string,
  scanHref: string,
  origin = window.location.origin,
  base = import.meta.env.BASE_URL,
) {
  const expected = resolveQrHref(scanHref, origin, base);
  const actual = new URL(value);
  if (
    actual.origin !== expected.origin ||
    actual.username.length > 0 ||
    actual.password.length > 0
  )
    throw new Error('invalid QR origin');
  const hashMode = expected.hash.startsWith('#/');
  if (
    hashMode &&
    (actual.pathname !== expected.pathname ||
      actual.search.length > 0 ||
      !actual.hash.startsWith('#/'))
  )
    throw new Error('invalid QR base');
  const target = hashMode
    ? new URL(actual.hash.slice(1), expected.origin)
    : actual;
  const route = hashMode
    ? new URL(expected.hash.slice(1), expected.origin)
    : expected;
  if (
    target.origin !== route.origin ||
    target.pathname !== route.pathname ||
    target.hash.length > 0
  )
    throw new Error('invalid QR route');
  const ticket = readQrLoginTicket(target.searchParams);
  if (ticket === null) throw new Error('invalid QR ticket');
  return { ticket };
}
