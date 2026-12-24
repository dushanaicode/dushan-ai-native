import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { ElMessage } from 'element-plus';
import { createPinia } from 'pinia';
import { afterAll, describe, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { InfraCodegenTemplateTypeEnum } from '#/constants/enums';
import { setupI18n } from '#/locales';
import { useGridColumns } from '#/views/infra/codegen/data';
import CodegenEditPage from '#/views/infra/codegen/edit/index.vue';

import { registerLoadingDirective } from '../../dushan-frontend/packages/effects/common-ui/src';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const state = vi.hoisted(() => ({
  detailResponse: null as unknown,
  savedCalls: [] as Array<{ body: unknown; path: string }>,
}));

vi.mock('#/api/request', async () => {
  const { RequestClient } = await import('@vben/request');
  const requestClient = new RequestClient({
    adapter: async (config) => {
      const uri = requestClient.instance.getUri(config);
      const pathname = new URL(uri, 'https://request.test').pathname;
      if (pathname === '/infra/codegen/detail') {
        return {
          config,
          data: structuredClone(state.detailResponse),
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      }
      if (
        pathname === '/infra/codegen/table/list' ||
        pathname === '/system/dict/type/simple-list' ||
        pathname === '/system/permission/menu/simple-list'
      ) {
        return {
          config,
          data: [],
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      }
      if (pathname === '/infra/codegen/update') {
        const body =
          typeof config.data === 'string'
            ? JSON.parse(config.data)
            : config.data;
        state.savedCalls.push({ body, path: pathname });
        return {
          config,
          data: true,
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      }
      throw new Error(`Unexpected request: ${config.method} ${uri}`);
    },
  });
  requestClient.addResponseInterceptor({
    fulfilled: (response) => response.data,
  });
  return { requestClient };
});

vi.mock('#/services/dictionary/context', () => ({
  useDictionary: () => ({
    getDictOptions: (type: string) => {
      switch (type) {
        case DICT_TYPE.INFRA_BOOLEAN_STRING: {
          return [
            { label: '是', value: true },
            { label: '否', value: false },
          ];
        }
        case DICT_TYPE.INFRA_CODEGEN_FRONT_TYPE: {
          return [{ label: 'Vue3 Element Plus', value: 30 }];
        }
        case DICT_TYPE.INFRA_CODEGEN_SCENE: {
          return [{ label: '管理后台', value: 1 }];
        }
        case DICT_TYPE.INFRA_CODEGEN_TEMPLATE_TYPE: {
          return [
            { label: '单表', value: InfraCodegenTemplateTypeEnum.CRUD },
            { label: '树表', value: InfraCodegenTemplateTypeEnum.TREE },
            { label: '主子表', value: InfraCodegenTemplateTypeEnum.SUB },
          ];
        }
        default: {
          return [];
        }
      }
    },
  }),
}));

afterAll(() => vi.dynamicImportSettled(), 60_000);

function makeValidDetail() {
  return {
    columns: [
      {
        columnComment: '主键',
        columnName: 'id',
        createOperation: false,
        dataType: 'bigint',
        dictType: null,
        example: '1',
        fieldName: 'id',
        fieldType: 'int',
        htmlType: 'input',
        id: '201',
        listOperation: false,
        listOperationCondition: '=',
        listOperationResult: true,
        nullable: false,
        orderNo: 1,
        primaryKey: true,
        tableId: '101',
        updateOperation: false,
      },
    ],
    table: {
      author: 'original-author',
      businessName: 'demo_item',
      classComment: '示例表',
      className: 'DemoItem',
      createTime: '2026-06-01T00:00:00',
      dataSourceConfigId: '1',
      enableExport: true,
      frontType: 30,
      id: '101',
      masterTableId: null,
      moduleName: 'demo',
      parentMenuId: '0',
      remark: '旧备注',
      scene: 1,
      subJoinColumnId: null,
      subJoinMany: null,
      tableComment: '示例表',
      tableName: 'demo_item',
      templateType: 1,
      treeNameColumnId: null,
      treeParentColumnId: null,
      updateTime: '2026-06-01T00:00:00',
    },
  };
}

async function mountEditPage() {
  await initComponentAdapter();
  await initSetupVbenForm();
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/infra/codegen', component: { render: () => null } },
      { path: '/infra/codegen/edit', component: { render: () => null } },
    ],
  });
  await router.push('/infra/codegen/edit?id=101');
  await router.isReady();

  const app = createApp(CodegenEditPage);
  app.use(createPinia());
  app.use(router);
  registerLoadingDirective(app);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
  });
  await vi.dynamicImportSettled();
  return { host };
}

