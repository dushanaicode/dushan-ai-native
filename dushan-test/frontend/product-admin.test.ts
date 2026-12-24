import type { Component } from 'vue';

import type { SpuDetail, SpuEdit } from '#/api/product/spu';
import type { FileValue } from '#/components';

import { createApp, defineComponent, h, nextTick, shallowRef } from 'vue';

import { loadLocaleMessages } from '@vben/locales';
import { useAccessStore } from '@vben/stores';

import { createPinia, setActivePinia } from 'pinia';
import {
  afterAll,
  beforeEach,
  describe,
  expect,
  it,
  onTestFinished,
  vi,
} from 'vitest';

import { initComponentAdapter } from '#/adapter/component';
import { initSetupVbenForm } from '#/adapter/form';
import { useVbenVxeGrid } from '#/adapter/vxe-table';
import { BusinessError } from '#/api/business-error';
import {
  createBrand,
  deleteBrand,
  getBrandPage,
  updateBrand,
} from '#/api/product/brand';
import {
  createCategory,
  deleteCategory,
  getCategoryList,
  updateCategory,
} from '#/api/product/category';
import {
  createProperty,
  deleteProperty,
  getPropertyPage,
  updateProperty,
} from '#/api/product/property';
import {
  createSpu,
  deleteSpu,
  getSpu,
  getSpuPage,
  updateSpu,
  updateSpuStatus,
} from '#/api/product/spu';
import { $t, setupI18n } from '#/locales';
import { menusToRoutes } from '#/router/menu-adapter';
import BrandPage from '#/views/product/brand/index.vue';
import CategoryPage from '#/views/product/category/index.vue';
import BaseForm from '#/views/product/modules/base-form.vue';
import Images from '#/views/product/modules/images.vue';
import * as operation from '#/views/product/operation';
import PropertyPage from '#/views/product/property/index.vue';
import SpuPage from '#/views/product/spu/index.vue';
import SpuForm from '#/views/product/spu/modules/form.vue';
import Picker from '#/views/product/spu/modules/picker.vue';
import SkuTable from '#/views/product/spu/modules/sku-table.vue';
import {
  applyBatch,
  available,
  dimensionsOf,
  draft,
  emptyRow,
  generate,
  parseFen,
  specKey,
  toSkus,
} from '#/views/product/spu/sku';

import en from '../../dushan-frontend/apps/web-ele/src/locales/langs/en-US/product.json';
import zh from '../../dushan-frontend/apps/web-ele/src/locales/langs/zh-CN/product.json';
import { useVbenModal } from '../../dushan-frontend/packages/effects/common-ui/src';
import { signedInSession } from './session-fixture';

const requestClient = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  delete: vi.fn(),
  upload: vi.fn(),
}));
vi.mock('#/api/request', () => ({ requestClient }));
vi.mock('#/services/session/runtime', () => import('./session-fixture'));
const gridSetup = vi.fn();
const row = shallowRef<object>({});
vi.mock('#/adapter/vxe-table', async () => {
  const { default: TableAction } =
    await import('#/components/table-action/table-action.vue');
  return {
    TableAction,
    useVbenVxeGrid: vi.fn((options: unknown) => [
      defineComponent({
        setup(_props, { slots }) {
          gridSetup(options);
          return () =>
            h('div', [
              slots['toolbar-tools']!(),
              slots.actions!({ row: row.value }),
            ]);
        },
      }),
      { query: vi.fn() },
    ]),
  };
});

const image = '/admin-api/infra/file/51/get/usage/public-image/shirt.webp';
const edit: SpuEdit = {
  fulfillmentType: 'EXPRESS',
  name: '山色短袖',
  categoryId: '12',
  brandId: '21',
  description: '纯棉短袖',
  sort: 0,
  imageUrls: [image],
  skus: [
    {
      id: null,
      specs: [
        { propertyId: '31', valueId: '311' },
        { propertyId: '32', valueId: '321' },
      ],
      priceFen: 1299,
      marketPriceFen: 1599,
      costPriceFen: 700,
      stock: 6,
      barcode: '000123',
      imageUrl: null,
    },
    {
      id: null,
      specs: [
        { propertyId: '32', valueId: '322' },
        { propertyId: '31', valueId: '312' },
      ],
      priceFen: 1499,
      marketPriceFen: null,
      costPriceFen: 0,
      stock: 0,
      barcode: null,
      imageUrl: null,
    },
  ],
};
const detail: SpuDetail = {
  ...edit,
  id: '41',
  version: 2,
  status: 1,
  categoryName: '短袖',
  brandName: '山色',
  coverUrl: image,
  skuCount: 2,
  totalStock: 6,
  reservedStock: 0,
  availableStock: 6,
  minPriceFen: 1299,
  maxPriceFen: 1499,
  skus: edit.skus.map((sku, index) => ({
    ...sku,
    id: String(61 + index),
    reservedStock: 0,
    availableStock: sku.stock,
    specs: sku.specs.map((pair) => ({
      ...pair,
      propertyName: pair.propertyId === '31' ? '颜色' : '尺码',
      valueName: (
        { '311': '黑', '312': '白', '321': 'S', '322': 'M' } as Record<
          string,
          string
        >
      )[pair.valueId]!,
    })),
  })),
};
const version = { id: '41', version: 2 };
const update = {
  ...edit,
  ...version,
  skus: edit.skus.map((sku, index) => ({ ...sku, id: detail.skus[index]!.id })),
};
const categories = [
  {
    id: '11',
    parentId: '0',
    name: '服饰',
    status: 1,
    sort: 0,
    version: 1,
    imageUrl: null,
  },
  {
    id: '12',
    parentId: '11',
    name: '短袖',
    status: 1,
    sort: 0,
    version: 1,
    imageUrl: null,
  },
];
const allCodes = [
  ...['brand', 'category', 'property', 'spu'].flatMap((kind) =>
    ['query', 'create', 'update', 'delete'].map(
      (action) => 'product:' + kind + ':' + action,
    ),
  ),
  'product:spu:update-status',
];

