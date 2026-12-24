import { join } from 'node:path';

import { capturePageEvidence } from './evidence.mjs';
import { closeActor, observeActor } from './recovery.mjs';
import { controls } from './ui.mjs';

const DATA_SOURCE_NOT_EXISTS_CODE = 1_001_009_000;

export default async function runRemainingActions(api) {
  const { page, goto, test, assert, output, server, settle } = api;
  const ui = controls(page, assert);
  const state = await api.readRunState('infra-state.json');
  const spec = await api.readOpenApiSpec();
  const project = (value, schema) =>
    Object.fromEntries(
      Object.keys(spec.components.schemas[schema].properties)
        .filter((key) => key in value)
        .map((key) => [key, value[key]]),
    );

  assert.ok(
    Array.isArray(server.auditJobHandlers) && server.auditJobHandlers.length >= 2,
    'server.json 缺少至少 2 个 auditJobHandlers 声明',
  );
  const secondaryJobHandler = server.auditJobHandlers[1];
  assert.ok(
    typeof secondaryJobHandler === 'string' &&
      secondaryJobHandler.trim().length > 0,
    'server.auditJobHandlers[1] 必须为非空字符串',
  );
  assert.ok(
    Array.isArray(server.auditMqConsumers) && server.auditMqConsumers.length >= 2,
    'server.json 缺少至少 2 个 auditMqConsumers 声明',
  );
  const secondaryMqConsumer = server.auditMqConsumers[1];
  assert.ok(
    secondaryMqConsumer !== null &&
      typeof secondaryMqConsumer === 'object' &&
      typeof secondaryMqConsumer.key === 'string' &&
      secondaryMqConsumer.key.trim().length > 0 &&
      typeof secondaryMqConsumer.topic === 'string' &&
      secondaryMqConsumer.topic.trim().length > 0,
    'server.auditMqConsumers[1] 必须包含非空 key 与 topic',
  );

  let sourceId;
  const sourcePrepResult = await test(
    '数据源 API：为代码生成补充操作准备有效连接',
    async () => {
      await goto('/infra/dataSourceConfig');
      const response = await api.request('/admin-api/infra/data-source/create', {
        method: 'POST',
        data: {
          name: 'QA补充验证源',
          dbType: 'mysql',
          url: `mysql+aiomysql://root@127.0.0.1:${server.mysqlPort}/${server.database}?charset=utf8mb4`,
          sourceType: 1,
          status: 1,
          isDefault: false,
          echo: false,
          poolSize: 2,
          maxOverflow: 1,
          poolRecycle: 3600,
          poolTimeout: 30,
        },
      });
      assert.equal(response.body.code, 0);
      assert.ok(
        typeof response.body.data === 'string' &&
          response.body.data.trim().length > 0,
        '创建数据源成功但响应缺少有效 id',
      );
      sourceId = response.body.data;
    },
  );
  if (sourcePrepResult.status === 'passed') {
    await test('代码生成 API：编辑数据与同步，验证路由阻塞之外的接口', async () => {
      const detailRes = await api.request(
        `/admin-api/infra/codegen/detail?tableId=${state.codegen.id}`,
      );
      assert.equal(detailRes.body.code, 0);
      const detail = detailRes.body.data;
      const table = project(detail.table, 'CodegenTableUpdateReqVO');
      table.dataSourceConfigId = sourceId;
      table.remark = 'QA 补充编辑';
      const columns = detail.columns.map((column) =>
        project(column, 'CodegenColumnUpdateReqVO'),
      );
      const response = await api.request('/admin-api/infra/codegen/update', {
        method: 'PUT',
        data: { table, columns },
      });
      assert.equal(response.body.code, 0);
      await goto('/infra/codegen');
      await ui.rowButton(state.codegen.id, '更多');
      await page.getByRole('menuitem', { name: '同步', exact: true }).click();
      await ui.responseDuring(
        '/admin-api/infra/codegen/sync-from-db',
        'PUT',
        () => ui.popconfirm(),
      );
    });
    await test('代码生成：批量删除导入的元数据', async () => {
      await goto('/infra/codegen');
      await ui
        .rows(state.codegen.id)
        .locator('.vxe-cell--checkbox')
        .last()
        .click();
      await ui
        .main()
        .getByRole('button', { name: '批量删除', exact: true })
        .click();
      await ui.responseDuring(
        '/admin-api/infra/codegen/delete-list',
        'DELETE',
        () => ui.popconfirm(),
      );
    });
    await test(
      '数据源 API：单条删除并回读确认不存在',
      async () => {
        const deleted = await api.request(
          `/admin-api/infra/data-source/delete?id=${sourceId}`,
          { method: 'DELETE' },
        );
        assert.equal(deleted.body.code, 0);
        const readBack = await api.request(
          `/admin-api/infra/data-source/get?id=${sourceId}`,
          { expectedCode: DATA_SOURCE_NOT_EXISTS_CODE },
        );
        assert.equal(
          readBack.body.code,
          DATA_SOURCE_NOT_EXISTS_CODE,
          '数据源删除后仍可回读',
        );
      },
    );
  }

  for (const config of [
    {
      title: '任务',
      path: '/infra/job',
      prefix: '/admin-api/infra/job',
      seedMatch: (row) => row.handlerName === 'infra.job.log.clean',
      seedLabel: 'infra.job.log.clean',
      button: '新增任务',
      async fill() {
        await ui.fill('任务名称', 'QA独立重建任务');
        await ui.fill('处理器名称', secondaryJobHandler);
        await ui.fill('处理器参数', '{}');
        await ui
          .dialog()
          .getByPlaceholder('请输入五段 CRON 表达式', { exact: true })
          .fill('0 0 1 1 *');
        await ui.fill('监控超时', 60_000);
      },
    },
    {
      title: 'MQ定义',
      path: '/infra/mq',
      prefix: '/admin-api/infra/mq',
      seedMatch: (row) => row.consumer === 'system.sms.send',
      seedLabel: 'system.sms.send',
      button: '新增消息定义',
      async fill() {
        await ui.select('消费者名称', secondaryMqConsumer.key);
        const topicInput = ui.dialog().getByLabel(/消息主题$/);
        assert.equal(
          await topicInput.isDisabled(),
          true,
          'MQ 表单消息主题必须为只读自动回填',
        );
        assert.equal(await topicInput.inputValue(), secondaryMqConsumer.topic);
        await ui.fill('描述', 'QA注册消费者独立验证');
      },
    },
  ]) {
    let id;
    const createResult = await test(
      `${config.title}：保留种子并使用独立处理器新增`,
      async () => {
        await goto(config.path);
        const pageRes = await api.request(
          `${config.prefix}/page?page=1&pageSize=50`,
        );
        assert.equal(pageRes.body.code, 0);
        const rows = pageRes.body.data.items;
        assert.ok(
          rows.some((item) => config.seedMatch(item)),
          `非本轮业务种子 ${config.seedLabel} 应保留存在，不得删除`,
        );
        id = await ui.create(config.button, config.prefix, config.fill);
        await settle();
        assert.ok(
          typeof id === 'string' && id.trim().length > 0,
          `${config.title} 新增未返回有效 id`,
        );
      },
    );
    if (createResult.status !== 'passed') continue;
    await test(`${config.title}：修改和批量删除`, async () => {
      await ui.rowButton(id, '修改');
      await settle();
      await ui.fill(
        config.title === '任务' ? '任务名称' : '描述',
        'QA更新验证',
      );
      await ui.responseDuring(`${config.prefix}/update`, 'PUT', () =>
        ui.dialog().getByRole('button', { name: '确认', exact: true }).click(),
      );
      await ui.dialog().waitFor({ state: 'hidden' });
      await settle();
      await ui.rows(id).locator('.vxe-cell--checkbox').last().click();
      await ui
        .main()
        .getByRole('button', { name: '批量删除', exact: true })
        .click();
      await ui.responseDuring(
        config.prefix +
          (config.title === 'MQ定义' ? '/delete' : '/delete-list'),
        'DELETE',
        () => ui.popconfirm(),
      );
    });
  }
  await test('任务同步：刷新现有定义、保留种子且不复活已删除任务', async () => {
    await goto('/infra/job');
    await ui
      .main()
      .getByRole('button', { name: '同步任务', exact: true })
      .click();
    await ui.responseDuring('/admin-api/infra/job/sync', 'POST', () =>
      ui.popconfirm(),
    );
    await ui.waitFullscreenLoadingHidden();
    await settle();
    const jobRes = await api.request(
      '/admin-api/infra/job/page?page=1&pageSize=50',
    );
    assert.equal(jobRes.body.code, 0);
    const jobs = jobRes.body.data.items;
    assert.ok(
      jobs.some((job) => job.handlerName === 'infra.job.log.clean'),
      '种子任务 infra.job.log.clean 不应被删除',
    );
    assert.ok(
      !jobs.some((job) => job.handlerName === secondaryJobHandler),
      `已删除的独立测试任务 ${secondaryJobHandler} 不应被同步复活`,
    );
  });
  await test('扫码登录：创建真实票据并轮询等待确认', async () => {
    const actor = await api.context.browser().newContext();
    let audit;
    try {
      const tab = await actor.newPage();
      audit = await observeActor(tab, api.routeFor, api.server.origin);
      await tab.goto(api.routeUrl('/auth/login'));
      const base = '/admin-api/system/auth/qr-login';
      const waitForPost = (action) =>
        tab.waitForResponse(
          (response) =>
            response.request().method() === 'POST' &&
            new URL(response.url()).pathname.endsWith(`${base}/${action}`),
          { timeout: 15_000 },
        );
      const [created, polled] = await Promise.all([
        waitForPost('create'),
        waitForPost('poll'),
        tab.getByRole('button', { name: '扫码登录', exact: true }).click(),
      ]);
      const issued = await created.json();
      assert.equal(issued.code, 0);
      assert.deepEqual(created.request().postDataJSON(), {});
      assert.ok(/^[\w-]{43}$/.test(issued.data.ticket));
      assert.ok(polled.request().postDataJSON().ticket === issued.data.ticket);
      const status = await polled.json();
      assert.equal(status.code, 0);
      assert.equal(status.data.status, 'waiting');
      await tab.getByRole('img', { name: '扫码登录', exact: true }).waitFor();
      await capturePageEvidence(tab, join(output, 'qr-demo'));
      return { status: status.data.status };
    } finally {
      await closeActor(actor, audit, api.actorFailure);
    }
  });
}
