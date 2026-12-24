import { createHash, randomUUID } from 'node:crypto';
import { readFileSync, unlinkSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { isDeepStrictEqual } from 'node:util';

const grantTypes = new Set([
  'password', 'authorization_code', 'implicit', 'client_credentials', 'refresh_token',
]);

export function clientUpdate(assert, client, id) {
  assert.ok(client.id === id && client.clientId === 'default', '客户端身份不符');
  assert.ok([1, 2, 3].includes(client.userType), '客户端绑定类型无效');
  assert.ok([0, 1].includes(client.status), '客户端状态无效');
  for (const key of ['name', 'logo']) {
    assert.ok(typeof client[key] === 'string' && client[key].trim(), '客户端信息不完整');
  }
  for (const key of ['accessTokenValiditySeconds', 'refreshTokenValiditySeconds']) {
    assert.ok(Number.isInteger(client[key]) && client[key] > 0 && client[key] <= 2147483647,
      '客户端寿命无效');
  }
  assert.ok(Number.isSafeInteger(client.credentialRevision) && client.credentialRevision >= 0,
    '客户端版本无效');
  const fields = ['scopes', 'autoApproveScopes', 'authorities', 'resourceIds',
    'redirectUris', 'authorizedGrantTypes'];
  for (const key of fields) {
    assert.ok(Array.isArray(client[key]) &&
      client[key].every((item) => typeof item === 'string' && item.trim()), `客户端 ${key} 无效`);
  }
  assert.ok(client.authorizedGrantTypes.every((grant) => grantTypes.has(grant)), '授权方式无效');
  // 按更新协议固定顺序取值，不携带响应中的密钥和只读字段。
  const keys = ['id', 'clientId', 'name', 'logo', 'status', 'userType',
    'accessTokenValiditySeconds', 'refreshTokenValiditySeconds', 'credentialRevision', ...fields];
  for (const key of ['description', 'additionalInformation']) {
    if (Object.hasOwn(client, key)) {
      assert.ok(client[key] === null || typeof client[key] === 'string', '客户端可选字段无效');
      keys.push(key);
    }
  }
  return Object.fromEntries(keys.map((key) => [key, client[key]]));
}

export function clientDigest(data) {
  return createHash('sha256').update(JSON.stringify(data)).digest('hex');
}

// 同一工作目录的所有浏览器共用 default 客户端和恢复记录。
export async function testWithSessionTtlLock(api, name, operation) {
  await api.test(name, async () => {
    const filename = 'oauth-default-restore.json';
    const lock = join(api.work, 'oauth-default-restore.lock');
    const owner = randomUUID();
    try {
      writeFileSync(lock, owner, { flag: 'wx' });
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
      throw new Error('令牌寿命操作已锁定，残留锁须人工核查', { cause: 'state-conflict' });
    }

    function assertOwner() {
      if (readFileSync(lock, 'utf8') !== owner) {
        throw new Error('令牌寿命锁归属已变更', { cause: 'state-conflict' });
      }
    }
    async function checkRecord(expected) {
      const current = await api.readRunState(filename, { required: false });
      if (!isDeepStrictEqual(current, expected)) {
        throw new Error('令牌寿命恢复记录冲突，禁止覆盖或删除', { cause: 'state-conflict' });
      }
      assertOwner();
    }

    let failure;
    try {
      await api.goto('/system/oauth2/client');
      return await operation(filename, checkRecord);
    } catch (error) {
      failure = error;
      throw error;
    } finally {
      try {
        assertOwner();
        unlinkSync(lock);
      } catch (error) {
        if (failure === undefined) throw error;
        throw new AggregateError([failure, error], '令牌寿命操作及释放锁均失败', {
          cause: 'state-conflict',
        });
      }
    }
  });
}

export default async function runSessionTtl(api) {
  const name = '测试准备：为隔离库新会话设置短访问令牌寿命';
  await testWithSessionTtlLock(api, name, async (filename, checkRecord) => {
    await checkRecord(null);
    const result = await api.request(
      '/admin-api/system/oauth2/client/page?page=1&pageSize=20',
    );
    api.assert.equal(result.body.code, 0, '读取客户端分页失败');
    api.assert.ok(
      Array.isArray(result.body.data.items),
      'OAuth2 客户端分页返回缺少 items 数组',
    );
    const item = result.body.data.items.find(
      (item) => item.clientId === 'default',
    );
    api.assert.ok(item, '未找到 default OAuth2 客户端，无法设置短令牌寿命');
    api.assert.ok(
      typeof item.id === 'string' && item.id.trim().length > 0,
      'default OAuth2 客户端缺少有效 id',
    );
    const detail = await api.request(
      `/admin-api/system/oauth2/client/get?id=${item.id}`,
    );
    api.assert.equal(detail.body.code, 0, '读取客户端详情失败');
    const original = clientUpdate(api.assert, detail.body.data, item.id);
    const record = {
      clientId: 'default',
      id: original.id,
      originalAccessTokenValiditySeconds: original.accessTokenValiditySeconds,
      targetAccessTokenValiditySeconds: 20,
      revision: original.credentialRevision,
      originalDigest: clientDigest(original),
    };
    await checkRecord(null);
    const pending = await api.writeRunState(filename, record);
    const target = { ...original, accessTokenValiditySeconds: record.targetAccessTokenValiditySeconds };
    const expected = clientDigest({ ...target, credentialRevision: record.revision + 1 });
    await checkRecord(pending);
    const changed = await api.request(
      '/admin-api/system/oauth2/client/update',
      {
        method: 'PUT',
        data: target,
      },
    );
    api.assert.equal(changed.body.code, 0, '设置短令牌寿命失败');

    const readBack = await api.request(
      `/admin-api/system/oauth2/client/get?id=${original.id}`,
    );
    api.assert.equal(readBack.body.code, 0, '回读客户端失败');
    const confirmed = clientUpdate(api.assert, readBack.body.data, original.id);
    api.assert.equal(clientDigest(confirmed), expected, '设置后的客户端状态不符');
    await checkRecord(pending);
    await api.writeRunState(filename, {
      ...record,
      confirmed: { revision: confirmed.credentialRevision, digest: clientDigest(confirmed) },
    });
    return {
      clientId: original.clientId,
      id: original.id,
      previousSeconds: original.accessTokenValiditySeconds,
      currentSeconds: readBack.body.data.accessTokenValiditySeconds,
    };
  });
}
