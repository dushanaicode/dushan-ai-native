import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, it, vi } from 'vitest';

import { getOnlineList } from '#/api/infra/online';

const client = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('#/api/request', () => ({ requestClient: client }));

it('在线用户分页接口返回 PageResult 类型并按 repeat 序列化查询参数', async () => {
  const source = readFileSync(
    resolve(
      dirname(fileURLToPath(import.meta.url)),
      '../../dushan-frontend/apps/web-ele/src/api/infra/online/index.ts',
    ),
    'utf8',
  );
  expect(source).toContain(
    'requestClient.get<PageResult<InfraOnlineApi.OnlineInfoRespVO>>',
  );
  expect(source).not.toContain(
    'requestClient.get<InfraOnlineApi.OnlineInfoRespVO[]>',
  );

  const pageResult = {
    items: [{ tokenId: '1', userName: 'admin' }],
    total: 1,
  };
  client.get.mockResolvedValueOnce(pageResult);

  const result = await getOnlineList({
    page: 1,
    pageSize: 10,
    userName: 'admin',
  });
  expect(result).toEqual(pageResult);
  expect(client.get).toHaveBeenCalledExactlyOnceWith('/infra/online/list', {
    params: { page: 1, pageSize: 10, userName: 'admin' },
    paramsSerializer: 'repeat',
  });
});