afterAll(() => vi.dynamicImportSettled(), 60_000);

beforeEach(() => {
  vi.resetAllMocks();
  setActivePinia(createPinia());
  signedInSession.generation = 'editor';
  row.value = detail;
});
async function mount(component: Component, codes = allCodes) {
  await initComponentAdapter();
  await initSetupVbenForm();
  const pinia = createPinia();
  setActivePinia(pinia);
  const store = useAccessStore(pinia);
  store.setAccessCodes(codes);
  const app = createApp(component);
  app.use(pinia);
  await setupI18n(app);
  const host = document.createElement('div');
  document.body.append(host);
  app.mount(host);
  onTestFinished(() => {
    app.unmount();
    host.remove();
    signedInSession.generation = 'editor';
  });
  await nextTick();
  return { host, store };
}
async function open(component: Component, target: object, codes = allCodes) {
  const [Form, modal] = useVbenModal({
    connectedComponent: component,
    destroyOnClose: true,
  });
  await mount({ render: () => h(Form) }, codes);
  modal.setData(target).open();
  return modal;
}
const timeout = { timeout: 5000 };

describe('商品管理契约', () => {
  it.each([
    ['create', '新增商品', 'Create product'],
    ['edit', '修改商品', 'Modify product'],
    ['detail', '商品详情', 'Product details'],
  ] as const)('商品 %s 弹窗显示中英文标题', async (kind, zhTitle, enTitle) => {
    if (kind !== 'create') requestClient.get.mockResolvedValueOnce(detail);
    requestClient.get.mockResolvedValue(categories);
    await open(SpuForm, kind === 'create' ? { kind } : { kind, id: '41' });
    const title = () =>
      document.querySelector('[role="dialog"] h2')?.textContent.trim();
    await vi.waitFor(() => expect(title()).toBe(zhTitle), timeout);
    onTestFinished(() => loadLocaleMessages('zh-CN'));
    await loadLocaleMessages('en-US');
    await vi.waitFor(() => expect(title()).toBe(enTitle), timeout);
  });

  it('18 个管理端请求保留分页、字符串 ID、零值、空值和版本', async () => {
    const cfg = { signal: new AbortController().signal };
    const page = { page: 1, pageSize: 10 };
    const empty = { items: [], total: 0 };
    requestClient.get
      .mockResolvedValueOnce(categories)
      .mockResolvedValue(empty);
    await expect(getCategoryList(cfg)).resolves.toEqual(categories);
    expect(requestClient.get).toHaveBeenCalledWith(
      '/product/category/list',
      cfg,
    );
    await getBrandPage({ ...page, status: 0 }, cfg);
    await getPropertyPage(page, cfg);
    await getSpuPage(
      { ...page, status: 0, categoryId: '9223372036854775807' },
      cfg,
    );
    expect(requestClient.get.mock.calls.slice(1)).toEqual([
      ['/product/brand/page', { ...cfg, params: { ...page, status: 0 } }],
      ['/product/property/page', { ...cfg, params: page }],
      [
        '/product/spu/page',
        {
          ...cfg,
          params: { ...page, status: 0, categoryId: '9223372036854775807' },
        },
      ],
    ]);
    requestClient.get.mockResolvedValueOnce(detail);
    await expect(getSpu('41', cfg)).resolves.toEqual(detail);
    expect(requestClient.get).toHaveBeenLastCalledWith('/product/spu/get', {
      ...cfg,
      params: { id: '41' },
    });
    const base = { name: '服饰', sort: 0, imageUrl: null, status: 1 as const };
    const brand = { name: '山色', sort: 0, logoUrl: null, status: 0 as const };
    const property = { name: '颜色', values: [{ id: null, name: '黑' }] };
    await createCategory({ ...base, parentId: '0' }, cfg);
    await createBrand(brand, cfg);
    await createProperty(property, cfg);
    await createSpu(edit, cfg);
    expect(requestClient.post.mock.calls).toEqual([
      ['/product/category/create', { ...base, parentId: '0' }, cfg],
      ['/product/brand/create', brand, cfg],
      ['/product/property/create', property, cfg],
      ['/product/spu/create', edit, cfg],
    ]);
    await updateCategory({ ...base, ...version }, cfg);
    await updateBrand({ ...brand, ...version }, cfg);
    await updateProperty({ ...property, ...version }, cfg);
    await updateSpu(update, cfg);
    await updateSpuStatus({ ...version, status: 0 }, cfg);
    expect(requestClient.put.mock.calls).toEqual([
      ['/product/category/update', { ...base, ...version }, cfg],
      ['/product/brand/update', { ...brand, ...version }, cfg],
      ['/product/property/update', { ...property, ...version }, cfg],
      ['/product/spu/update', update, cfg],
      ['/product/spu/update-status', { ...version, status: 0 }, cfg],
    ]);
    for (const remove of [
      deleteCategory,
      deleteBrand,
      deleteProperty,
      deleteSpu,
    ])
      await remove(version, cfg);
    expect(requestClient.delete.mock.calls).toEqual(
      ['category', 'brand', 'property', 'spu'].map((kind) => [
        '/product/' + kind + '/delete',
        { ...cfg, params: version },
      ]),
    );
    requestClient.get.mockResolvedValueOnce({ total: 0 });
    await expect(getSpuPage(page, cfg)).rejects.toThrow();
  });
  it('双语词条和占位符一致，种子标题按编号与原名匹配', () => {
    const { entity: zhEntity, ...zhMessages } = zh;
    const { entity: enEntity, ...enMessages } = en;
    function placeholders(messages: Record<string, string>) {
      return Object.fromEntries(
        Object.entries(messages).map(([key, text]) => [
          key,
          text.match(/\{\d+\}/g),
        ]),
      );
    }
    expect(placeholders(zhMessages)).toEqual(placeholders(enMessages));
    expect(placeholders(zhEntity)).toEqual(placeholders(enEntity));
    const node = {
      id: '10000000600401',
      path: '/product/spu',
      kind: 'page' as const,
      title: '商品列表',
      component: '/product/spu/index.vue',
      order: 1,
      children: [],
    };
    const routes = menusToRoutes(
      [node, { ...node, id: '2', path: '/other' }],
      {
        '../views/_core/fallback/coming-soon.vue': {},
        '../views/product/spu/index.vue': {},
      },
      {},
      new Set(),
    );
    expect(routes.map((route) => route.meta!.title)).toEqual([
      'product.spu',
      '商品列表',
    ]);
    node.title = '我的商品';
    expect(
      menusToRoutes(
        [node],
        { '../views/_core/fallback/coming-soon.vue': {} },
        {},
        new Set(),
      )[0]!.meta!.title,
    ).toBe('我的商品');
  });
  it('金额仅接受十进制，售价最低一分，边界不舍入', async () => {
    await mount({ render: () => null });
    expect(
      ['12.99', '0', '0.01', '0.1', '99999999.99'].map((value) =>
        parseFen(value),
      ),
    ).toEqual([1299, 0, 1, 10, 9_999_999_999]);
    for (const value of [
      '',
      '0.001',
      '-1',
      '1e3',
      '1.',
      ' 1',
      '100000000',
      '.01',
    ])
      expect(() => parseFen(value)).toThrow(RangeError);
    expect(() => toSkus([{ ...emptyRow([]), price: '0', stock: '0' }])).toThrow(
      $t('product.positivePrice'),
    );
    expect(toSkus([{ ...emptyRow([]), price: '0.01', stock: '0' }])).toEqual([
      {
        id: null,
        specs: [],
        priceFen: 1,
        marketPriceFen: null,
        costPriceFen: null,
        stock: 0,
        barcode: null,
        imageUrl: null,
      },
    ]);
  });
  it('按十进制字符串排键，缺省组合不复活，显式重算恢复原编号与草稿', () => {
    expect(
      specKey([
        { propertyId: '9223372036854775807', valueId: '7' },
        { propertyId: '9223372036854775806', valueId: '8' },
        { propertyId: '9', valueId: '1' },
      ]),
    ).toBe('9:1,9223372036854775806:8,9223372036854775807:7');
    const rows = detail.skus.map((sku) => draft(sku));
    expect(toSkus(rows)).toEqual(update.skus);
    const choices = dimensionsOf(detail.skus).toReversed();
    const changed = { ...rows[0]!, price: '1.23', image, stock: '0' };
    const next = generate(choices, [changed], detail.skus);
    expect(next.map((row) => row.id)).toEqual(['61', null, null, '62']);
    expect(next[0]).toMatchObject({
      price: '1.23',
      stock: '0',
      image,
      barcode: '000123',
    });
    expect(next[3]).toMatchObject({ price: '14.99', costPrice: '0.00' });
  });
  it('生成前拦 101 行和第 4 维，允许 100 行', async () => {
    await mount({ render: () => null });
    const values = Array.from({ length: 100 }, (_, i) => ({
      id: String(i + 1),
      name: String(i),
    }));
    const dimension = {
      id: '1',
      name: '尺寸',
      selected: values.map((item) => item.id),
      values,
    };
    expect(generate([dimension], [], [])).toHaveLength(100);
    dimension.selected.push('101');
    expect(() => generate([dimension], [], [])).toThrow($t('product.limit'));
    expect(() =>
      generate(
        [1, 2, 3, 4].map((id) => ({
          ...dimension,
          id: String(id),
          selected: ['1'],
        })),
        [],
        [],
      ),
    ).toThrow($t('product.limit'));
  });
  it('批填只影响勾选行与字段，允许清空市场价和零库存，错误时不部分修改', async () => {
    await mount({ render: () => null });
    const rows = detail.skus.map((sku) => draft(sku));
    rows[0]!.selected = true;
    const zero = { price: '0', marketPrice: '', costPrice: '', stock: '0' };
    expect(() =>
      applyBatch(rows, ['price', 'stock'], {
        ...zero,
        price: '0.01',
        stock: '2.5',
      }),
    ).toThrow($t('product.stockRule'));
    expect(toSkus(rows)).toEqual(update.skus);
    expect(() =>
      applyBatch(rows, ['price', 'marketPrice', 'stock'], zero),
    ).toThrow($t('product.positivePrice'));
    expect(toSkus(rows)).toEqual(update.skus);
    applyBatch(rows, ['price', 'marketPrice', 'stock'], {
      ...zero,
      price: '0.01',
    });
    expect(toSkus(rows)).toEqual([
      { ...update.skus[0], priceFen: 1, marketPriceFen: null, stock: 0 },
      update.skus[1],
    ]);
    rows[1]!.barcode = '000123';
    expect(() => toSkus(rows)).toThrow(
      $t('product.rowError', [2, $t('product.barcodeRule')]),
    );
    rows[1]!.uploadBlocked = true;
    expect(() => toSkus(rows)).toThrow($t('product.uploadBlocked'));
  });
});

