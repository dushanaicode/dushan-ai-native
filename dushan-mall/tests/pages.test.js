import { onLoad, onReachBottom, onShow } from '@dcloudio/uni-app'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp, effectScope, proxyRefs } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { selected } from '../src/modules/member'
import { pending, resend, restorePending } from '../src/modules/trade/pending'
import { ApiError, clearSession, session } from '../src/core/request'
import Home from '../src/pages/home.vue'
import Me from '../src/pages/me.vue'
import Search from '../src/pages/search.vue'
import Product from '../src/pages/product.vue'
import Login from '../src/pages/login.vue'
import Checkout from '../src/pages/checkout.vue'
import Pending from '../src/components/Pending.vue'
import Cashier from '../src/pages/cashier.vue'
import Addresses from '../src/pages/addresses.vue'

let unload
const calls = []
const stored = new Map()
const member = { userId: '71', accessToken: 'test', expiresTime: 123 }
vi.mock('wot-design-uni/components/wd-toast', () => ({ useToast: () => ({ show: vi.fn() }) }))
vi.mock('@dcloudio/uni-app', () => ({
  onPullDownRefresh: vi.fn(),
  onReachBottom: vi.fn(),
  onLoad: vi.fn(),
  onShow: vi.fn(),
  onHide: vi.fn(),
  onUnload: (fn) => {
    unload = fn
  },
}))

beforeEach(() => {
  calls.length = 0
  stored.clear()
  vi.stubGlobal('__TERMINAL__', '20')
  vi.stubGlobal('uni', {
    request: (call) => {
      call.abort = vi.fn()
      calls.push(call)
      return call
    },
    getStorageInfoSync: () => ({ keys: Array.from(stored.keys()) }),
    getStorageSync: (key) => (stored.has(key) ? stored.get(key) : ''),
    setStorageSync: (key, value) => stored.set(key, value),
    removeStorageSync: (key) => stored.delete(key),
    reLaunch: vi.fn(),
    navigateTo: vi.fn(),
    navigateBack: vi.fn(),
    redirectTo: vi.fn(),
  })
  clearSession()
})
function page(component) {
  return proxyRefs(component.setup({}, { expose: vi.fn() }))
}
function respond(call, data, code = 0) {
  call.success({ statusCode: 200, data: { code, data } })
}
function startLogin(mobile) {
  const form = page(Login)
  form.mobile = mobile
  form.password = 'test'
  form.submit(false)
  return form
}

it('M1 ignores an unloaded login before the next login completes', async () => {
  const first = startLogin('13910000001')
  unload()
  const next = startLogin('13910000002')
  respond(calls[0], member)
  await vi.waitFor(() => expect(first.busy).toBe(false))
  expect(session.value).toBeNull()
  expect(uni.reLaunch).not.toHaveBeenCalled()
  respond(calls[1], { ...member, userId: '72' })
  await vi.waitFor(() => expect(next.busy).toBe(false))
  expect(session.value.userId).toBe('72')
  expect(uni.reLaunch).toHaveBeenCalledTimes(1)
  expect(calls[0].abort).toHaveBeenCalledOnce()
  expect(calls[1].abort).not.toHaveBeenCalled()
})

function checkout(fulfillmentType) {
  session.value = member
  stored.set('mall.session', member)
  const form = page(Checkout)
  form.item = { id: '41', name: 'Test', fulfillmentType, spuVersion: 1 }
  form.sku = { id: '42', priceFen: 199, inStock: true, specs: [], imageUrl: null }
  form.address = { id: '43', name: 'A', mobile: '13910000001', areaName: 'A', detailAddress: 'street' }
  form.account = 'class'
  return form
}

it.each(['MANUAL', 'EXPRESS'])('M5 locks %s delivery details until the write settles', async (type) => {
  const form = checkout(type)
  form.place()
  expect(form.busy).toBe(true)
  let nodes
  await renderToString(
    createSSRApp({
      render() {
        nodes = Checkout.render({}, [], {}, form).children.flatMap((child) =>
          Array.isArray(child.children) ? child.children : [child]
        )
        return null
      },
    })
  )
  if (type === 'MANUAL') {
    const row = nodes.find((n) => n.children?.some?.((node) => node.type === 'input'))
    expect(row.children.find((n) => n.type === 'input').props.disabled).toBe(true)
  } else {
    nodes.find((n) => n.props?.onClick).props.onClick()
    expect(uni.navigateTo).not.toHaveBeenCalled()
  }
  respond(calls[0], null, 1006002001)
  await vi.waitFor(() => expect(form.busy).toBe(false))
})

