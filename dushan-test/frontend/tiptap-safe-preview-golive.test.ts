import type { Editor } from '../../dushan-frontend/packages/effects/plugins/node_modules/@tiptap/vue-3/dist/index.js';
import type { TipTapPreviewProps } from '../../dushan-frontend/packages/effects/plugins/src/tiptap/types';

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { createApp, defineComponent, h, nextTick, reactive } from 'vue';

import { describe, expect, it, onTestFinished, vi } from 'vitest';

import { createDefaultTiptapExtensions } from '../../dushan-frontend/packages/effects/plugins/src/tiptap/extensions';
import VbenTiptapPreview from '../../dushan-frontend/packages/effects/plugins/src/tiptap/preview.vue';

vi.mock('@vben/locales', () => ({ $t: (key: string) => key }));
vi.mock(
  '../../dushan-frontend/packages/@core/ui-kit/popup-ui/src/index.ts',
  () => ({ alert: vi.fn() }),
);

const root = resolve(import.meta.dirname, '../..');

async function mountPreview(
  initialProps: TipTapPreviewProps & { safe?: boolean },
) {
  const props = reactive(initialProps);
  const host = document.createElement('div');
  document.body.append(host);
  const app = createApp(
    defineComponent(() => () => h(VbenTiptapPreview, props)),
  );
  let editor: Editor | undefined;
  onTestFinished(() => {
    app.unmount();
    host.remove();
    if (editor) {
      expect(editor.isDestroyed).toBe(true);
    }
  });
  app.mount(host);
  await nextTick();
  await nextTick();
  editor = host.querySelector<HTMLElement & { editor: Editor }>(
    '.tiptap',
  )?.editor;
  return { editor, host, props };
}

describe('tiptap safe preview (G4-02)', () => {
  it.each([undefined, true])(
    'removes event handlers and scripts with safe=%s',
    async (safe) => {
      const { host } = await mountPreview({
        content:
          '<p onclick="alert(1)">text</p><img src=x onerror=alert(1)><script>alert(1)</script>',
        safe,
      });

      expect(host.querySelector('img')?.getAttribute('src')).toBe('x');
      expect(host.innerHTML).not.toMatch(/onerror|onclick/i);
      expect(host.querySelector('script')).toBeNull();
      expect(host.textContent).toBe('text');
    },
  );

  it.each([
    'javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
    'java&#x09;script:alert(1)',
  ])('rejects an unsafe link: %s', async (href) => {
    const { host } = await mountPreview({
      content: `<a href="${href}">x</a>`,
      safe: true,
    });

    expect(host.querySelector('a[href]')).toBeNull();
    expect(host.innerHTML).not.toMatch(/javascript:/i);
    expect(host.textContent).toBe('x');
  });

  it('preserves supported formatting in a read-only preview', async () => {
    const { editor, host } = await mountPreview({
      class: 'custom-preview',
      content:
        '<p style="text-align: center"><strong>bold</strong> <a href="https://example.com/">link</a> <span style="color: #ff0000">red</span> <mark data-color="#ffff00" style="background-color: #ffff00">highlight</mark></p>',
      minHeight: 220,
    });

    expect(host.querySelector('strong')?.textContent).toBe('bold');
    expect(host.querySelector('a')?.getAttribute('href')).toBe(
      'https://example.com/',
    );
    expect(host.querySelector('p')?.style.textAlign).toBe('center');
    expect(host.querySelector('span')?.style.color).toBe('#ff0000');
    expect(host.querySelector('mark')?.style.backgroundColor).toBe('#ffff00');
    expect(host.querySelector('.tiptap')?.getAttribute('contenteditable')).toBe(
      'false',
    );
    expect(editor?.isEditable).toBe(false);
    expect(editor?.commands).not.toHaveProperty('uploadImage');
    expect(
      editor?.extensionManager.extensions.map((extension) => extension.name),
    ).not.toContain('placeholder');
    const preview = host.querySelector<HTMLElement>('.vben-tiptap-content');
    expect(preview?.classList.contains('custom-preview')).toBe(true);
    expect(preview?.classList.contains('bg-transparent')).toBe(true);
    expect(preview?.style.minHeight).toBe('220px');
  });

  it('drops tags and styles outside the editor schema', async () => {
    const { host } = await mountPreview({
      content:
        '<section class="mail-layout"><p style="font-family: serif; position: fixed">text</p><iframe></iframe></section>',
    });

    expect(host.querySelector('section, iframe, .mail-layout')).toBeNull();
    expect(host.querySelector('p')?.getAttribute('style')).toBeNull();
    expect(host.textContent).toBe('text');
  });

  it('safely updates content and preserves string minHeight values', async () => {
    const { host, props } = await mountPreview({
      content: '<p>old</p>',
      minHeight: '12rem',
    });

    props.content =
      '<p><strong>updated</strong><a href="javascript:alert(1)">link</a></p><img src=x onerror=alert(1)><script>alert(1)</script>';
    await nextTick();

    expect(host.textContent).toBe('updatedlink');
    expect(host.querySelector('strong')?.textContent).toBe('updated');
    expect(host.querySelector('script, a[href], [onerror]')).toBeNull();
    expect(
      host.querySelector<HTMLElement>('.vben-tiptap-content')?.style.minHeight,
    ).toBe('12rem');
  });

  it('renders raw HTML when safe is false and recovers cleanly when switched back to true', async () => {
    const content = '<p><img src="x" onerror="alert(1)"></p>';
    const { host, props } = await mountPreview({ content });

    expect(host.querySelector('[onerror]')).toBeNull();

    props.safe = false;
    await nextTick();
    expect(host.querySelector('[onerror]')).not.toBeNull();

    props.content = '<p><strong>updated</strong></p>';
    await nextTick();
    props.safe = true;
    await nextTick();
    await nextTick();
    expect(host.querySelector('.tiptap strong')?.textContent).toBe('updated');
    expect(host.querySelector('[onerror]')).toBeNull();
  });

  it('keeps the editor placeholder enabled by default', () => {
    expect(
      createDefaultTiptapExtensions().map((extension) => extension.name),
    ).toContain('placeholder');
  });

  it('business preview pages do not opt out of safe preview', () => {
    const pages = [
      'dushan-frontend/apps/web-ele/src/views/system/announcement/modules/preview.vue',
      'dushan-frontend/apps/web-ele/src/views/system/mail/log/modules/detail.vue',
      'dushan-frontend/apps/web-ele/src/views/system/notification/notice-message/modules/detail.vue',
    ];
    for (const rel of pages) {
      const source = readFileSync(resolve(root, rel), 'utf8');
      expect(source).toContain('<VbenTiptapPreview');
      expect(source).not.toMatch(/:safe\s*=\s*["']false["']/);
    }
  });
});
