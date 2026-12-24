const DEFAULT_MAX_LENGTH = 120;
const BLOCK_SELECTOR =
  'address, article, aside, blockquote, br, dd, div, dl, dt, figcaption, figure, footer, h1, h2, h3, h4, h5, h6, header, hr, li, main, nav, ol, p, pre, section, table, td, th, tr, ul';
const IGNORED_SELECTOR = 'script, style, noscript, template';

export function extractNotificationSummary(
  html: string,
  maxLength = DEFAULT_MAX_LENGTH,
): string {
  if (!html || maxLength <= 0) return '';

  const doc = new DOMParser().parseFromString(html, 'text/html');
  const body = doc.body;
  if (!body) {
    throw new Error('通知摘要解析失败：HTML 文档缺少正文节点');
  }

  for (const element of body.querySelectorAll(IGNORED_SELECTOR)) {
    element.remove();
  }
  for (const element of body.querySelectorAll(BLOCK_SELECTOR)) {
    element.after(doc.createTextNode(' '));
  }

  const rawText = body.textContent;
  if (typeof rawText !== 'string') {
    throw new Error('通知摘要解析失败：未能读取正文文本');
  }
  const text = rawText.replaceAll(/\s+/g, ' ').trim();
  if (!text) return '';

  const characters = [...text];
  if (characters.length <= maxLength) return text;
  return `${characters.slice(0, maxLength).join('').trimEnd()}…`;
}
