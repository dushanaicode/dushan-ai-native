import { createApp, nextTick } from 'vue';
import { createMemoryHistory, createRouter } from 'vue-router';

import { createPinia } from 'pinia';
import { afterAll, expect, it, onTestFinished, vi } from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { DICT_TYPE } from '#/constants/dict-types';
import { InfraCodegenTemplateTypeEnum } from '#/constants/enums';
import { setupI18n } from '#/locales';
import CodegenEditPage from '#/views/infra/codegen/edit/index.vue';

import { FormApi } from '../../dushan-frontend/packages/@core/ui-kit/form-ui/src/form-api';
import { registerLoadingDirective } from '../../dushan-frontend/packages/effects/common-ui/src';
import { signedInSession } from './session-fixture';

vi.mock('#/services/session/runtime', () => import('./session-fixture'));

const { detailFixture, masterTableFixture, saved } = vi.hoisted(() => {
  const detailFixture = {
    columns: [
      {
        columnComment: '订单编号',
        columnName: 'order_id',
        createOperation: true,
        dataType: 'bigint',
        dictType: null,
        example: '1',
        fieldName: 'order_id',
        fieldType: 'int',
        htmlType: 'input',
        id: '201',
        listOperation: true,
        listOperationCondition: '=',
        listOperationResult: true,
        nullable: false,
        orderNo: 1,
        primaryKey: false,
        tableId: '101',
        updateOperation: true,
      },
    ],
    table: {
      author: 'tester',
      businessName: 'demo_item',
      classComment: '订单明细',
      className: 'DemoItem',
      createTime: '2026-06-01T00:00:00',
      dataSourceConfigId: '1',
      enableExport: true,
      frontType: 30,
      id: '101',
      masterTableId: null,
      moduleName: 'demo',
      parentMenuId: '0',
      remark: null,
      scene: 1,
      subJoinColumnId: null,
      subJoinMany: null,
      tableComment: '明细表',
      tableName: 'demo_item',
      templateType: 1,
      treeNameColumnId: null,
      treeParentColumnId: null,
      updateTime: '2026-06-01T00:00:00',
    },
  };
  const masterTableFixture = {
    author: 'tester',
    businessName: 'demo_order',
    classComment: '订单',
    className: 'DemoOrder',
    createTime: '2026-06-01T00:00:00',
    dataSourceConfigId: '1',
    enableExport: true,
    frontType: 30,
    id: '100',
    moduleName: 'demo',
    parentMenuId: '0',
    scene: 1,
    tableComment: '订单表',
    tableName: 'demo_order',
    templateType: 1,
    updateTime: '2026-06-01T00:00:00',
  };
  return { detailFixture, masterTableFixture, saved: vi.fn() };
});

vi.mock('#/api/request', async () => {
  const { RequestClient } = await import('@vben/request');
  const requestClient = new RequestClient({
    adapter: async (config) => {
      const uri = requestClient.instance.getUri(config);
      const pathname = new URL(uri, 'https://request.test').pathname;
      if (pathname === '/infra/codegen/detail') {
        return {
          config,
          data: structuredClone(detailFixture),
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      }
      if (pathname === '/infra/codegen/table/list') {
        return {
          config,
          data: [structuredClone(masterTableFixture)],
          headers: {},
          status: 200,
          statusText: 'OK',
        };
      }
      if (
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
        saved(pathname, body, config);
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

async function selectOption(
  host: HTMLElement,
  labelText: string,
  optionText: string,
) {
  const field = await vi.waitFor(() => {
    const label = [...host.querySelectorAll('label')].find((item) =>
      item.textContent?.includes(labelText),
    );
    const wrapper = label?.parentElement?.querySelector<HTMLElement>(
      '.el-select__wrapper',
    );
    expect(wrapper).toBeTruthy();
    return { container: label!.parentElement!, wrapper: wrapper! };
  });
  field.wrapper.click();
  await nextTick();
  const option = await vi.waitFor(() => {
    const matched = [
      ...document.querySelectorAll<HTMLElement>('[role="option"]'),
    ].find((item) => {
      const popper = item.closest<HTMLElement>('.el-popper');
      const hidden = popper?.style.display === 'none';
      return !hidden && item.textContent?.includes(optionText);
    });
    expect(matched).toBeTruthy();
    return matched!;
  });
  option.click();
  await nextTick();
  await vi.waitFor(() =>
    expect(field.container.textContent).toContain(optionText),
  );
}

it('单表切为主子表时 subJoinMany 回填为 null 仍可通过校验并保存', async () => {
  saved.mockClear();
  const validate = vi.spyOn(FormApi.prototype, 'validate');
  onTestFinished(() => validate.mockRestore());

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

  await vi.waitFor(() => {
    const tableNameInput = host.querySelector<HTMLInputElement>(
      'input[placeholder="请输入表名称"]',
    );
    expect(tableNameInput?.value).toBe('demo_item');
  });

  const clickButton = (text: string) => {
    const button = [...host.querySelectorAll('button')].find(
      (item) => item.textContent?.trim() === text,
    );
    expect(button).toBeTruthy();
    button!.click();
  };

  clickButton('下一步');
  await vi.waitFor(() => {
    const prevButton = [...host.querySelectorAll('button')].find(
      (item) => item.textContent?.trim() === '上一步',
    );
    expect(prevButton).toBeTruthy();
    expect(prevButton!.style.display).not.toBe('none');
  });
  clickButton('下一步');
  await vi.waitFor(() =>
    expect(
      [...host.querySelectorAll('button')].some(
        (item) => item.textContent?.trim() === '保存',
      ),
    ).toBe(true),
  );

  await selectOption(host, '生成模板', '主子表');
  await selectOption(host, '关联主表', 'demo_order：订单表');
  await selectOption(host, '关联字段', 'order_id：订单编号');

  validate.mockClear();
  clickButton('保存');

  await vi.waitFor(() => expect(saved).toHaveBeenCalledOnce());
  for (const result of validate.mock.results) {
    await expect(result.value).resolves.toMatchObject({ valid: true });
  }
  expect(saved).toHaveBeenCalledWith(
    '/infra/codegen/update',
    expect.objectContaining({
      table: expect.objectContaining({
        id: '101',
        masterTableId: '100',
        subJoinColumnId: '201',
        subJoinMany: true,
        templateType: InfraCodegenTemplateTypeEnum.SUB,
      }),
    }),
    expect.objectContaining({ __session: signedInSession }),
  );
});