it('M13 returns to the same order instead of growing the payment stack', () => {
  vi.stubGlobal('getCurrentPages', () => [
    { route: 'pages/order', options: { id: '91' } },
    { route: 'pages/cashier' },
  ])
  const form = page(Cashier)
  form.id = '91'
  form.viewOrder()
  expect(uni.navigateBack).toHaveBeenCalledOnce()
})

it('M14 rejects a 12-prefix number before login and address writes', async () => {
  const login = startLogin('12910000001')
  expect(login.error).toBe('请输入正确的手机号')
  const address = page(Addresses)
  Object.assign(address, { name: 'B', street: 'B', areaId: 123, mobile: '12910000001' })
  address.store()
  expect(address.error).toBe('请输入正确的手机号')
  expect(calls).toHaveLength(0)
})

it.each(['empty', 'offline'])(
  'M8 refreshes the quote after a price refusal and an %s lookup',
  async (lookup) => {
    const form = checkout('MANUAL')
    form.place()
    calls[0].fail()
    await vi.waitFor(() => expect(calls).toHaveLength(2))
    respond(calls[1], { items: [], total: 0 })
    await vi.waitFor(() => expect(form.busy).toBe(false))
    const card = proxyRefs(
      Pending.setup(
        { items: pending },
        {
          expose: vi.fn(),
          emit: (action, ...args) => {
            if (action === 'rejected') form.retryRejected(...args)
          },
        }
      )
    )
    const empty = { items: [], total: 0 }
    card.verify(pending[0])
    respond(calls[2], empty)
    await vi.waitFor(() => expect(card.busy).toBe(false))
    expect(calls).toHaveLength(3)
    card.retry(pending[0])
    respond(calls[3], empty)
    await vi.waitFor(() => expect(calls).toHaveLength(5))
    respond(calls[4], null, 1008002001)
    await vi.waitFor(() => expect(calls).toHaveLength(6))
    if (lookup === 'offline') calls[5].fail()
    else respond(calls[5], empty)
    await vi.waitFor(() => expect(calls).toHaveLength(7))
    expect(calls[6].url).toContain('/product/spu/get')
    respond(calls[6], { ...form.item, skus: [{ id: '42', priceFen: 299, inStock: false }] })
    await vi.waitFor(() => expect(form.sku.priceFen).toBe(299))
    expect(form.sku.inStock).toBe(false)
    expect(pending).toHaveLength(1)
    card.verify(pending[0])
    respond(calls[7], empty)
    await vi.waitFor(() => expect(card.busy).toBe(false))
    const blocked = resend(pending[0])
    expect(calls).toHaveLength(8)
    await expect(blocked).rejects.toMatchObject({ code: 1008001002 })
  }
)

it('M1 invalidates the last login on unload even without a replacement', async () => {
  const old = startLogin('13910000001')
  unload()
  respond(calls[0], member)
  await vi.waitFor(() => expect(old.busy).toBe(false))
  expect(stored.has('mall.session')).toBe(false)
  expect(uni.reLaunch).not.toHaveBeenCalled()
})

it('M5 reloads a changed selection before accepting the next order', async () => {
  const form = checkout('EXPRESS')
  form.place()
  selected.value = '44'
  respond(calls[0], null, 1006002001)
  await vi.waitFor(() => expect(calls).toHaveLength(2))
  expect(form.busy).toBe(true)
  respond(calls[1], [{ id: '44', name: 'B' }])
  await vi.waitFor(() => expect(form.busy).toBe(false))
  expect(form.address.name).toBe('B')
})

it('M13 replaces a cashier reached from a different order', () => {
  vi.stubGlobal('getCurrentPages', () => [
    { route: 'pages/order', options: { id: '93' } },
    { route: 'pages/cashier' },
  ])
  const form = page(Cashier)
  form.id = '91'
  form.viewOrder()
  expect(uni.redirectTo).toHaveBeenCalledWith({ url: '/pages/order?id=91' })
})

it('B clears the old lookup error when the other tab resolves the number', async () => {
  const form = checkout('MANUAL')
  form.place()
  calls[0].fail()
  await vi.waitFor(() => expect(calls).toHaveLength(2))
  calls[1].fail()
  await vi.waitFor(() => expect(form.busy).toBe(false))
  expect(form.error).toBe('连接失败，请检查网络')
  stored.delete('mall.pending.' + member.userId + '.order.' + calls[0].data.requestKey)
  restorePending(member.userId)
  await vi.waitFor(() => expect(form.waiting).toHaveLength(0))
  expect(form.error).toBe('')
})

