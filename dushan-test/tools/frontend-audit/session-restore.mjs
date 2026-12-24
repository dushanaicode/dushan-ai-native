import { unlink } from 'node:fs/promises';
import { join } from 'node:path';

import {
  clientDigest,
  clientUpdate,
  testWithSessionTtlLock,
} from './session-ttl.mjs';

export default async function runSessionRestore(api) {
  const name = '测试收尾：还原隔离库访问令牌寿命';
  await testWithSessionTtlLock(api, name, async (filename, checkRecord) => {
    const record = await api.readRunState(filename);
    api.assert.equal(
      record.clientId,
      'default',
      '恢复记录目标 clientId 必须为 default',
    );
    api.assert.ok(
      typeof record.id === 'string' && record.id.trim().length > 0,
      '恢复记录缺少有效客户端 id',
    );
    api.assert.ok(
      Number.isInteger(record.originalAccessTokenValiditySeconds) &&
        record.originalAccessTokenValiditySeconds > 0,
      '恢复记录缺少有效的原访问令牌寿命',
    );
    const { confirmed, revision, originalAccessTokenValiditySeconds: seconds } = record;
    api.assert.ok(Number.isSafeInteger(revision) && revision >= 0 &&
      record.targetAccessTokenValiditySeconds === 20 &&
      confirmed && confirmed.revision === revision + 1, '缺少已确认的设置版本');
    async function readClient() {
      const result = await api.request(
        `/admin-api/system/oauth2/client/get?id=${encodeURIComponent(record.id)}`,
      );
      api.assert.equal(result.body.code, 0, '读取客户端失败');
      return clientUpdate(api.assert, result.body.data, record.id);
    }
    const current = await readClient();
    const original = { ...current, accessTokenValiditySeconds: seconds, credentialRevision: revision };
    api.assert.equal(clientDigest(original), record.originalDigest, '客户端配置已变化');
    const target = { ...original, accessTokenValiditySeconds: 20, credentialRevision: confirmed.revision };
    api.assert.equal(clientDigest(target), confirmed.digest, '设置快照不完整');
    const restored = { ...original, credentialRevision: confirmed.revision + 1 };
    if (clientDigest(current) !== clientDigest(restored)) {
      api.assert.equal(clientDigest(current), confirmed.digest, '客户端不再处于本轮设置状态');
      await checkRecord(record);
      const response = await api.request('/admin-api/system/oauth2/client/update', {
        method: 'PUT',
        data: { ...target, accessTokenValiditySeconds: seconds },
      });
      api.assert.equal(response.body.code, 0, '恢复令牌寿命失败');
      api.assert.equal(clientDigest(await readClient()), clientDigest(restored), '恢复后回读状态不符');
    }

    await checkRecord(record);
    await unlink(join(api.work, filename));
    return {
      clientId: record.clientId,
      id: record.id,
      restoredSeconds: seconds,
    };
  });
}