describe('商品管理交互', () => {
  it.each([
    ['category', CategoryPage],
    ['brand', BrandPage],
    ['property', PropertyPage],
    ['spu', SpuPage],
  ] as const)(
    '%s 只读不显示写动作，拒绝查询后卸载旧数据',
    async (kind, page) => {
      row.value =
        kind === 'category' ? categories[0]! : { ...detail, status: 0 };
      const { host } = await mount(page, ['product:' + kind + ':query']);
      for (const action of [
        'create',
        'createRoot',
        'createChild',
        'edit',
        'delete',
        'publish',
      ])
        expect(host.textContent).not.toContain($t('product.' + action));
      if (kind === 'spu') {
        expect(host.textContent).toContain($t('product.detail'));
        expect(
          gridSetup.mock.calls[0]![0].formOptions.schema.map(
            (item: { fieldName: string }) => item.fieldName,
          ),
        ).toEqual(['keyword', 'status']);
      }
      const load = () =>
        gridSetup.mock.calls[0]![0].gridOptions.proxyConfig.ajax.query(
          { page: { currentPage: 1, pageSize: 10 } },
          {},
        );
      requestClient.get.mockRejectedValueOnce(new Error('offline'));
      await expect(load()).rejects.toThrow('offline');
      expect(host.textContent).toContain($t('product.loadFailed'));
      requestClient.get.mockRejectedValueOnce(
        new BusinessError(
          { code: 1_004_007, data: null, error: null, message: 'denied' },
          {},
        ),
      );
      await expect(load()).rejects.toThrow('denied');
      await nextTick();
      expect(host.textContent).toContain($t('product.denied'));
    },
  );
  it('真实 VxeGrid 在最低价不变时刷新最高价，删除最高价 SKU 后区间收窄', async () => {
    const actual = await vi.importActual<typeof import('#/adapter/vxe-table')>(
      '#/adapter/vxe-table',
    );
    const grid = vi.mocked(useVbenVxeGrid);
    grid.mockImplementationOnce(actual.useVbenVxeGrid);
    const page = (maxPriceFen: number, skuCount: number) => ({
      items: [{ ...detail, maxPriceFen, skuCount }],
      total: 1,
    });
    requestClient.get
      .mockResolvedValueOnce(page(1499, 2))
      .mockResolvedValueOnce(page(1599, 2))
      .mockResolvedValueOnce(page(1299, 1));
    const { host } = await mount(SpuPage, ['product:spu:query']);
    const checkPrice = (price: string) =>
      vi.waitFor(
        () =>
          expect(host.querySelector('.vxe-table--body')?.textContent).toContain(
            price,
          ),
        timeout,
      );
    await checkPrice('12.99 – 14.99');
    const [, api] = grid.mock.results[0]!.value;
    await api.query();
    await checkPrice('12.99 – 15.99');
    await api.query();
    await checkPrice('12.99 – 12.99');
  });
  it('在售行可编辑、下架，不可删除，缺任何基础查询权都不可编辑', async () => {
    const { host, store } = await mount(SpuPage);
    expect(host.textContent).toContain($t('product.edit'));
    expect(host.textContent).toContain($t('product.unpublish'));
    expect(host.textContent).not.toContain($t('product.delete'));
    row.value = { ...detail, status: 0 };
    await nextTick();
    expect(host.textContent).toContain($t('product.delete'));
    for (const code of operation.editorQueries) {
      store.setAccessCodes(allCodes.filter((item) => item !== code));
      await nextTick();
      expect(host.textContent).not.toContain($t('product.edit'));
      expect(host.textContent).not.toContain($t('product.create'));
      expect(host.textContent).toContain($t('product.publish'));
    }
  });
  it.each(['brand', 'property'] as const)(
    '%s 展开并完成加载仅请求一次，不由弹层显隐重复触发',
    async (kind) => {
      const { host } = await mount({
        render: () => h(Picker, { kind, enabledOnly: true }),
      });
      let resolve!: (value: unknown) => void;
      requestClient.get.mockImplementation(
        () =>
          new Promise((done) => {
            resolve = done;
          }),
      );
      host.querySelector<HTMLElement>('.el-select__wrapper')!.click();
      await nextTick();
      await nextTick();
      expect(requestClient.get).toHaveBeenCalledOnce();
      const [path, config] = requestClient.get.mock.calls[0]!;
      expect(path).toBe('/product/' + kind + '/page');
      expect(config.params).toEqual(
        kind === 'brand'
          ? { page: 1, pageSize: 10, status: 1 }
          : { page: 1, pageSize: 10 },
      );
      resolve({ items: [{ id: '21', name: '山色' }], total: 1 });
      await vi.waitFor(
        () =>
          expect(
            document.querySelector('.el-select-dropdown__item')?.textContent,
          ).toContain('山色'),
        timeout,
      );
      expect(requestClient.get).toHaveBeenCalledOnce();
    },
  );
  it('新建必选交付方式，拒绝零价，保留零库存、空图与空规格', async () => {
    requestClient.get.mockResolvedValue(categories);
    const modal = await open(SpuForm, { kind: 'create' });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    await vi.dynamicImportSettled();
    function type(selector: string, value: string) {
      const input = document.querySelector<HTMLInputElement>(selector)!;
      input.value = value;
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
    type('form input.el-input__inner', ' 短袖 ');
    type('tbody input[aria-label="1 · ' + $t('product.price') + '"]', '0');
    type('tbody input[aria-label="1 · ' + $t('product.stock') + '"]', '0');
    document.querySelector<HTMLElement>('form .el-select__wrapper')!.click();
    const option = await vi.waitFor(() => {
      const child = [
        ...document.querySelectorAll<HTMLElement>('.el-tree-node__content'),
      ].find((item) => item.textContent.includes('短袖'));
      expect(child).toBeTruthy();
      return child!;
    }, timeout);
    option.click();
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          $t('product.chooseFulfillment'),
        ),
      timeout,
    );
    expect(requestClient.post).not.toHaveBeenCalled();
    document
      .querySelector<HTMLInputElement>('input[type="radio"][value="MANUAL"]')!
      .click();
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          $t('product.positivePrice'),
        ),
      timeout,
    );
    expect(requestClient.post).not.toHaveBeenCalled();
    type('tbody input[aria-label="1 · ' + $t('product.price') + '"]', '0.01');
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.post).toHaveBeenCalledOnce(),
      timeout,
    );
    expect(requestClient.post.mock.calls[0]!.slice(0, 2)).toEqual([
      '/product/spu/create',
      {
        name: '短袖',
        fulfillmentType: 'MANUAL',
        categoryId: '12',
        brandId: null,
        sort: 0,
        imageUrls: [],
        description: null,
        skus: [
          {
            id: null,
            specs: [],
            barcode: null,
            imageUrl: null,
            priceFen: 1,
            stock: 0,
            marketPriceFen: null,
            costPriceFen: null,
          },
        ],
      },
    ]);
  });
  it('上传中禁止调序、移除与另开一批，失败后操作旧图或上传其他图不能放行', async () => {
    const second = image.replace('shirt', 'second');
    const third = image.replace('shirt', 'third');
    const urls = shallowRef<FileValue>([image, second]);
    const blocked = shallowRef(false);
    const { host } = await mount({
      render: () =>
        h(Images, {
          multiple: true,
          modelValue: urls.value,
          blocked: blocked.value,
          'onUpdate:modelValue': (value: FileValue) => (urls.value = value),
          'onUpdate:blocked': (value: boolean) => (blocked.value = value),
        }),
    });
    const input = host.querySelector<HTMLInputElement>('input[type="file"]')!;
    function choose(name: string) {
      const file = new File(['x'], name, { type: 'image/png' });
      Object.defineProperty(input, 'files', {
        value: [file],
        configurable: true,
      });
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }
    const button = (key: string) =>
      [...host.querySelectorAll('button')].find(
        (item) => item.textContent.trim() === $t('product.' + key),
      )!;
    let finish!: (url: string) => void;
    requestClient.upload.mockReturnValueOnce(
      new Promise<string>((resolve) => {
        finish = resolve;
      }),
    );
    choose('third.png');
    await nextTick();
    expect(blocked.value).toBe(true);
    expect(input.disabled).toBe(true);
    const arrows =
      host.querySelectorAll<HTMLButtonElement>('button[aria-label]');
    expect(arrows).toHaveLength(4);
    for (const arrow of arrows) expect(arrow.disabled).toBe(true);
    expect(button('remove').disabled).toBe(true);
    arrows[1]!.click();
    button('remove').click();
    choose('another.png');
    expect(requestClient.upload).toHaveBeenCalledOnce();
    finish(third);
    await vi.waitFor(
      () => expect(urls.value).toEqual([image, second, third]),
      timeout,
    );
    expect(blocked.value).toBe(false);

    requestClient.upload.mockRejectedValueOnce(new Error('offline'));
    choose('failed.png');
    await vi.waitFor(
      () => expect(button('discardUpload')).toBeDefined(),
      timeout,
    );
    button('remove').click();
    await nextTick();
    expect(urls.value).toEqual([second, third]);
    expect(blocked.value).toBe(true);
    requestClient.upload.mockResolvedValueOnce(image);
    choose('other.png');
    await vi.waitFor(
      () => expect(urls.value).toEqual([second, third, image]),
      timeout,
    );
    expect(blocked.value).toBe(true);
    button('discardUpload').click();
    await nextTick();
    expect(blocked.value).toBe(false);
  });
  it('公开图上传中或上传失败时不提交，重传成功后可以排序并按原地址保存', async () => {
    requestClient.get
      .mockResolvedValueOnce(detail)
      .mockResolvedValue(categories);
    const modal = await open(SpuForm, { kind: 'edit', id: '41' });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    const file = new File(['x'], 'photo.png', { type: 'image/png' });
    const input = document.querySelector<HTMLInputElement>(
      'input[type="file"][multiple]',
    )!;
    function choose() {
      Object.defineProperty(input, 'files', {
        value: [file],
        configurable: true,
      });
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }
    let fail!: (error: Error) => void;
    const pending = new Promise<string>((_resolve, reject) => {
      fail = reject;
    });
    requestClient.upload.mockReturnValueOnce(pending);
    choose();
    await vi.waitFor(
      () => expect(requestClient.upload).toHaveBeenCalledOnce(),
      timeout,
    );
    expect(requestClient.upload.mock.calls[0]!.slice(0, 2)).toEqual([
      '/infra/file/business-upload',
      { file, usage: 'public-image' },
    ]);
    modal.onConfirm();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          $t('product.uploadBlocked'),
        ),
      timeout,
    );
    fail(new Error('offline'));
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          $t('product.discardUpload'),
        ),
      timeout,
    );
    modal.onConfirm();
    await vi.waitFor(
      () => expect(modal.store.state.submitting).toBe(false),
      timeout,
    );
    expect(requestClient.put).not.toHaveBeenCalled();
    const photo = '/admin-api/infra/file/51/get/usage/public-image/photo.png';
    requestClient.upload.mockResolvedValueOnce(photo);
    choose();
    const previous = await vi.waitFor(() => {
      const buttons = document.querySelectorAll<HTMLButtonElement>(
        'button[aria-label="' + $t('product.previous') + '"]',
      );
      expect(buttons).toHaveLength(2);
      return buttons[1]!;
    }, timeout);
    previous.click();
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.put).toHaveBeenCalledOnce(),
      timeout,
    );
    expect(requestClient.put.mock.calls[0]![1]).toEqual({
      ...update,
      imageUrls: [photo, image],
    });
  });
  it('有占用的 SKU 禁止移除，批填和提交不得低于占用，保存只传实有量', async () => {
    const held = detail.skus.map((sku, i) =>
      i === 0 ? { ...sku, reservedStock: 2, availableStock: 4 } : sku,
    );
    const { host } = await mount({
      render: () => h(SkuTable, { skus: held, readonly: false }),
    });
    const rows = held.map((sku) => draft(sku));
    expect(rows.map((sku) => available(sku))).toEqual([4, 0]);
    for (const row of rows) row.selected = true;
    expect(() =>
      applyBatch(rows.toReversed(), ['stock'], {
        price: '',
        marketPrice: '',
        costPrice: '',
        stock: '1',
      }),
    ).toThrow($t('product.reservedMinimum', [2]));
    expect(toSkus(rows)).toStrictEqual(update.skus);
    rows[0]!.stock = '2';
    expect(available(rows[0]!)).toBe(0);
    expect(toSkus(rows)[0]!.stock).toBe(2);
    rows[0]!.stock = '1';
    expect(() => toSkus(rows)).toThrow($t('product.reservedMinimum', [2]));
    const removeButtons = host.querySelectorAll<HTMLButtonElement>(
      'tbody button.el-button--danger',
    );
    expect([...removeButtons].map((button) => button.disabled)).toEqual([
      true,
      false,
    ]);
  });
  it('只读详情不请求选择器且不能写入', async () => {
    requestClient.get.mockResolvedValueOnce(detail);
    const modal = await open(SpuForm, { kind: 'detail', id: '41' }, [
      'product:spu:query',
    ]);
    await vi.waitFor(
      () => expect(document.body.textContent).toContain('000123'),
      timeout,
    );
    expect(document.body.textContent).toContain('12.99');
    expect(document.body.textContent).toContain('14.99');
    modal.onConfirm();
    expect(requestClient.get).toHaveBeenCalledTimes(1);
    expect(requestClient.put).not.toHaveBeenCalled();
  });
  it.each([
    [1_012_002, 'unknown', 0],
    [1_012_017, 'afterCommit', 1],
  ] as const)(
    '提交返回 %i 时阻止重复保存，按提交结果提示和刷新',
    async (code, key, count) => {
      const request = vi
        .fn()
        .mockRejectedValue(
          new BusinessError(
            { code, data: null, error: null, message: 'failed' },
            {},
          ),
        );
      const refresh = vi.fn();
      let op!: ReturnType<typeof operation.useProductOperation>;
      await mount({
        setup() {
          op = operation.useProductOperation();
          return () => null;
        },
      });
      const submit = () => op.save(['product:spu:create'], request, refresh);
      await submit();
      await submit();
      expect(request).toHaveBeenCalledOnce();
      expect(op.blocked.value).toBe(true);
      expect(op.problem.value).toBe($t('product.' + key));
      expect(refresh).toHaveBeenCalledTimes(count);
    },
  );
  it('在售保存沿用打开时的版本，只提交原两行，冲突时保留表单并阻止再交', async () => {
    requestClient.get
      .mockResolvedValueOnce(detail)
      .mockResolvedValue(categories);
    const modal = await open(SpuForm, { kind: 'edit', id: '41' });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    requestClient.put.mockRejectedValueOnce(
      new BusinessError(
        { code: 1_007_001_001, data: null, error: null, message: 'conflict' },
        {},
      ),
    );
    modal.onConfirm();
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.put).toHaveBeenCalledOnce(),
      timeout,
    );
    expect(requestClient.put.mock.calls[0]!.slice(0, 2)).toEqual([
      '/product/spu/update',
      update,
    ]);
    expect(modal.store.state.isOpen).toBe(true);
    expect(document.body.textContent).toContain($t('product.conflict'));
    modal.onConfirm();
    await nextTick();
    expect(requestClient.put).toHaveBeenCalledOnce();
  });
  it('勾选整表批填零库存和一分售价，未选价格和条码保持原样', async () => {
    const table = shallowRef<InstanceType<typeof SkuTable>>();
    const { host } = await mount({
      render: () =>
        h(SkuTable, { ref: table, skus: detail.skus, readonly: false }),
    });
    host
      .querySelector<HTMLInputElement>('thead input[type="checkbox"]')!
      .click();
    for (const field of ['price', 'stock']) {
      const input = host.querySelector<HTMLInputElement>(
        'input[aria-label="' +
          $t('product.batch') +
          $t('product.' + field) +
          '"]',
      )!;
      input
        .closest('.w-40')!
        .querySelector<HTMLInputElement>('input[type="checkbox"]')!
        .click();
      await nextTick();
      expect(input.disabled).toBe(false);
      input.value = field === 'price' ? '0.01' : '0';
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await nextTick();
    }
    const apply = [...host.querySelectorAll('button')].find(
      (button) => button.textContent.trim() === $t('product.apply', [2]),
    )!;
    apply.click();
    await nextTick();
    expect(table.value!.collect()).toEqual(
      update.skus.map((sku) => ({ ...sku, priceFen: 1, stock: 0 })),
    );
    expect(
      host.querySelector<HTMLInputElement>(
        'tbody input[aria-label="1 · ' + $t('product.price') + '"]',
      )!.value,
    ).toBe('0.01');
    expect(requestClient.put).not.toHaveBeenCalled();
  });
  it('服务端 422 指向实际行和金额字段，改正后可按原版本保存', async () => {
    requestClient.get
      .mockResolvedValueOnce(detail)
      .mockResolvedValue(categories);
    const modal = await open(SpuForm, { kind: 'edit', id: '41' });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    requestClient.put.mockRejectedValueOnce(
      new BusinessError(
        {
          code: 422,
          data: null,
          error: {
            fields: [{ field: 'skus[1].priceFen', message: '金额无效' }],
          },
          message: '校验失败',
        },
        {},
      ),
    );
    modal.onConfirm();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          $t('product.rowError', [2, $t('product.price') + ' · 金额无效']),
        ),
      timeout,
    );
    const input = document.querySelector<HTMLInputElement>(
      'tbody input[aria-label="2 · ' + $t('product.price') + '"]',
    )!;
    input.value = '15';
    input.dispatchEvent(new Event('input', { bubbles: true }));
    await nextTick();
    requestClient.put.mockResolvedValueOnce(true);
    modal.onConfirm();
    await vi.waitFor(
      () => expect(modal.store.state.isOpen).toBe(false),
      timeout,
    );
    expect(requestClient.put.mock.calls[1]![1]).toEqual({
      ...update,
      skus: [update.skus[0], { ...update.skus[1], priceFen: 1500 }],
    });
  });
  it('在售移去主图后不允许提交', async () => {
    requestClient.get
      .mockResolvedValueOnce(detail)
      .mockResolvedValue(categories);
    const modal = await open(SpuForm, { kind: 'edit', id: '41' });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    const remove = [...document.querySelectorAll('button')].find(
      (button) => button.textContent.trim() === $t('product.remove'),
    )!;
    remove.click();
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain($t('product.needCover')),
      timeout,
    );
    expect(requestClient.put).not.toHaveBeenCalled();
  });
  it('取消丢行确认，原始组合和输入不变', async () => {
    const confirm = vi.spyOn(operation, 'confirmed').mockResolvedValue(false);
    onTestFinished(() => confirm.mockRestore());
    const table = shallowRef<InstanceType<typeof SkuTable>>();
    const { host } = await mount({
      render: () =>
        h(SkuTable, { ref: table, skus: detail.skus, readonly: false }),
    });
    const button = [...host.querySelectorAll('button')].find(
      (el) =>
        el.textContent.trim() === $t('product.remove') && el.closest('td'),
    );
    button!.click();
    await vi.waitFor(() => expect(confirm).toHaveBeenCalledOnce(), timeout);
    await nextTick();
    expect(table.value!.collect()).toEqual(update.skus);
  });
  it('编辑分类锁定上级并保留状态和版本，不发 parentId', async () => {
    const modal = await open(BaseForm, {
      kind: 'category',
      parentId: '11',
      parentName: '服饰',
      row: categories[1],
    });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.put).toHaveBeenCalledOnce(),
      timeout,
    );
    expect(requestClient.put.mock.calls[0]![1]).toEqual({
      id: '12',
      name: '短袖',
      sort: 0,
      imageUrl: null,
      status: 1,
      version: 1,
    });
  });
  it('属性值去空白判重，新增值传 null，旧值保留 ID', async () => {
    const modal = await open(BaseForm, {
      kind: 'property',
      row: {
        id: '31',
        version: 4,
        name: '颜色',
        values: [
          { id: '311', name: '黑' },
          { id: '312', name: ' 黑 ' },
        ],
      },
    });
    await vi.waitFor(
      () => expect(modal.store.state.confirmDisabled).toBe(false),
      timeout,
    );
    modal.onConfirm();
    await vi.waitFor(
      () =>
        expect(document.body.textContent).toContain(
          $t('product.valueRule', [2]),
        ),
      timeout,
    );
    expect(requestClient.put).not.toHaveBeenCalled();
    const add = [...document.querySelectorAll('button')].find(
      (el) => el.textContent.trim() === $t('product.addValue'),
    )!;
    add.click();
    await nextTick();
    for (const [index, value] of [
      [2, ' 白 '],
      [3, '蓝'],
    ] as const) {
      const input = document.querySelector<HTMLInputElement>(
        'input[aria-label="' + $t('product.values') + ' ' + index + '"]',
      )!;
      input.value = value;
      input.dispatchEvent(new Event('input', { bubbles: true }));
    }
    await nextTick();
    modal.onConfirm();
    await vi.waitFor(
      () => expect(requestClient.put).toHaveBeenCalledOnce(),
      timeout,
    );
    expect(requestClient.put.mock.calls[0]![1]).toEqual({
      id: '31',
      version: 4,
      name: '颜色',
      values: [
        { id: '311', name: '黑' },
        { id: '312', name: '白' },
        { id: null, name: '蓝' },
      ],
    });
  });
  it.each(['close', 'session'])(
    '详情未返回时 %s 不接纳迟到的响应',
    async (action) => {
      let respond!: (detail: SpuDetail) => void;
      const pending = new Promise<SpuDetail>((resolve) => {
        respond = resolve;
      });
      requestClient.get.mockReturnValueOnce(pending);
      const modal = await open(SpuForm, { kind: 'edit', id: '41' });
      await vi.waitFor(
        () => expect(requestClient.get).toHaveBeenCalledOnce(),
        timeout,
      );
      if (action === 'close') {
        await modal.close();
        expect(requestClient.get.mock.calls[0]![1].signal.aborted).toBe(true);
      } else signedInSession.generation = 'other';
      respond(detail);
      await pending;
      await nextTick();
      expect(modal.store.state.confirmDisabled).toBe(true);
      expect(requestClient.get).toHaveBeenCalledOnce();
      expect(document.body.textContent).not.toContain('纯棉短袖');
    },
  );
});
