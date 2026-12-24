import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { createKitTestI18n, withKitI18n } from "../kit.test-support";
import { RichText } from "./rich-text";

function renderKit(ui: ReactNode, language = "zh-CN") {
  const i18n = createKitTestI18n(language);
  i18n.addResource(
    "zh-CN",
    "translation",
    "kit.richText.imagePlaceholder",
    "图片",
  );
  i18n.addResource(
    "zh-CN",
    "translation",
    "kit.richText.imagePlaceholderWithAlt",
    "图片：{{alt}}",
  );
  i18n.addResource(
    "en-US",
    "translation",
    "kit.richText.imagePlaceholder",
    "Image",
  );
  i18n.addResource(
    "en-US",
    "translation",
    "kit.richText.imagePlaceholderWithAlt",
    "Image: {{alt}}",
  );
  return {
    ...render(ui, { wrapper: ({ children }) => withKitI18n(children, i18n) }),
    i18n,
  };
}

test("RichText 正常渲染段落、加粗、列表、表格和代码块且无内联 style", () => {
  const html = [
    "  <p>第一段含<strong>重点</strong>文字。</p>",
    "<ul><li>第一项</li><li>第二项</li></ul>",
    "<ol><li>步骤一</li><li>步骤二</li></ol>",
    "<table><thead><tr><th>名称</th><th>值</th></tr></thead><tbody><tr><td>状态</td><td>正常</td></tr></tbody></table>",
    "<pre><code>const ok = true;</code></pre>",
  ].join("\n");

  const { container } = renderKit(<RichText content={html} />);

  expect(
    container
      .querySelector('[data-slot="rich-text"]')
      ?.getAttribute("data-mode"),
  ).toBe("html");
  expect(container.querySelector("p")?.textContent).toBe("第一段含重点文字。");
  expect(container.querySelector("strong")?.textContent).toBe("重点");
  expect(
    [...container.querySelectorAll("ul > li")].map((el) => el.textContent),
  ).toEqual(["第一项", "第二项"]);
  expect(
    [...container.querySelectorAll("ol > li")].map((el) => el.textContent),
  ).toEqual(["步骤一", "步骤二"]);
  expect(screen.getByRole("table").textContent).toContain("状态");
  expect(container.querySelector("pre code")?.textContent).toBe(
    "const ok = true;",
  );
  expect(container.querySelector("[style]")).toBeNull();
});

test("RichText 过滤 script、事件属性、javascript 地址与危险标签", () => {
  const html = [
    '<p onclick="alert(1)">安全正文</p>',
    "<script>alert(1)</script>",
    '<img src="https://evil.invalid/a.png" alt="恶意图" onerror="alert(2)">',
    '<picture><source srcset="https://evil.invalid/a.webp"><img src="https://evil.invalid/b.png" alt="画幅"></picture>',
    '<a href="javascript:alert(3)">危险链接</a>',
    '<iframe src="https://evil.invalid/frame"></iframe>',
    '<svg onload="alert(4)"><script>alert(5)</script></svg>',
    '<p><span style="background-image:url(https://evil.invalid/bg.png)">样式文字</span></p>',
  ].join("");

  const { container } = renderKit(<RichText content={html} />);

  expect(
    container.querySelector(
      "script,img,source,iframe,svg,a,button,[src],[srcset],[onclick],[onerror],[onload],[style]",
    ),
  ).toBeNull();
  expect(container.textContent).toContain("安全正文");
  expect(container.textContent).toContain("样式文字");
  expect(container.textContent).toContain("危险链接");
  expect(container.textContent).not.toContain("alert(");
  expect(container.textContent).not.toContain("javascript:");
  expect(container.textContent).not.toContain("[blocked]");
});

test("RichText 将远程与相对图片渲染为带 alt 的占位，中英文一致", () => {
  const html =
    '<p><img src="https://example.com/a.png" alt="架构图"><img src="https://example.com/b.png"></p>';

  const zh = renderKit(<RichText content={html} />, "zh-CN");
  expect(zh.container.querySelector("img")).toBeNull();
  expect(
    [
      ...zh.container.querySelectorAll(
        '[data-slot="rich-text-image-placeholder"]',
      ),
    ].map((el) => el.textContent),
  ).toEqual(["图片：架构图", "图片"]);
  zh.unmount();

  const en = renderKit(<RichText content={html} />, "en-US");
  expect(en.container.querySelector("img")).toBeNull();
  expect(
    [
      ...en.container.querySelectorAll(
        '[data-slot="rich-text-image-placeholder"]',
      ),
    ].map((el) => el.textContent),
  ).toEqual(["Image: 架构图", "Image"]);
});

test("RichText 链接只显示文字和地址，不能点击", () => {
  const html = [
    '<p><a href="https://example.com/docs">查看文档</a></p>',
    '<p><a href="https://example.com">https://example.com</a></p>',
    '<p><a href="mailto:ops@example.com">联系运维</a></p>',
  ].join("");

  const { container } = renderKit(<RichText content={html} />);

  expect(container.querySelector("a,button,[href],[role='link']")).toBeNull();
  const links = [
    ...container.querySelectorAll('[data-slot="rich-text-link"]'),
  ].map((el) => el.textContent);
  expect(links).toEqual([
    "查看文档 (https://example.com/docs)",
    "https://example.com",
    "联系运维 (mailto:ops@example.com)",
  ]);
});

test("RichText 纯文本保留换行且不按 Markdown 排版", () => {
  const text = "# 不是标题\n1. 第一条\n2. 第二条\n**不是粗体**\n<100 元>";

  const { container } = renderKit(<RichText content={text} />);

  const root = container.querySelector('[data-slot="rich-text"]');
  expect(root?.getAttribute("data-mode")).toBe("plain");
  expect(root?.className).toContain("whitespace-pre-wrap");
  expect(root?.textContent).toBe(text);
  expect(container.querySelector("h1,ol,ul,strong,p")).toBeNull();
});

test("RichText 正确渲染 E2E-N2 富文本安全验证站内信样本", () => {
  const sample =
    '<p>E2E-N2-富文本安全验证</p><img class="vben-tiptap__image" src="x"><p>正常正文结尾 &lt;img src=x onerror=alert(1)&gt; &lt;script&gt;alert(1)&lt;/script&gt;</p>';

  const { container } = renderKit(<RichText content={sample} />);

  expect(container.querySelector("img,script,[src],[onerror]")).toBeNull();
  const paragraphs = [...container.querySelectorAll("p")].map(
    (el) => el.textContent,
  );
  expect(paragraphs).toEqual([
    "E2E-N2-富文本安全验证",
    "正常正文结尾 <img src=x onerror=alert(1)> <script>alert(1)</script>",
  ]);
  const placeholders = [
    ...container.querySelectorAll('[data-slot="rich-text-image-placeholder"]'),
  ].map((el) => el.textContent);
  expect(placeholders).toEqual(["图片"]);
});
