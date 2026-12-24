import { expect, it, vi } from 'vitest';

import { useFormSchema } from '../../dushan-frontend/apps/web-ele/src/views/member/level/data';

import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const mocks = vi.hoisted(() => ({
  uploadBusinessFile: vi.fn(),
}));

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: () => [
      { label: '开启', value: 1 },
      { label: '关闭', value: 0 },
    ],
  }),
}));
vi.mock('#/api/infra/file', () => ({
  uploadBusinessFile: mocks.uploadBusinessFile,
}));

it('会员等级图标与背景图使用公开图片素材用途，不再提交到私有 form-image 通道', async () => {
  const schema = useFormSchema();
  const iconField = schema.find((item) => item.fieldName === 'icon');
  const bgField = schema.find((item) => item.fieldName === 'backgroundUrl');
  expect(iconField).toBeDefined();
  expect(bgField).toBeDefined();
  if (iconField === undefined || bgField === undefined) {
    throw new Error('member level image fields missing');
  }

  const sampleFile = new File([new Uint8Array([1, 2, 3])], 'badge.png', {
    type: 'image/png',
  });
  const signal = new AbortController().signal;

  for (const field of [iconField, bgField]) {
    const props = field.componentProps as {
      accept?: string;
      maxSize?: number;
      ports: {
        upload: (
          file: File,
          ctx: { onProgress: (p: number) => void; signal: AbortSignal },
        ) => Promise<unknown>;
      };
    };
    expect(props.maxSize).toBe(2);
    expect(props.accept).toBe('image/png,image/jpeg,image/gif,image/webp');
    mocks.uploadBusinessFile.mockResolvedValueOnce(
      'https://files.example.test/admin-api/infra/file/1/get/usage/public-image/badge.png',
    );
    await props.ports.upload(sampleFile, {
      onProgress: () => undefined,
      signal,
    });
    expect(mocks.uploadBusinessFile).toHaveBeenLastCalledWith(
      sampleFile,
      'public-image',
      signal,
      { __session: signedInSession },
    );
  }
}, 15_000);