describe('代码生成编辑页解包与必填校验契约', () => {
  it('详情响应缺失 columns 时报错并禁用保存，禁止提交空列', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    state.savedCalls = [];
    const broken = makeValidDetail();
    state.detailResponse = { table: broken.table };

    const { host } = await mountEditPage();
    await vi.waitFor(
      () => expect(host.textContent).toContain('缺少字段配置列表'),
      { timeout: 5000 },
    );

    const stepNodes = host.querySelectorAll<HTMLElement>('.el-step');
    stepNodes[2]?.click();
    await nextTick();

    const saveButton = [...host.querySelectorAll<HTMLButtonElement>('button')].find(
      (btn) => btn.textContent?.trim() === '保存',
    );
    expect(saveButton).toBeTruthy();
    expect(saveButton?.disabled).toBe(true);
    expect(state.savedCalls).toHaveLength(0);
  });

  it('清空作者阻止提交且不回退旧值；清空备注提交 null 不复原旧备注', async () => {
    const errorSpy = vi
      .spyOn(ElMessage, 'error')
      .mockImplementation(() => ({ close: vi.fn() }) as never);
    onTestFinished(() => errorSpy.mockRestore());

    state.savedCalls = [];
    state.detailResponse = makeValidDetail();

    const { host } = await mountEditPage();
    await vi.waitFor(
      () => {
        const authorInput = host.querySelector<HTMLInputElement>(
          'input[placeholder="请输入作者"]',
        );
        expect(authorInput?.value).toBe('original-author');
      },
      { timeout: 5000 },
    );

    const authorInput = host.querySelector<HTMLInputElement>(
      'input[placeholder="请输入作者"]',
    )!;
    authorInput.value = '';
    authorInput.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();

    const nextButton = () =>
      [...host.querySelectorAll<HTMLButtonElement>('button')].find(
        (btn) => btn.textContent?.trim() === '下一步',
      )!;
    nextButton().click();
    await nextTick();
    // 作者为空时停留在第一步，不进入下一步也不提交
    expect(state.savedCalls).toHaveLength(0);

    // 填回作者并清空备注后，走完三步提交
    authorInput.value = 'new-author';
    authorInput.dispatchEvent(new Event('input', { bubbles: true }));
    const remarkTextarea = host.querySelector<HTMLTextAreaElement>(
      'textarea[placeholder="请输入备注"]',
    )!;
    remarkTextarea.value = '';
    remarkTextarea.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();

    nextButton().click();
    await vi.waitFor(
      () => {
        const prevBtn = [
          ...host.querySelectorAll<HTMLButtonElement>('button'),
        ].find((btn) => btn.textContent?.trim() === '上一步');
        expect(prevBtn?.style.display).not.toBe('none');
      },
      { timeout: 5000 },
    );
    nextButton().click();
    await vi.waitFor(
      () =>
        expect(
          [...host.querySelectorAll<HTMLButtonElement>('button')].some(
            (btn) => btn.textContent?.trim() === '保存',
          ),
        ).toBe(true),
      { timeout: 5000 },
    );

    const saveBtn = [...host.querySelectorAll<HTMLButtonElement>('button')].find(
      (btn) => btn.textContent?.trim() === '保存',
    )!;
    saveBtn.click();

    await vi.waitFor(
      () => {
        expect(errorSpy).not.toHaveBeenCalled();
        expect(state.savedCalls).toHaveLength(1);
      },
      { timeout: 5000 },
    );
    expect(state.savedCalls[0]!.body).toMatchObject({
      columns: [
        expect.objectContaining({
          columnName: 'id',
          id: '201',
        }),
      ],
      table: {
        author: 'new-author',
        parentMenuId: '0',
        remark: null,
      },
    });
  });

  it('列表数据源列在缺少数据源编号时直接报错，禁止空串查表', () => {
    const columns = useGridColumns(() => '主库') ?? [];
    const dsCol = columns.find((col) => col.field === 'dataSourceConfigId');
    expect(typeof dsCol?.formatter).toBe('function');
    const formatter = dsCol!.formatter as (params: {
      cellValue: unknown;
    }) => string;
    expect(formatter({ cellValue: '1' })).toBe('主库');
    expect(() => formatter({ cellValue: undefined })).toThrow();
    expect(() => formatter({ cellValue: '' })).toThrow();
  });
});
