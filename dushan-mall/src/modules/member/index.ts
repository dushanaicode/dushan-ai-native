import { ref, watch } from 'vue'
import { ApiError, epoch, request, session } from '../../core/request'
import type { Address, Member } from '../../core/types'

export const selected = ref<string | null>(null)
watch(
  epoch,
  () => {
    selected.value = null
  },
  { flush: 'sync' }
)

export async function profile() {
  const value = await request<Member>('/member/user/get', 'GET', {})
  if (!session.value || value.id !== session.value.userId) throw new ApiError(401)
  return value
}

const base = '/member/address/'
export const addresses = () => request<Address[]>(base + 'list', 'GET', {})

export async function save(address: Omit<Address, 'areaName' | 'id'>, id: string | null) {
  if (id === null) return request<string>(base + 'create', 'POST', address)
  await request(base + 'update', 'PUT', { ...address, id })
  return id
}

export async function remove(id: string) {
  await request(base + 'delete?id=' + id, 'DELETE', {})
  if (selected.value === id) selected.value = null
}

const regions = new Map(__AREAS__.map(([id, name, parent]) => [id, { id, name, parent }]))

export function children(parent: number) {
  return Array.from(regions.values()).filter((area) => area.parent === parent)
}

export function knownRegion(id: number) {
  return regions.has(id)
}

export function regionName(id: number): string {
  const area = regions.get(id)
  if (!area) throw new ApiError(400)
  if (area.parent === 1) return area.name
  const parent = regionName(area.parent)
  return parent === area.name ? parent : parent + ' ' + area.name
}

export function fullAddress(address: Address) {
  // 关闭地区服务时 areaName 合法为空，按同一行政区划表解析 areaId。
  const area = address.areaName === null ? regionName(address.areaId) : address.areaName
  return area + ' ' + address.detailAddress
}
