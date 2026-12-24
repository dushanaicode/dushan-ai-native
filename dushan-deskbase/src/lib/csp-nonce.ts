const STYLE_NONCE_PLACEHOLDER = "__TAURI_STYLE_NONCE__";

declare global {
  var __webpack_nonce__: string | undefined;
}

/**
 * 读取 Tauri 运行时注入到 `<meta name="csp-nonce">` 的每页随机 `style-src` nonce。
 * 开发模式或测试环境下占位符未被替换时返回 `undefined`。
 */
export function getStyleNonce(): string | undefined {
  if (typeof document === "undefined") {
    return undefined;
  }
  const value = document
    .querySelector('meta[name="csp-nonce"]')
    ?.getAttribute("content")
    ?.trim();
  if (!value || value === STYLE_NONCE_PLACEHOLDER) {
    return undefined;
  }
  return value;
}

/**
 * 将 Tauri 的 `style-src` nonce 同步给 `get-nonce`（`react-style-singleton` / `react-remove-scroll`），
 * 使 Radix 弹层滚动锁定在严格 `style-src 'self'` CSP 下正常生效且不报控制台错误。
 */
export function installStyleNonce(): string | undefined {
  const nonce = getStyleNonce();
  if (nonce) {
    globalThis.__webpack_nonce__ = nonce;
  }
  return nonce;
}
