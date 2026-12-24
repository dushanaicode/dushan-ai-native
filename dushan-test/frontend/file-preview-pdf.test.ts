import { createApp, nextTick } from 'vue';

import { afterAll, afterEach, beforeEach, expect, it, vi } from 'vitest';

import FilePreviewDialog from '../../dushan-frontend/apps/web-ele/src/components/file-browser/components/file-preview-dialog.vue';

const resolveFileUrl = vi.hoisted(() => vi.fn());

vi.mock('#/locales', () => ({ $t: (key: string) => key }));
vi.mock('#/services/file/file-access', () => ({
  resolveFileUrl,
}));
vi.mock('@vben/icons', () => ({
  IconifyIcon: { props: ['icon'], render: () => null },
}));

const cleanups: Array<() => void> = [];

beforeEach(() => {
  resolveFileUrl.mockReset();
});

afterEach(() => {
  for (const dispose of cleanups.splice(0).toReversed()) dispose();
});

afterAll(() => vi.dynamicImportSettled(), 60_000);

function mountDialog(file: {
  key: string;
  name: string;
  type: string;
  url: string;
}) {
  const host = document.createElement('div');
  document.body.append(host);
  const errors: unknown[] = [];
  const app = createApp(FilePreviewDialog, {
    file,
    modelValue: true,
  });
  app.config.errorHandler = (error) => errors.push(error);
  app.mount(host);
  cleanups.push(() => {
    app.unmount();
    host.remove();
  });
  return { errors, host };
}

it('PDF 文件不再内嵌 iframe，改为提示暂不支持在线预览并提供下载链接', async () => {
  resolveFileUrl.mockResolvedValueOnce('blob:https://test.invalid/report.pdf');
  const { errors } = mountDialog({
    key: 'docs/report.pdf',
    name: 'report.pdf',
    type: 'application/pdf',
    url: '/admin-api/infra/file/1/get/docs/report.pdf',
  });
  await nextTick();
  await vi.waitFor(() => {
    const link = document.querySelector<HTMLAnchorElement>(
      '.preview-unsupported__link',
    );
    expect(link).not.toBeNull();
  });

  expect(document.querySelector('iframe')).toBeNull();
  const body = document.querySelector('.preview-body');
  expect(body?.textContent).toContain('utils.fileBrowser.pdfUnsupported');
  const link = document.querySelector<HTMLAnchorElement>(
    '.preview-unsupported__link',
  )!;
  expect(link.getAttribute('href')).toBe('blob:https://test.invalid/report.pdf');
  expect(link.getAttribute('download')).toBe('report.pdf');
  expect(link.getAttribute('rel')).toBe('noreferrer');
  expect(link.textContent?.trim()).toBe('utils.fileBrowser.downloadFile');
  expect(errors).toEqual([]);
});

it('图片文件仍保留图片内联预览', async () => {
  resolveFileUrl.mockResolvedValueOnce('blob:https://test.invalid/logo.png');
  const { errors } = mountDialog({
    key: 'images/logo.png',
    name: 'logo.png',
    type: 'image/png',
    url: '/admin-api/infra/file/1/get/images/logo.png',
  });
  await nextTick();
  await vi.waitFor(() => {
    const image = document.querySelector<HTMLImageElement>('.preview-image img');
    expect(image).not.toBeNull();
  });

  const image = document.querySelector<HTMLImageElement>('.preview-image img')!;
  expect(image.getAttribute('src')).toBe('blob:https://test.invalid/logo.png');
  expect(image.getAttribute('alt')).toBe('logo.png');
  expect(errors).toEqual([]);
});
