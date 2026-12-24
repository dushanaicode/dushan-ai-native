import { join } from 'node:path';

import { atomicWriteJson } from './evidence.mjs';
import { controls } from './ui.mjs';

const DATA_SOURCE_NOT_EXISTS_CODE = 1_001_009_000;
const OWNER_USER_ID = '10100000010001';

// 后端存在引用保护的父子资源对：[子资源 key, 父资源 key]，删除矩阵必须严格先删子后删父。
export const DELETE_MATRIX_PARENT_CHILD_PAIRS = Object.freeze([
  ['dictData', 'dictType'],
  ['configData', 'configType'],
  ['mailTemplate', 'mailAccount'],
  ['smsTemplate', 'smsChannel'],
  ['user', 'dept'],
]);

// 按子先父后拓扑顺序声明全部 18 类删除矩阵目标。
export const DELETE_MATRIX_ORDER = Object.freeze([
  'dictData',
  'configData',
  'notice',
  'announcement',
  'mailTemplate',
  'smsTemplate',
  'user',
  'role',
  'post',
  'dept',
  'dictType',
  'configType',
  'mailAccount',
  'smsChannel',
  'socialClient',
  'fileConfig',
  'dataSource',
  'menu',
]);

export function validateDeleteMatrixOrder(
  order = DELETE_MATRIX_ORDER,
  pairs = DELETE_MATRIX_PARENT_CHILD_PAIRS,
) {
  const indexByKey = new Map();
  for (const [index, key] of order.entries()) {
    if (indexByKey.has(key)) {
      throw new Error(`删除矩阵存在重复资源定义：${key}`);
    }
    indexByKey.set(key, index);
  }
  for (const [childKey, parentKey] of pairs) {
    if (!indexByKey.has(childKey)) {
      throw new Error(
        `删除矩阵缺少子资源 ${childKey}（父资源 ${parentKey} 存在后端引用保护，必须先删子资源）`,
      );
    }
    if (!indexByKey.has(parentKey)) {
      throw new Error(`删除矩阵缺少父资源 ${parentKey}`);
    }
    if (indexByKey.get(childKey) >= indexByKey.get(parentKey)) {
      throw new Error(
        `删除矩阵父子顺序非法：子资源 ${childKey}(#${indexByKey.get(childKey)}) 必须排在父资源 ${parentKey}(#${indexByKey.get(parentKey)}) 之前`,
      );
    }
  }
}

function assertDeletableTarget(assert, key, title, item, record) {
  if (key === 'user') {
    assert.notEqual(item.id, OWNER_USER_ID, `${title} 目标禁止指向唯一作者账号`);
  } else if (key === 'dataSource') {
    assert.notEqual(
      record.isDefault,
      true,
      new Error('默认数据源，禁止作为删除目标', { cause: 'protected-data-source' }),
    );
  } else if (key === 'fileConfig') {
    assert.notEqual(
      record.master,
      true,
      `${title}(${item.id}) 为主存储配置，禁止作为删除目标`,
    );
  } else if (key === 'notice') {
    assert.ok(
      record.code === undefined ||
        record.code === null ||
        String(record.code).trim().length === 0,
      `${title}(${item.id}) 为内置通知模板，禁止作为删除目标`,
    );
  } else if (key === 'smsTemplate') {
    assert.notEqual(
      record.builtin,
      1,
      `${title}(${item.id}) 为内置短信模板，禁止作为删除目标`,
    );
  } else if (key === 'role' || key === 'configData') {
    assert.notEqual(
      record.type,
      1,
      `${title}(${item.id}) 为系统内置类型，禁止作为删除目标`,
    );
  }
}

