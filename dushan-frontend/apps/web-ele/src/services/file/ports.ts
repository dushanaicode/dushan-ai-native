import type { InfraFileApi } from '#/api/infra/file';
import type { FilePorts } from '#/components';

import { uploadBusinessFile } from '#/api/infra/file';
import { SessionChangedError } from '#/services/session/coordinator';
import { getSession } from '#/services/session/runtime';

import { resolveFileUrl } from './file-access';

const EXTENSION_MIME: Record<string, string> = {
  avif: 'image/avif',
  gif: 'image/gif',
  jpeg: 'image/jpeg',
  jpg: 'image/jpeg',
  mp4: 'video/mp4',
  pdf: 'application/pdf',
  png: 'image/png',
  svg: 'image/svg+xml',
  webp: 'image/webp',
  zip: 'application/zip',
};

function fileName(url: string): string {
  if (typeof url !== 'string' || url.trim().length === 0) {
    throw new TypeError('文件地址不能为空');
  }
  let parsed: URL;
  try {
    parsed = new URL(url, window.location.origin);
  } catch (error) {
    throw new TypeError('文件地址格式无效', { cause: error });
  }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    throw new TypeError('不支持的文件地址协议');
  }
  const segments = parsed.pathname.split('/').filter((part) => part.length > 0);
  const lastSegment = segments.at(-1);
  if (lastSegment === undefined) {
    throw new TypeError('文件地址缺少文件名');
  }
  let decoded: string;
  try {
    decoded = decodeURIComponent(lastSegment);
  } catch (error) {
    throw new TypeError('文件名编码无效', { cause: error });
  }
  if (decoded.trim().length === 0) {
    throw new TypeError('文件地址缺少有效文件名');
  }
  return decoded;
}

function mediaType(name: string): string {
  if (typeof name !== 'string' || name.trim().length === 0) {
    throw new TypeError('文件名不能为空');
  }
  const dotIndex = name.lastIndexOf('.');
  if (dotIndex === -1 || dotIndex === name.length - 1) {
    return 'application/octet-stream';
  }
  const ext = name.slice(dotIndex + 1).toLowerCase();
  return Object.prototype.hasOwnProperty.call(EXTENSION_MIME, ext)
    ? (EXTENSION_MIME[ext] as string)
    : 'application/octet-stream';
}

export function createFilePorts(
  usage: InfraFileApi.FileUploadUsage,
): FilePorts {
  const session = getSession();
  const owner = session.capture();
  function checkOwner() {
    if (
      owner.token === null ||
      session.capture().generation !== owner.generation
    )
      throw new SessionChangedError();
  }
  return {
    upload: async (file, { signal }) => {
      if (file.name.trim().length === 0) {
        throw new TypeError('文件名不能为空');
      }
      const resolvedMediaType =
        file.type.length > 0 ? file.type : mediaType(file.name);
      checkOwner();
      const url = await uploadBusinessFile(file, usage, signal, {
        __session: owner,
      });
      checkOwner();
      return {
        id: url,
        mediaType: resolvedMediaType,
        name: file.name,
        size: file.size,
      };
    },
    resolve: async (ids, signal) => {
      return Promise.all(
        ids.map(async (id) => {
          const name = fileName(id);
          return {
            id,
            mediaType: mediaType(name),
            name,
            size: 0,
            url: await resolveFileUrl(id, signal),
          };
        }),
      );
    },
  };
}
