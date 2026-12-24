// cspell:words skus
import type { Property } from '#/api/product/property';
import type { Pair, Sku, SkuEdit, Spec } from '#/api/product/spu';

import { formatFen } from '#/api/crm/receivable';
import { $t } from '#/locales';

export const priceFields = ['price', 'marketPrice', 'costPrice'] as const;
export type BatchField = 'stock' | (typeof priceFields)[number];
export interface Draft extends Record<BatchField, string> {
  id: null | string;
  specs: Spec[];
  reservedStock: number;
  availableStock: number;
  barcode: string;
  image: string | undefined;
  uploadBlocked: boolean;
  selected: boolean;
}
export interface Dimension extends Pick<Property, 'id' | 'name' | 'values'> {
  selected: string[];
}

const amountPattern = /^\d{1,8}(?:\.\d{1,2})?$/;

export function displayPrice(value: string) {
  return amountPattern.test(value) ? formatFen(parseFen(value)) : value;
}

export function parseFen(
  value: string,
  field: (typeof priceFields)[number] = 'price',
) {
  if (!amountPattern.test(value))
    throw new RangeError(
      `${$t(`product.${field}`)} · ${$t('product.amountRule')}`,
    );
  const [whole, fraction = ''] = value.split('.');
  return Number(whole + fraction.padEnd(2, '0'));
}
function salePrice(value: string) {
  const amount = parseFen(value);
  if (amount === 0) throw new RangeError($t('product.positivePrice'));
  return amount;
}
function validStock(value: string) {
  return /^\d+$/.test(value) && Number(value) <= 2_147_483_647;
}
function parseStock(value: string, reserved: number) {
  if (!validStock(value)) throw new RangeError($t('product.stockRule'));
  if (Number(value) < reserved)
    throw new RangeError($t('product.reservedMinimum', [reserved]));
  return Number(value);
}
export function available(row: Draft) {
  if (!validStock(row.stock) || Number(row.stock) < row.reservedStock)
    return '—';
  return Number(row.stock) - row.reservedStock;
}
function optionalPrice(value: string, field: 'costPrice' | 'marketPrice') {
  return value === '' ? null : parseFen(value, field);
}
export function specKey(specs: Pair[]) {
  if (specs.length === 0) return '0';
  return specs
    .toSorted(
      (a, b) =>
        a.propertyId.length - b.propertyId.length ||
        a.propertyId.localeCompare(b.propertyId),
    )
    .map((pair) => `${pair.propertyId}:${pair.valueId}`)
    .join(',');
}
export function emptyRow(specs: Spec[]): Draft {
  return {
    id: null,
    specs,
    price: '',
    marketPrice: '',
    costPrice: '',
    stock: '',
    reservedStock: 0,
    availableStock: 0,
    barcode: '',
    image: undefined,
    uploadBlocked: false,
    selected: false,
  };
}
export function draft(sku: Sku): Draft {
  return {
    ...emptyRow(sku.specs),
    id: sku.id,
    price: formatFen(sku.priceFen),
    marketPrice:
      sku.marketPriceFen === null ? '' : formatFen(sku.marketPriceFen),
    costPrice: sku.costPriceFen === null ? '' : formatFen(sku.costPriceFen),
    stock: String(sku.stock),
    reservedStock: sku.reservedStock,
    availableStock: sku.availableStock,
    barcode: sku.barcode === null ? '' : sku.barcode,
    image: sku.imageUrl === null ? undefined : sku.imageUrl,
  };
}
export function dimensionsOf(skus: Sku[]) {
  const dimensions = new Map<string, Dimension>();
  for (const { specs } of skus) {
    for (const { propertyId, propertyName, valueId, valueName } of specs) {
      let entry = dimensions.get(propertyId);
      if (entry === undefined) {
        entry = {
          id: propertyId,
          name: propertyName,
          selected: [],
          values: [],
        };
        dimensions.set(propertyId, entry);
      }
      if (!entry.selected.includes(valueId)) {
        entry.selected.push(valueId);
        entry.values.push({ id: valueId, name: valueName });
      }
    }
  }
  return [...dimensions.values()];
}
export function countRows(dimensions: Dimension[]) {
  return dimensions.reduce((count, item) => count * item.selected.length, 1);
}
export function generate(
  dimensions: Dimension[],
  current: Draft[],
  original: Sku[],
) {
  const count = countRows(dimensions);
  if (count > 100 || dimensions.length > 3)
    throw new RangeError($t('product.limit'));
  if (
    !count ||
    new Set(dimensions.map((item) => item.id)).size !== dimensions.length
  )
    throw new RangeError($t('product.selectValues'));
  let combinations: Spec[][] = [[]];
  for (const { id, name, selected, values } of dimensions) {
    const choices = values.filter((item) => selected.includes(item.id));
    if (choices.length !== selected.length)
      throw new RangeError($t('product.selectValues'));
    combinations = combinations.flatMap((pairs) =>
      choices.map((value) => [
        ...pairs,
        {
          propertyId: id,
          propertyName: name,
          valueId: value.id,
          valueName: value.name,
        },
      ]),
    );
  }
  const previous = new Map(
    original.map((sku) => [specKey(sku.specs), draft(sku)]),
  );
  for (const row of current) previous.set(specKey(row.specs), row);
  return combinations.map((specs) => {
    const row = previous.get(specKey(specs));
    return row ? { ...row, specs } : emptyRow(specs);
  });
}
export function applyBatch(
  rows: Draft[],
  fields: BatchField[],
  values: Record<BatchField, string>,
) {
  if (fields.length === 0 || !rows.some((row) => row.selected))
    throw new RangeError($t('product.batchRule'));
  for (const field of fields) {
    if (field === 'stock') {
      for (const row of rows)
        if (row.selected) parseStock(values.stock, row.reservedStock);
    } else if (field === 'price') salePrice(values.price);
    else optionalPrice(values[field], field);
  }
  for (const row of rows) {
    if (!row.selected) continue;
    for (const field of fields)
      row[field] =
        field === 'stock' ? values.stock : displayPrice(values[field]);
  }
}
export function toSkus(rows: Draft[]): SkuEdit[] {
  if (rows.length === 0 || rows.length > 100)
    throw new RangeError($t('product.limit'));
  const barcodes = new Set<string>();
  const keys = new Set<string>();
  return rows.map((row, index) => {
    try {
      const key = specKey(row.specs);
      if (keys.has(key)) throw new RangeError($t('product.duplicate'));
      keys.add(key);
      if (row.uploadBlocked) throw new RangeError($t('product.uploadBlocked'));
      if (
        row.barcode !== '' &&
        (!/^[A-Z0-9][A-Z0-9._-]{0,63}$/.test(row.barcode) ||
          barcodes.has(row.barcode))
      )
        throw new RangeError($t('product.barcodeRule'));
      barcodes.add(row.barcode);
      return {
        id: row.id,
        specs: row.specs.map(({ propertyId, valueId }) => ({
          propertyId,
          valueId,
        })),
        priceFen: salePrice(row.price),
        marketPriceFen: optionalPrice(row.marketPrice, 'marketPrice'),
        costPriceFen: optionalPrice(row.costPrice, 'costPrice'),
        stock: parseStock(row.stock, row.reservedStock),
        barcode: row.barcode === '' ? null : row.barcode,
        imageUrl: row.image === undefined ? null : row.image,
      };
    } catch (error) {
      if (!(error instanceof RangeError)) throw error;
      throw new RangeError($t('product.rowError', [index + 1, error.message]), {
        cause: error,
      });
    }
  });
}