export default async function runDeleteMatrix(api) {
  const { page, goto, test, assert, output, settle, server } = api;
  await api.verifySiteBinding();
  validateDeleteMatrixOrder();
  const ui = controls(page, assert);
  const [core, accounts, content, admin, infra] = await Promise.all(
    ['core', 'accounts', 'content', 'admin', 'infra'].map((file) =>
      api.readRunState(`${file}-state.json`),
    ),
  );
  const spec = await api.readOpenApiSpec();
  const mutations = [];
  const cases = [
    {
      key: 'dictData',
      title: '字典数据',
      path: '/system/dict',
      prefix: '/system/dict/data',
      item: content.dictData,
      overrides: { label: 'QA批量字典', value: 'qa_batch' },
      parent: content.dictType,
      batchIndex: 1,
      requiresParent: true,
    },
    {
      key: 'configData',
      title: '配置数据',
      path: '/infra/config',
      prefix: '/infra/config',
      item: content.configData,
      overrides: { name: 'QA批量配置', key: 'qa.batch.value' },
      parent: content.configType,
      batchIndex: 1,
      requiresParent: true,
    },
    {
      key: 'notice',
      title: '通知',
      path: '/system/notification/notice',
      prefix: '/system/notification',
      item: content.notice,
      overrides: { title: 'QA批量通知' },
    },
    {
      key: 'announcement',
      title: '公告',
      path: '/system/announcement',
      prefix: '/system/announcement',
      item: content.announcement,
      overrides: { title: 'QA批量公告' },
    },
    {
      key: 'mailTemplate',
      title: '邮件模板',
      path: '/system/message/mail/template',
      prefix: '/system/mail/template',
      item: content.mailTemplate,
      overrides: { name: 'QA批量模板', code: 'qa_batch_mail' },
    },
    {
      key: 'smsTemplate',
      title: '短信模板',
      path: '/system/message/sms/template',
      prefix: '/system/sms/template',
      item: content.smsTemplate,
      overrides: { name: 'QA批量短信模板', code: 'qa_batch_sms' },
    },
    {
      key: 'user',
      title: '用户',
      path: '/system/user',
      prefix: '/system/user',
      item: accounts.user,
      overrides: {
        username: 'qabatchuser',
        nickname: 'QA批量用户',
        password: 'QAtest123',
      },
    },
    {
      key: 'role',
      title: '角色',
      path: '/system/role',
      prefix: '/system/permission/role',
      item: core.role,
      overrides: { name: 'QA批量角色', code: 'qa_batch_role' },
    },
    {
      key: 'post',
      title: '岗位',
      path: '/system/post',
      prefix: '/system/dept/post',
      item: core.post,
      overrides: { name: 'QA批量岗位', code: 'qa_batch_post' },
    },
    {
      key: 'dept',
      title: '部门',
      path: '/system/dept',
      prefix: '/system/dept',
      item: core.dept,
      overrides: { name: 'QA批量部门', email: 'qa-dept@example.com' },
    },
    {
      key: 'dictType',
      title: '字典类型',
      path: '/system/dict',
      prefix: '/system/dict/type',
      item: content.dictType,
      overrides: { name: 'QA批量字典类型', type: 'qa_batch_type' },
    },
    {
      key: 'configType',
      title: '配置类型',
      path: '/infra/config',
      prefix: '/infra/config/type',
      item: content.configType,
      overrides: { name: 'QA批量配置类型', code: 'qa_batch_type' },
    },
    {
      key: 'mailAccount',
      title: '邮箱账号',
      path: '/system/message/mail/account',
      prefix: '/system/mail/account',
      item: accounts.mailAccount,
      overrides: {
        mail: 'qa-batch@example.com',
        username: 'qa-batch',
        password: 'QAtest123',
      },
    },
    {
      key: 'smsChannel',
      title: '短信渠道',
      path: '/system/message/sms/channel',
      prefix: '/system/sms/channel',
      item: accounts.smsChannel,
      overrides: { signature: 'QA批量', apiKey: 'qa-key', apiSecret: 'qa-secret' },
    },
    {
      key: 'socialClient',
      title: '社交客户端',
      path: '/system/social/client',
      prefix: '/system/social/client',
      item: admin.socialClient,
      overrides: {
        name: 'QA批量社交',
        clientId: 'qa-batch-client',
        clientSecret: 'qa-secret',
      },
    },
    {
      key: 'fileConfig',
      title: '存储配置',
      path: '/infra/file/config',
      prefix: '/infra/file/config',
      item: infra.fileConfig,
      overrides: { name: 'QA批量存储' },
    },
    {
      key: 'dataSource',
      title: '数据源',
      path: '/infra/dataSourceConfig',
      prefix: '/infra/data-source',
      item: infra.dataSource,
      overrides: {
        name: 'QA批量数据源',
        url: `mysql+aiomysql://root@127.0.0.1:${server.mysqlPort}/${server.database}?charset=utf8mb4`,
      },
    },
    {
      key: 'menu',
      title: '菜单',
      path: '/system/menu',
      prefix: '/system/permission/menu',
      item: admin.menu,
      overrides: { name: 'QA批量菜单', permission: 'qa:batch:action' },
    },
  ];
  assert.deepEqual(
    cases.map((entry) => entry.key),
    [...DELETE_MATRIX_ORDER],
    '删除矩阵执行序列与声明顺序 DELETE_MATRIX_ORDER 不一致',
  );

  // 首次变更前先按当前筛选与接口真实能力核验全部选中资源的前置状态，缺失直接报错，禁止静默跳过。
  const selectedCases = [];
  const missingPrerequisites = [];
  for (const entry of cases) {
    const {
      title,
      prefix,
      item,
      parent,
      requiresParent = false,
    } = entry;
    const endpoint = `/admin-api${prefix}`;
    const supportsBatchDelete =
      Object.hasOwn(spec.paths, `${endpoint}/delete-list`) &&
      Object.hasOwn(spec.paths[`${endpoint}/delete-list`], 'delete');
    const caseNames = [
      `${title}：状态关闭和恢复`,
      `${title}：单条删除与列表更新`,
      ...(supportsBatchDelete
        ? [`${title}：批量删除的隔离数据准备`, `${title}：勾选后批量删除`]
        : []),
    ];
    if (!caseNames.some((name) => api.matchesFilter(name))) continue;
    if (
      item === undefined ||
      item === null ||
      typeof item.id !== 'string' ||
      item.id.trim().length === 0
    ) {
      missingPrerequisites.push(`${title}（缺少前置记录或有效 id）`);
      continue;
    }
    if (
      requiresParent &&
      (parent === undefined ||
        parent === null ||
        typeof parent.id !== 'string' ||
        parent.id.trim().length === 0 ||
        parent.record === undefined ||
        parent.record === null ||
        typeof parent.record.name !== 'string')
    ) {
      missingPrerequisites.push(`${title}（缺少父级记录或父级名称）`);
      continue;
    }
    selectedCases.push({ entry, supportsBatchDelete });
  }
  assert.equal(
    missingPrerequisites.length,
    0,
    new Error('删除矩阵前置状态缺失，拒绝静默跳过', { cause: 'missing-prerequisites' }),
  );

  for (const { entry, supportsBatchDelete } of selectedCases) {
    const {
      key,
      title,
      path,
      prefix,
      item,
      overrides,
      parent,
      batchIndex = 0,
    } = entry;
    const endpoint = `/admin-api${prefix}`;
    let record = item.record;
    if (!record) {
      await goto(path);
      const detailRes = await api.request(`${endpoint}/get?id=${item.id}`);
      assert.equal(
        detailRes.body.code,
        0,
        `读取 ${title} 详情失败`,
      );
      assert.ok(
        detailRes.body.data !== null && typeof detailRes.body.data === 'object',
        `读取 ${title}(${item.id}) 详情为空`,
      );
      record = detailRes.body.data;
    }
    assertDeletableTarget(assert, key, title, item, record);
    const selectPage = async () => {
      await goto(path);
      if (parent) {
        await ui
          .rows(parent.id)
          .getByText(parent.record.name, { exact: true })
          .first()
          .click();
        await settle();
      }
    };
    const statusCaseName = `${title}：状态关闭和恢复`;
    const supportsStatusToggle =
      Object.hasOwn(spec.paths, `${endpoint}/update-status`) &&
      Object.hasOwn(spec.paths[`${endpoint}/update-status`], 'put');
    if (
      api.matchesFilter(statusCaseName) &&
      supportsStatusToggle &&
      typeof record.status === 'number'
    ) {
      await test(statusCaseName, async () => {
        await selectPage();
        const toggle = ui.rows(item.id).locator('.el-switch').last();
        for (const status of [record.status === 1 ? 0 : 1, record.status]) {
          await ui.waitSwitchReady(toggle);
          await toggle.click();
          await ui.responseDuring(
            `${endpoint}/update-status`,
            'PUT',
            ui.confirm,
          );
          await ui.waitSwitchReady(toggle);
          await settle();
          const currentRes = await api.request(`${endpoint}/get?id=${item.id}`);
          assert.equal(
            currentRes.body.code,
            0,
            `状态切换后回读 ${title} 失败`,
          );
          assert.equal(currentRes.body.data.status, status);
        }
      });
    }
    let removed = false;
    await test(
      `${title}：单条删除与列表更新`,
      async () => {
        await selectPage();
        await ui.rowButton(item.id, '删除');
        await ui.responseDuring(`${endpoint}/delete`, 'DELETE', () =>
          ui.popconfirm(),
        );
        await ui.waitFullscreenLoadingHidden();
        await settle();
        assert.equal(await ui.rows(item.id).count(), 0);
        if (!supportsBatchDelete) {
          const readBack = await api.request(`${endpoint}/get?id=${item.id}`, {
            expectedCode: endpoint === '/admin-api/infra/data-source' ? DATA_SOURCE_NOT_EXISTS_CODE : 0,
          });
          if (endpoint === '/admin-api/infra/data-source') {
            assert.equal(
              readBack.body.code,
              DATA_SOURCE_NOT_EXISTS_CODE,
              `${title} 单条删除后仍可回读`,
            );
          } else {
            assert.ok(
              readBack.body.code === 0 && readBack.body.data === null,
              `${title} 单条删除后仍可回读`,
            );
          }
        }
        removed = true;
        mutations.push({
          title,
          action: 'delete',
          id: item.id,
          supportsBatchDelete,
        });
      },
    );
    if (removed && supportsBatchDelete) {
      const schemaRef = spec.paths[`${endpoint}/create`].post.requestBody.content[
        'application/json'
      ].schema.$ref
        .split('/')
        .at(-1);
      const fields = Object.keys(spec.components.schemas[schemaRef].properties);
      const clone = Object.fromEntries(
        fields
          .filter(
            (field) =>
              field !== 'id' &&
              record[field] !== undefined &&
              record[field] !== null,
          )
          .map((field) => [field, record[field]]),
      );
      Object.assign(clone, overrides);
      let id;
      const prepResult = await test(
        `${title}：批量删除的隔离数据准备`,
        async () => {
          const response = await api.request(`${endpoint}/create`, {
            method: 'POST',
            data: clone,
          });
          assert.equal(response.body.code, 0);
          assert.ok(
            typeof response.body.data === 'string' &&
              response.body.data.trim().length > 0,
            `${title} 批量删除隔离数据创建成功但缺少有效 id`,
          );
          id = response.body.data;
          mutations.push({ title, action: 'browser-api-fixture', id });
        },
      );
      if (prepResult.status === 'passed') {
        const deleted = await test(`${title}：勾选后批量删除`, async () => {
          await selectPage();
          await page.reload();
          await settle();
          if (parent) {
            await ui
              .rows(parent.id)
              .getByText(parent.record.name, { exact: true })
              .first()
              .click();
            await settle();
          }
          await ui.rows(id).locator('.vxe-cell--checkbox').last().click();
          await ui
            .main()
            .getByRole('button', { name: '批量删除', exact: true })
            .nth(batchIndex)
            .click();
          await ui.responseDuring(`${endpoint}/delete-list`, 'DELETE', () =>
            ui.popconfirm(),
          );
          await ui.waitFullscreenLoadingHidden();
          await settle();
          assert.equal(await ui.rows(id).count(), 0);
          mutations.push({ title, action: 'delete-list', id });
        });
        if (deleted.status === 'failed') {
          const cleanup = await api.request(`${endpoint}/delete?id=${id}`, {
            method: 'DELETE',
          });
          mutations.push({
            title,
            action: 'fixture-cleanup-after-failed-ui',
            id,
            code: cleanup.body.code,
          });
        }
      }
    }
    await atomicWriteJson(join(output, 'mutation-ledger.json'), mutations);
  }
}
