import { publicGet } from '../../core/request'
import type { Category, Detail, Page, Product, Sku } from '../../core/types'

export const categories = () => publicGet<Category[]>('/product/category/tree', {})

export function products(page: number, filter: { categoryId?: string; keyword?: string }) {
  return publicGet<Page<Product>>('/product/spu/page', { page, pageSize: 10, ...filter })
}

export const product = (id: string) => publicGet<Detail>('/product/spu/get', { id })

export function spec(sku: Sku) {
  return sku.specs.map((pair) => pair.valueName).join(' / ')
}
