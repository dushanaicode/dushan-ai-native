import { afterEach, describe, expect, it } from "vitest";
import { getStyleNonce, installStyleNonce } from "./csp-nonce";

afterEach(() => {
  for (const el of document.head.querySelectorAll('meta[name="csp-nonce"]')) {
    el.remove();
  }
  globalThis.__webpack_nonce__ = undefined;
});

function setMeta(content: string) {
  const meta = document.createElement("meta");
  meta.setAttribute("name", "csp-nonce");
  meta.setAttribute("content", content);
  document.head.append(meta);
}

describe("csp-nonce", () => {
  it("缺少 meta 或仍是未替换占位符时返回 undefined 且不写入全局 nonce", () => {
    expect(getStyleNonce()).toBeUndefined();
    expect(installStyleNonce()).toBeUndefined();
    expect(globalThis.__webpack_nonce__).toBeUndefined();

    setMeta("__TAURI_STYLE_NONCE__");
    expect(getStyleNonce()).toBeUndefined();
    expect(installStyleNonce()).toBeUndefined();
    expect(globalThis.__webpack_nonce__).toBeUndefined();
  });

  it("读取 Tauri 替换后的随机 nonce 并写入 __webpack_nonce__", () => {
    setMeta(" 9876543210 ");
    expect(getStyleNonce()).toBe("9876543210");
    expect(installStyleNonce()).toBe("9876543210");
    expect(globalThis.__webpack_nonce__).toBe("9876543210");
  });
});
