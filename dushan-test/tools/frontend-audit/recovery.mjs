import assert from 'node:assert/strict';
import { createHash, randomUUID } from 'node:crypto';

import {
  normalizeLoopbackOrigin,
  observePageErrors,
  readResponse,
  reason,
  waitWithTimeout,
} from './evidence.mjs';

export const RECOVERABLE_AUTH_CODES = new Set([1_004_003, 1_004_004]);
export const REFRESH_TOKEN_PATH = '/admin-api/system/auth/refresh-token';

// 原请求与刷新后的请求是两个 Playwright 对象。发出时登记顺序，响应时
// 只在内存里关联同一页面、场景、请求内容和本次刷新签发的凭据。
const requests = new WeakMap();
export const requestContext = new WeakMap();
let sequence = 0;

const probes = new Map();

// 标识只用于在发出请求时认领这一次 fetch，页面并行流量不继承探针身份。
export function beginProbe(source, method, url, expectedCode = 0) {
  const marker = randomUUID();
  probes.set(marker, { source, method, url, expectedCode });
  return marker;
}

export function endProbe(marker) {
  probes.delete(marker);
}

// 只有本轮绑定站点的顶层页面能启用观察。关联号只到达 Playwright。
export async function observeReplay(page, siteOrigin) {
  const origin = normalizeLoopbackOrigin(siteOrigin);
  await page.route(`${origin}/admin-api/**`, (route) => {
    const headers = route.request().headers();
    if (!Object.hasOwn(headers, 'x-audit-operation')) return route.fallback();
    delete headers['x-audit-operation'];
    return route.fallback({ headers });
  });
  await page.addInitScript((site) => {
    if (window === window.top && location.origin === site) {
      Object.defineProperty(globalThis, '__observeRequestReplay', { value: true });
    }
  }, origin);
}

export function trackRequest(request, source, scope, inTest, route) {
  const marker = request.headers()['x-audit-probe'];
  const probe = probes.get(marker);
  const matched = probe && probe.method === request.method() && probe.url === request.url();
  if (matched) {
    endProbe(marker);
    source = probe.source;
  }

  const signature = createHash('sha256')
    .update(JSON.stringify([request.url(), request.postData()]))
    .digest('hex');
  const context = {
    id: ++sequence,
    source,
    scope,
    inTest,
    frame: request.frame(),
    signature,
    authorization: request.headers().authorization,
    operation: request.headers()['x-audit-operation'],
  };
  if (matched) {
    context.expected = { ...probe, route, id: context.id };
  }
  requests.set(request, context);
  return source;
}

export function trackResponse(request, record) {
  const context = requests.get(request);
  context.response = ++sequence;
  if (context.expected) {
    const { source, method, route, expectedCode, id } = context.expected;
    delete context.expected;
    if (source === context.source && id === context.id &&
        method === record.method && route === record.route) {
      context.expectedRecord = record;
      context.expectedCode = expectedCode;
    }
  }
  requestContext.set(record, context);
  return context;
}

function sameScope(left, right) {
  return (
    left.source === right.source &&
    left.scope === right.scope &&
    left.inTest === right.inTest &&
    left.frame === right.frame
  );
}

export function assertProbeResponse(http, body, expectedCode) {
  assert.equal(http, 200, '接口 HTTP 状态不符');
  assert.equal(body.code, expectedCode, '接口业务码不符');
}

