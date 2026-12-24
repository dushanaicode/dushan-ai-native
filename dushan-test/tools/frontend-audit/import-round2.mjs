import { join } from 'node:path';

import { apiRecord, atomicWriteJson } from './evidence.mjs';
import { prepareUserImportFixtures } from './user-import-fixtures.mjs';

export default async function runImportRound2(api) {
  await api.goto('/system/user');
  const outputs = [];
  let fixtures = null;
  const ensureFixtures = async () => {
    if (fixtures === null) {
      fixtures = await prepareUserImportFixtures(api, {
        scope: 'import-round2',
      });
    }
    return fixtures;
  };
  for (const [name, fileKey, update, field] of [
    ['有效初始密码下导入新用户', 'importFile', false, 'createUsernames'],
    ['重复导入不覆盖', 'importFile', false, 'failureUsernames'],
    ['允许更新后导入', 'updateFile', true, 'updateUsernames'],
  ]) {
    const outcome = await api.test(`导入 API：${name}`, async () => {
      const prepared = await ensureFixtures();
      const response = await api.upload(
        '/admin-api/system/user/import',
        prepared[fileKey],
        {
          updateSupport: update,
        },
      );
      outputs.push(apiRecord('POST', '/admin-api/system/user/import', response));
      await atomicWriteJson(join(api.output, 'imports.json'), outputs);
      api.assert.equal(response.body.code, 0);
      if (field === 'failureUsernames') {
        api.assert(response.body.data[field][prepared.importUsername]);
      } else {
        api.assert(
          response.body.data[field].includes(prepared.importUsername),
        );
      }
    });
    if (outcome.status === 'failed') break;
  }
}