it('B shows the pending card without a conflict when the storage event is late', async () => {
  const form = checkout('MANUAL')
  const requestKey = 'D'.repeat(32)
  stored.set('mall.pending.' + member.userId + '.order.' + requestKey, { userId: member.userId, requestKey })
  form.place()
  await vi.waitFor(() => expect(form.busy).toBe(false))
  expect(calls).toHaveLength(0)
  expect(form.waiting).toHaveLength(1)
  expect(form.error).toBe('')
})

describe('Catalog pages', () => {
  let scope
  beforeEach(() => {
    vi.clearAllMocks()
    scope = effectScope()
    vi.stubGlobal('window', new EventTarget())
    vi.stubGlobal('localStorage', { getItem: (key) => (stored.has(key) ? stored.get(key) : null) })
    vi.stubGlobal('navigator', { locks: { request: async (_key, update) => update() } })
  })
  afterEach(() => scope.stop())

  function searchPage() {
    const form = scope.run(() => page(Search))
    onShow.mock.lastCall[0]()
    return form
  }

  async function search(form, word) {
    const count = calls.length
    form.input = word
    const result = form.search(word)
    expect(calls).toHaveLength(count + 1)
    expect(calls[count].data.keyword).toBe(word)
    respond(calls[count], { items: [{ name: word }], total: 3 })
    await result
  }

  it('separates guests and members without reading the former shared key', async () => {
    stored.set('mall.search', ['old'])
    const read = vi.spyOn(uni, 'getStorageSync')
    const enumerate = vi.spyOn(uni, 'getStorageInfoSync')
    const form = searchPage()
    expect(read).not.toHaveBeenCalledWith('mall.search')
    expect(enumerate).not.toHaveBeenCalled()
    await search(form, 'guest')
    session.value = member
    expect(form.recent).toEqual([])
    expect(form.input).toBe('')
    expect(form.items).toEqual([])
    await search(form, 'A')
    session.value = { ...member, userId: '72' }
    expect(form.recent).toEqual([])
    await search(form, 'B')
    clearSession()
    expect(form.recent).toEqual(['guest'])
    session.value = member
    expect(form.recent).toEqual(['A'])
    expect(stored.get('mall.search')).toEqual(['old'])
  })

  it('merges with the latest history before appending', async () => {
    session.value = member
    const first = searchPage()
    await search(first, 'A')
    const second = searchPage()
    await search(first, 'B')
    await search(second, 'C')
    expect(second.recent).toEqual(['C', 'B', 'A'])
  })

  it('never restores words cleared in another tab even before its storage event', async () => {
    session.value = member
    const first = searchPage()
    await search(first, 'A')
    const second = searchPage()
    await first.erase()
    await search(second, 'D')
    expect(searchPage().recent).toEqual(['D'])
  })

  it('reloads on show and removes stale chips on a storage event', async () => {
    const form = searchPage()
    expect(onShow).toHaveBeenCalledOnce()
    const show = onShow.mock.lastCall[0]
    const other = searchPage()
    await search(other, 'A')
    show()
    expect(form.recent).toEqual(['A'])
    const key = Array.from(stored.keys())[0]
    await other.erase()
    window.dispatchEvent(Object.assign(new Event('storage'), { key }))
    expect(form.recent).toEqual([])
  })

  it('replaces old results before saving history even when storage is full', async () => {
    const form = searchPage()
    await search(form, 'A')
    uni.setStorageSync = vi.fn(() => {
      throw new DOMException('full', 'QuotaExceededError')
    })
    const request = form.search('B')
    expect(form.term).toBe('B')
    expect(form.items).toEqual([])
    expect(form.busy).toBe(true)
    expect(calls[1].data.keyword).toBe('B')
    respond(calls[1], { items: [{ name: 'B' }], total: 1 })
    await request
    expect(form.error).toBe('')
    expect(form.historyError).toContain('保存')
    expect(form.items).toEqual([{ name: 'B' }])
    expect(form.recent).toEqual(['A'])
  })

  it.each([['bad'], [['A', 2]], ['']])('reports damaged history %j until explicit deletion', async (bad) => {
    const form = searchPage()
    await search(form, 'A')
    const key = Array.from(stored.keys())[0]
    stored.set(key, bad)
    const next = searchPage()
    expect(next.historyError).toContain('损坏')
    await search(next, 'B')
    expect(next.items[0].name).toBe('B')
    expect(stored.get(key)).toEqual(bad)
    await next.erase()
    expect(stored.has(key)).toBe(false)
    expect(next.historyError).toBe('')
    await search(next, 'C')
    expect(next.recent).toEqual(['C'])
  })

  it('drops in-flight results and disables pagination when the search input is emptied', async () => {
    const form = searchPage()
    form.input = 'A'
    const request = form.search('A')
    form.input = ''
    respond(calls[0], { items: [{ name: 'A' }], total: 3 })
    await request
    onReachBottom.mock.lastCall[0]()
    expect(form.term).toBe('')
    expect(form.items).toEqual([])
    expect(form.busy).toBe(false)
    expect(calls).toHaveLength(1)
  })

  it('does not update a different account if the tab was waiting to write', async () => {
    let resume
    navigator.locks.request = (_key, update) =>
      new Promise((resolve) => {
        resume = () => resolve(update())
      })
    session.value = member
    const form = searchPage()
    const first = form.search('private')
    session.value = { ...member, userId: '72' }
    respond(calls[0], { items: [{ name: 'private' }], total: 1 })
    expect(resume).toBeTypeOf('function')
    resume()
    await first
    expect(form.recent).toEqual([])
    expect(form.items).toEqual([])
    expect(Array.from(stored.values())).toEqual([])
  })

  it('locks retries and scroll together without skipping page three', async () => {
    const form = searchPage()
    await search(form, 'A')
    const bottom = onReachBottom.mock.lastCall[0]
    bottom()
    calls[1].fail()
    await vi.waitFor(() => expect(form.error).not.toBe(''))
    const retry = form.load()
    form.load()
    bottom()
    expect(calls.map((call) => call.data.page)).toEqual([1, 2, 2])
    respond(calls[2], { items: [{ name: 'second' }], total: 3 })
    await retry
    bottom()
    expect(calls[3].data.page).toBe(3)
    respond(calls[3], { items: [{ name: 'third' }], total: 3 })
    await vi.waitFor(() => expect(form.items.map((v) => v.name)).toEqual(['A', 'second', 'third']))
  })

  it('allows a new search during an old request and ignores late results', async () => {
    const form = searchPage()
    const first = form.search('A')
    await search(form, 'B')
    respond(calls[0], { items: [{ name: 'old' }], total: 1 })
    await first
    expect(form.items).toEqual([{ name: 'B' }])
  })

  it.each([
    ['MANUAL', 'MANUAL', '99', '1'],
    ['EXPRESS', 'MANUAL', '2', '交付方式'],
    ['MANUAL', 'EXPRESS', '1', '交付方式'],
  ])('blocks stale or invalid checkout %s → %s × %s', async (from, to, quantity, warning) => {
    session.value = member
    stored.set('mall.session', member)
    const form = scope.run(() => page(Checkout))
    const load = onLoad.mock.lastCall[0]
    const result = load({ id: '41', sku: '42', version: '1', price: '199', quantity, fulfillmentType: from })
    respond(calls[0], {
      id: '41',
      spuVersion: 1,
      fulfillmentType: to,
      skus: [{ id: '42', priceFen: 199, inStock: true }],
    })
    await vi.waitFor(() => expect(form.busy && calls.length === 1).toBe(false))
    if (calls.length === 2) respond(calls[1], [])
    await result
    expect(calls).toHaveLength(1)
    expect(form.error).toContain(warning)
    expect(form.sku).toBeUndefined()
  })

  it('invalidates the checkout after a change in delivery type during a requote', async () => {
    const form = scope.run(() => checkout('EXPRESS'))
    const sku = form.sku
    form.retryRejected(new ApiError(1008002001))
    respond(calls[0], { ...form.item, fulfillmentType: 'MANUAL', skus: [sku] })
    await vi.waitFor(() => expect(form.busy).toBe(false))
    expect(form.error).toContain('交付方式')
    expect(form.sku).toBeUndefined()
  })

  it('returns to the first photo when switching SKUs without remounting', () => {
    const form = scope.run(() => page(Product))
    form.item = { imageUrls: ['A', 'B', 'C'] }
    form.sku = { id: '1', imageUrl: 'A' }
    form.current = 1
    form.sku = { id: '2', imageUrl: 'B' }
    expect(form.photos[form.current]).toBe('B')
    expect(form.current).toBe(0)
  })

  it.each([
    [Home, { roots: [{ id: '8', name: '🍵茶饮', imageUrl: null }] }, '🍵'],
    [Me, { member: { nickname: '𠮷野', avatar: null, point: 0 } }, '𠮷'],
  ])('renders a complete initial for a name outside the BMP (%#)', async (component, values, initial) => {
    const form = scope.run(() => page(component))
    Object.assign(form, values)
    const app = createSSRApp({ render: () => component.render({}, [], {}, form) })
    app.component('wd-swiper', () => null)
    const html = await renderToString(app)
    expect(html).toContain('>' + initial + '<')
  })
})