export function evaluateRecoveryAndFailures(caseCalls) {
  const consumed = new Set();
  const verifiedRefreshes = new Map();
  return caseCalls.filter((call, index) => {
    const original = requestContext.get(call);
    if (original && original.expectedRecord === call && original.expectedCode !== 0) {
      if (consumed.has(original.id)) return true;
      consumed.add(original.id);
      return call.http !== 200 || call.code !== original.expectedCode || call.reason !== reason.business;
    }
    if (
      original && typeof original.operation === 'string' && original.operation.length > 0 &&
      !original.operation.startsWith('retry:') &&
      typeof original.authorization === 'string' &&
      original.authorization.length > 0 &&
      RECOVERABLE_AUTH_CODES.has(call.code) &&
      call.reason === reason.business &&
      call.route !== REFRESH_TOKEN_PATH
    ) {
      // 同号首包出现多次，无法把重试归给唯一的逻辑请求。
      const ambiguous = caseCalls.some((other) => {
        const info = requestContext.get(other);
        return other !== call && info && info.operation === original.operation;
      });
      if (ambiguous) return true;
      const after = caseCalls.slice(index + 1);
      const refresh = after.find((next) => {
        const info = requestContext.get(next);
        return (
          next.route === REFRESH_TOKEN_PATH &&
          next.method === 'POST' &&
          info && sameScope(info, original) &&
          // 并发请求的过期响应可能晚于刷新发出，只共用已证实的同一旧身份刷新。
          (info.id > original.response ||
            (original.id < info.id && original.response < info.response &&
              verifiedRefreshes.get(info) === original.authorization))
        );
      });
      if (refresh && refresh.reason === reason.ok) {
        const rotation = requestContext.get(refresh);
        const retry = after.find((next) => {
          const info = requestContext.get(next);
          return (
            info && info.id > rotation.response &&
            info.retryOf === undefined &&
            sameScope(info, original) &&
            next.method === call.method &&
            next.route === call.route &&
            info.operation === `retry:${original.operation}` &&
            info.signature === original.signature &&
            typeof rotation.issued === 'string' &&
            rotation.issued !== original.authorization &&
            info.authorization === rotation.issued
          );
        });
        if (retry && retry.reason === reason.ok) {
          verifiedRefreshes.set(rotation, original.authorization);
          requestContext.get(retry).retryOf = original.id;
          call.reason = reason.recovered;
          return false;
        }
      }
    }
    if ([reason.ok, reason.binary, reason.recovered].includes(call.reason)) return false;
    return true;
  });
}

export async function observeActor(page, routeFor, origin, expectedUser) {
  await observeReplay(page, origin);
  const calls = [];
  const errors = [];
  const active = new Set();
  const pending = new Set();
  let token;
  observePageErrors(page, (error) => errors.push(error));
  page.on('request', (request) => {
    if (!/^\/(admin-api|app-api|api|weapp-api)\//.test(new URL(request.url()).pathname)) return;
    trackRequest(request, 'actor-ui', 'actor', true, routeFor(new URL(request.url()).pathname));
    active.add(request);
    if (request.headers().authorization) token = request.headers().authorization;
  });
  page.on('requestfinished', (request) => active.delete(request));
  page.on('requestfailed', (request) => {
    if (active.delete(request)) errors.push(reason.network);
  });
  page.on('response', (response) => {
    const request = response.request();
    if (!active.has(request)) return;
    const path = new URL(response.url()).pathname;
    const record = { method: request.method(), route: routeFor(path), http: response.status() };
    const info = trackResponse(request, record);
    calls.push(record);
    const task = readResponse(record, response).then((body) => {
      if (record.reason !== reason.ok) return;
      if (expectedUser && path.endsWith('/auth/get-permission-info') &&
          body.data.user.id !== expectedUser()) {
        record.reason = reason.principal;
        return;
      }
      if (path.endsWith('/auth/login') || path.endsWith('/auth/refresh-token')) {
        if (!body.data || typeof body.data.accessToken !== 'string' || !body.data.accessToken) {
          record.reason = reason.auth;
          return;
        }
        token = `Bearer ${body.data.accessToken}`;
        info.issued = token;
      }
    }).catch(() => { record.reason = reason.unreadable; });
    pending.add(task);
    task.then(() => pending.delete(task));
  });
  return {
    calls,
    errors,
    authorization: () => token,
    async check(timeoutMs = 10_000) {
      const deadline = Date.now() + timeoutMs;
      do {
        const remaining = deadline - Date.now();
        assert.ok(remaining > 0, '受测页面请求等待超时');
        if (pending.size) {
          await waitWithTimeout(Promise.all([...pending]), remaining, '受测页面响应等待超时');
        }
        await page.waitForTimeout(Math.min(150, remaining));
      } while (active.size || pending.size);
      assert.equal(errors.length, 0, '受测页面执行或网络失败');
      assert.equal(evaluateRecoveryAndFailures(calls).length, 0, '受测页面接口失败');
    },
  };
}

export async function closeActor(context, audit, report) {
  if (audit) {
    try {
      await audit.check();
    } catch {
      report('actor-check');
    }
  }
  try {
    await waitWithTimeout(context.close(), 15_000, '受测页面关闭超时');
  } catch {
    report('actor-close');
  }
}
