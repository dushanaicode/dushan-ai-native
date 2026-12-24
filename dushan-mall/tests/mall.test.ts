import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, clearSession, login, request, session, syncSession } from '../src/core/request'
import type { Apply, Create, OrderDetail, Payment } from '../src/core/types'
import { message, orderPlaced } from '../src/core/ui'
import { en, zh } from '../src/core/words'
import { channel, payMock } from '../src/modules/pay'
import { useOrder } from '../src/modules/pay/order'
import { actions, key, localTime, money, state } from '../src/modules/trade'
import {
  check,
  dismiss,
  forRefund,
  forSku,
  pending,
  resend,
  restorePending,
  submit,
} from '../src/modules/trade/pending'

const current = { userId: '9007199254740993', accessToken: 'test-a', expiresTime: 123 }
const rotated = { ...current, accessToken: 'test-b' }
const input: Create = {
  requestKey: 'A'.repeat(32),
  spuId: '21',
  skuId: '31',
  spuVersion: 1,
  quantity: 1,
  expectedUnitPriceFen: 199,
  fulfillmentType: 'MANUAL',
  deliveryTarget: 'Example',
  receiver: null,
}
const apply: Apply = { orderId: '91', version: 2, applyKey: 'B'.repeat(32), reason: 'Return' }
const order: OrderDetail = {
  version: 1,
  payOrderId: '92',
  amountFen: 199,
  productName: 'Course',
  specText: null,
  quantity: 1,
  fulfillmentType: 'MANUAL',
  createTime: '2026-12-22T12:00:00',
  reviewRequired: false,
  receiver: null,
  deliveryTarget: 'Example',
  deliveryNote: null,
  paidAt: null,
  shippedAt: null,
  completedAt: null,
  cancelledAt: null,
  carrier: null,
  trackingNo: null,
  payVersion: 1,
  id: '91',
  orderNo: input.requestKey,
  state: 'WAIT_PAY',
  payState: 'OPEN',
  refundState: null,
  canPay: true,
  canCancel: false,
  canReceive: false,
  canApplyRefund: false,
  refunds: [],
}
const pay: Payment = {
  id: '92',
  version: 1,
  amountFen: 199,
  state: 'OPEN',
  canSubmit: true,
  products: ['MOCK'],
  attemptState: null,
  product: null,
  reviewRequired: false,
}

type Call = {
  url: string
  header: Record<string, string>
  data: object
  success: (value: object) => void
  fail: () => void
}
function response(data: unknown, code = 0) {
  return (call: Call) => call.success({ statusCode: 200, data: { code, data, message: 'private detail' } })
}
const send = vi.fn<(call: Call) => void>()
const relaunch = vi.fn()
const storage = new Map<string, unknown>()
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('__TERMINAL__', '20')
  vi.stubGlobal('isSecureContext', false)
  vi.stubGlobal('uni', {
    request: send,
    getStorageSync: (name: string) => (storage.has(name) ? storage.get(name) : ''),
    getStorageInfoSync: () => ({ keys: Array.from(storage.keys()) }),
    setStorageSync: vi.fn((name: string, value: unknown) => storage.set(name, value)),
    removeStorageSync: vi.fn((name: string) => storage.delete(name)),
    reLaunch: relaunch,
    redirectTo: vi.fn(),
    showToast: vi.fn(),
  })
  storage.clear()
  clearSession()
  storage.set('mall.session', current)
  session.value = current
})

describe('member session', () => {
  it('sends terminal 10 and rotates the mini program cookie only on the auth path', async () => {
    vi.stubGlobal('__TERMINAL__', '10')
    clearSession()
    function grant(value: typeof current, marker: string) {
      return (call: Call) =>
        call.success({
          statusCode: 200,
          data: { code: 0, data: value },
          cookies: ['dushan_member_refresh=' + marker + '; HttpOnly; Secure; Path=/app-api/member/auth'],
        })
    }
    send
      .mockImplementationOnce(grant(current, 'first'))
      .mockImplementationOnce(response(null, 1004003))
      .mockImplementationOnce(grant(rotated, 'second'))
      .mockImplementationOnce(response(false))
    await login({ mobile: '13910000001', password: 'test' }).done
    expect(await request('/member/address/update', 'PUT', {})).toBe(false)
    const calls = send.mock.calls.map(([call]) => call)
    expect(calls[0].header.terminal).toBe('10')
    expect(calls[1].header.Cookie).toBeUndefined()
    expect(calls[2].header.Cookie).toBe('dushan_member_refresh=first')
    expect(calls[2].header.Origin).toBe('https://mall.invalid')
    expect(calls[3].header.Cookie).toBeUndefined()
    expect(session.value?.refreshCookie).toBe('dushan_member_refresh=second')
  })

  it('shares one rotation, including a late 401, and sends the new bearer', async () => {
    let late!: Call
    send
      .mockImplementationOnce(response(null, 1004003))
      .mockImplementationOnce(response(null, 401))
      .mockImplementationOnce((call) => {
        late = call
      })
      .mockImplementationOnce(response(rotated))
      .mockImplementation(response(0))
    const reads = Array.from({ length: 3 }, () => request('/member/user/get', 'GET', {}))
    await reads[0]
    response(null, 401)(late)
    expect(await Promise.all(reads)).toEqual([0, 0, 0])
    const calls = send.mock.calls.map(([call]) => call)
    expect(calls.filter((call) => call.url.endsWith('refresh-token'))).toHaveLength(1)
    expect(calls.slice(-3).map((call) => call.header.Authorization)).toEqual(Array(3).fill('Bearer test-b'))
  })

  it('clears local data and returns to sign-in once on explicitly invalid refresh', async () => {
    send.mockImplementation(response(null, 401))
    const results = await Promise.allSettled([request('/a', 'GET', {}), request('/b', 'GET', {})])
    expect(results.map((r) => r.status)).toEqual(['rejected', 'rejected'])
    expect(session.value).toBeNull()
    expect(uni.removeStorageSync).toHaveBeenCalledWith('mall.session')
    expect(relaunch).toHaveBeenCalledTimes(1)
  })

  it('does not adopt a different member during refresh', async () => {
    send
      .mockImplementationOnce(response(null, 401))
      .mockImplementationOnce(response({ ...rotated, userId: '43' }))
    await expect(request('/a', 'GET', {})).rejects.toMatchObject({ code: 401 })
    expect(session.value).toBeNull()
  })

  it('rejects an old response after switching accounts', async () => {
    let old!: Call
    send
      .mockImplementationOnce((call) => {
        old = call
      })
      .mockImplementationOnce(response({ ...rotated, userId: '43' }))
    const result = request('/member/address/list', 'GET', {})
    clearSession()
    await login({ mobile: '13910000002', code: 'test' }).done
    response(null, 401)(old)
    await expect(result).rejects.toMatchObject({ code: 401 })
    expect(send).toHaveBeenCalledTimes(2)
    expect(send.mock.calls[1][0].header.terminal).toBe('20')
    expect(session.value?.userId).toBe('43')
  })
})

describe('trade intents', () => {
  it('does not resubmit a committed order after losing the response', async () => {
    send
      .mockImplementationOnce((call) => call.fail())
      .mockImplementationOnce(response({ items: [order], total: 1 }))
    await expect(submit(input, 'Course')).resolves.toBe(order.id)
    expect(send.mock.calls[1][0].data).toEqual({ page: 1, pageSize: 1, orderNo: input.requestKey })
    expect(pending).toHaveLength(0)
  })

  it('on failed lookup keeps the snapshot and only retries it after an explicit empty lookup', async () => {
    send.mockImplementationOnce(response(null, 1008001003)).mockImplementationOnce((call) => call.fail())
    await expect(submit(input, 'Course')).rejects.toMatchObject({ code: -1 })
    await expect(submit({ ...input, deliveryTarget: 'other' }, 'Course')).rejects.toMatchObject({
      code: 1008001002,
    })
    expect(send).toHaveBeenCalledTimes(2)
    const empty = response({ items: [], total: 0 })
    send.mockImplementationOnce(empty).mockImplementationOnce(empty).mockImplementationOnce(response(order))
    await expect(resend(pending[0])).rejects.toMatchObject({ code: 1008001002 })
    await expect(check(pending[0])).resolves.toBeNull()
    expect(send).toHaveBeenCalledTimes(3)
    await expect(resend(pending[0])).resolves.toBe(order.id)
    expect(send.mock.calls[4][0].data).toBe(send.mock.calls[0][0].data)
  })

  it('tracks refund separately and finds the exact original number after rejection', async () => {
    send
      .mockImplementationOnce((call) => call.fail())
      .mockImplementationOnce(response({ items: [], total: 0 }))
    await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
    send
      .mockImplementationOnce((call) => call.fail())
      .mockImplementationOnce(response({ ...order, refunds: [{ bizRefundNo: 'C'.repeat(32) }] }))
    await expect(submit(apply, 'Course')).rejects.toMatchObject({ code: 1008001003 })
    expect(pending[0].input).toBe(input)
    expect(pending[1].input).toBe(apply)
    send.mockImplementationOnce(
      response({ ...order, refunds: [{ bizRefundNo: apply.applyKey, state: 'REJECTED' }] })
    )
    await expect(check(pending[1])).resolves.toBe(order.id)
    expect(send).toHaveBeenCalledTimes(5)
    clearSession()
    expect(pending).toHaveLength(0)
  })

  it('retries a refund with its original reason and key after a separate read', async () => {
    send
      .mockImplementationOnce(response(null, 1008001003))
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response({ id: '57' }))
    await expect(submit(apply, 'Course')).rejects.toMatchObject({ code: 1008001003 })
    await expect(submit({ ...apply, reason: 'changed' }, 'Course')).rejects.toMatchObject({
      code: 1008001002,
    })
    await expect(check(pending[0])).resolves.toBeNull()
    await expect(resend(pending[0])).resolves.toBe(order.id)
    expect(send.mock.calls.map(([call]) => call.url.split('/').pop())).toEqual([
      'apply',
      'get',
      'get',
      'get',
      'apply',
    ])
    expect(send.mock.calls[4][0].data).toBe(apply)
  })

  it('blocks double taps and releases an explicitly refused price', async () => {
    send.mockImplementationOnce(response(null, 1008002001))
    const result = submit(input, 'Course')
    await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001002 })
    await expect(result).rejects.toMatchObject({ code: 1008002001, message: '1008002001' })
    expect(send).toHaveBeenCalledTimes(1)
    expect(pending).toHaveLength(0)
  })
})

it('keeps cents exact and keys within contract', () => {
  expect(money(0)).toBe('¥0.00')
  expect(money(1)).toBe('¥0.01')
  expect(money(9999999999)).toBe('¥99999999.99')
  expect(() => money(0.1)).toThrow(ApiError)
  expect(key()).toMatch(/^[A-F0-9]{32}$/)
})

it('obeys action flags and blocks another payment while dispatch is pending', () => {
  expect(actions(order)).toEqual({ pay: true, cancel: false, receive: false, refund: false })
  const paid = { ...order, payState: 'PAID' } as const
  expect(actions(paid).pay).toBe(false)
  expect(state(paid)).toBe('confirming')
  expect(channel(paid, pay)).toBe('confirming')
  expect(channel(order, { ...pay, products: ['WX_NATIVE'] })).toBe('noChannel')
  expect(channel(order, { ...pay, product: 'MOCK', attemptState: 'WAITING' })).toBe('submitted')
  expect(channel(order, pay)).toBe('mock')
  expect(actions({ ...order, canApplyRefund: true, refundState: 'REJECTED' }).refund).toBe(true)
})

it('ships matching nonempty translations', () => {
  expect(Object.keys(zh).sort()).toEqual(Object.keys(en).sort())
  expect([...Object.values(zh), ...Object.values(en)].every((value) => value.trim().length > 0)).toBe(true)
})

let show: () => void
let hide: () => void
let unload: () => void
vi.mock('@dcloudio/uni-app', () => ({
  onLoad: (load: (params: object) => void) => load({ id: '91' }),
  onShow: (fn: () => void) => {
    show = fn
  },
  onHide: (fn: () => void) => {
    hide = fn
  },
  onUnload: (fn: () => void) => {
    unload = fn
  },
}))

describe('payment updates', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('polls the original order silently, shares slow reads and stops once the trade advances', async () => {
    let slow!: Call
    send
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response({ ...pay, product: 'MOCK', attemptState: 'WAITING' }))
      .mockImplementationOnce((call) => {
        slow = call
      })
      .mockImplementationOnce(response({ ...order, state: 'TO_FULFILL', payState: 'PAID' }))
    const page = useOrder()
    show()
    await vi.advanceTimersByTimeAsync(4999)
    expect(page.method.value).toBe('submitted')
    expect(send).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(page.busy.value).toBe(false)
    expect(slow.data).toEqual({ id: order.id })
    const manual = page.refresh()
    await vi.advanceTimersByTimeAsync(15000)
    expect(send).toHaveBeenCalledTimes(3)
    response({ ...order, payState: 'PAID' })(slow)
    await manual
    expect(page.method.value).toBe('confirming')
    await vi.advanceTimersByTimeAsync(15000)
    expect(page.method.value).toBe('finished')
    expect(send).toHaveBeenCalledTimes(4)
  })

  it('stops on hide, unload, review and read failure and permits manual recovery', async () => {
    const paid = { ...order, payState: 'PAID' }
    send
      .mockImplementationOnce(response(paid))
      .mockImplementationOnce(response(paid))
      .mockImplementationOnce((call) => call.fail())
      .mockImplementationOnce(response({ ...paid, reviewRequired: true }))
      .mockImplementation(response(paid))
    const page = useOrder()
    show()
    await vi.advanceTimersByTimeAsync(1)
    hide()
    await vi.advanceTimersByTimeAsync(10000)
    expect(send).toHaveBeenCalledTimes(1)
    show()
    await vi.advanceTimersByTimeAsync(15000)
    expect(send).toHaveBeenCalledTimes(3)
    expect(page.error.value).toBe(zh.offline)
    await page.run(page.refresh)
    expect(page.method.value).toBe('review')
    await vi.advanceTimersByTimeAsync(10000)
    expect(send).toHaveBeenCalledTimes(4)
    await page.run(page.refresh)
    unload()
    await vi.advanceTimersByTimeAsync(10000)
    expect(send).toHaveBeenCalledTimes(5)
  })

  it('checks the payment attempt for review before polling and starts after submission', async () => {
    send
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response(pay))
      .mockImplementationOnce(response({ action: 'NONE' }))
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response({ ...pay, attemptState: 'SENDING' }))
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response({ ...pay, reviewRequired: true, attemptState: 'WAITING' }))
    const page = useOrder()
    show()
    await vi.advanceTimersByTimeAsync(1)
    await page.change(async () => {
      await payMock(order, pay)
    })
    expect(send.mock.calls[2][0].url).toMatch(/order\/submit$/)
    expect(page.method.value).toBe('checking')
    await vi.advanceTimersByTimeAsync(15000)
    expect(page.method.value).toBe('review')
    expect(send).toHaveBeenCalledTimes(7)
  })

  it('does not schedule an unsubmitted order or a late hidden read', async () => {
    let late!: Call
    send
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response(pay))
      .mockImplementationOnce((call) => {
        late = call
      })
    const page = useOrder()
    show()
    await vi.advanceTimersByTimeAsync(10000)
    expect(page.method.value).toBe('mock')
    expect(send).toHaveBeenCalledTimes(2)
    const pendingRead = page.refresh()
    hide()
    response(order)(late)
    await pendingRead
    await vi.advanceTimersByTimeAsync(10000)
    expect(send).toHaveBeenCalledTimes(3)
  })
})

it('unlocks explicit refusals without probing or replaying the original write', async () => {
  for (const [intent, codes] of [
    [input, [1006001002, 1006002000, 1006002001, 1006005003, 1006006000, 1008002001, 1008004000]],
    [apply, [502, 1006001000, 1008001001, 1008002003, 1008003000, 1008003001, 1008004000, 1008004001]],
  ] as const) {
    for (const code of codes) {
      send.mockClear().mockImplementationOnce(response(null, code))
      await expect(submit(intent, 'Course')).rejects.toMatchObject({ code })
      expect(send).toHaveBeenCalledTimes(1)
      expect(pending).toHaveLength(0)
    }
  }
  expect(message(new ApiError(1008004001))).toBe(zh.fundsReview)
  send.mockImplementationOnce(response({ id: '87' }))
  await expect(submit({ ...apply, applyKey: key() }, 'Course')).resolves.toBe(order.id)
})

it('converts UTC seconds to local calendar days including year boundaries and daylight saving', () => {
  try {
    vi.stubEnv('TZ', 'Asia/Shanghai')
    expect(localTime('2026-12-31T16:00:01')).toBe('2027-01-01 00:00:01')
    vi.stubEnv('TZ', 'America/Los_Angeles')
    expect(localTime('2026-01-01T07:59:59')).toBe('2025-12-31 23:59:59')
    expect(localTime('2026-07-01T07:00:00')).toBe('2026-07-01 00:00:00')
    expect(() => localTime('2026-02-30T01:02:03')).toThrow(ApiError)
    expect(() => localTime('2026-02-28T01:02:03Z')).toThrow(ApiError)
  } finally {
    vi.unstubAllEnvs()
  }
})

it('only redirects from a visible checkout after a delayed success', async () => {
  let late!: Call
  send.mockImplementationOnce((call) => {
    late = call
  })
  let visible = true
  const result = submit(input, 'Course').then((id) => orderPlaced(id, visible))
  visible = false
  response(order)(late)
  await result
  expect(uni.redirectTo).not.toHaveBeenCalled()
  expect(uni.showToast).toHaveBeenCalledWith(expect.objectContaining({ title: zh.placed }))
  orderPlaced(order.id, true)
  expect(uni.redirectTo).toHaveBeenCalledWith({ url: '/pages/cashier?id=91' })
})

it('M2 keeps the new tab owner when an old refresh fails', async () => {
  let delayed!: Call
  send.mockImplementationOnce(response(null, 401)).mockImplementationOnce((call) => {
    delayed = call
  })
  const old = request('/member/address/list', 'GET', {})
  await vi.waitFor(() => expect(delayed).toBeDefined())
  const next = { ...rotated, userId: '77' }
  storage.set('mall.session', next)
  delayed.fail()
  await expect(old).rejects.toBeInstanceOf(ApiError)
  expect(storage.get('mall.session')).toEqual(next)
  expect(session.value?.userId).not.toBe(current.userId)
})

it('M3 retains only member and request numbers across a revoked renewal', async () => {
  send
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(response(null, 401))
    .mockImplementationOnce(response(null, 1004004))
  await expect(submit(input, 'Course')).rejects.toBeInstanceOf(ApiError)
  expect(session.value).toBeNull()
  expect([...storage.values()]).toEqual([{ userId: current.userId, requestKey: input.requestKey }])
})

it('M4 does not block another SKU or resend the first order', async () => {
  const other = { ...input, skuId: '32', requestKey: 'C'.repeat(32) }
  send
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(response({ items: [], total: 0 }))
    .mockImplementationOnce(response({ ...order, orderNo: other.requestKey }))
  await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
  await expect(submit(other, 'Course')).resolves.toBe(order.id)
  expect(send.mock.calls[2][0].data).toBe(other)
})

it('M6 keeps the key when a retry is refused while the original may still commit', async () => {
  const empty = response({ items: [], total: 0 })
  send
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(empty)
    .mockImplementationOnce(empty)
    .mockImplementationOnce(empty)
    .mockImplementationOnce(response(null, 1006002001))
    .mockImplementationOnce(empty)
  await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
  await check(pending[0])
  await expect(resend(pending[0])).rejects.toMatchObject({ code: 1006002001 })
  expect(send.mock.calls[5][0].data).toMatchObject({ orderNo: input.requestKey })
  expect(pending[0].input).toBe(input)
})

it('M7 queries after HTTP 502 even with a business refusal body', async () => {
  send
    .mockImplementationOnce((call) => call.success({ statusCode: 502, data: { code: 502 } }))
    .mockImplementationOnce(response({ items: [order], total: 1 }))
  await expect(submit(input, 'Course')).resolves.toBe(order.id)
})

it('M9 distinguishes closing and closed while the trade is catching up', () => {
  expect(state({ ...order, payState: 'CLOSING' })).toBe('closing')
  expect(state({ ...order, payState: 'CLOSED' })).toBe('closed')
})

it('M10 only calls a waiting mock attempt a mock settlement', () => {
  for (const [product, attemptState] of [
    ['WX_NATIVE', 'WAITING'],
    ['MOCK', 'PREPARED'],
    ['MOCK', 'UNKNOWN'],
  ])
    expect(channel(order, { ...pay, product, attemptState })).toBe('checking')
})

it('M11 identifies a failed disbursement on the approved refund', () => {
  const failed: OrderDetail = {
    ...order,
    state: 'COMPLETED',
    payState: 'PAID',
    refundState: 'APPROVED',
    refunds: [
      {
        id: '17',
        bizRefundNo: apply.applyKey,
        state: 'APPROVED',
        payRefundState: 'FAILED',
        reason: 'A',
        createTime: order.createTime,
        reviewedAt: null,
        refundedAt: null,
        reviewNote: null,
      },
    ],
  }
  expect(state(failed)).toBe('refundFailed')
})

it('M12 discards a hidden OPEN result and reads again on return', async () => {
  let old!: Call
  send
    .mockImplementationOnce((call) => {
      old = call
    })
    .mockImplementationOnce((call) =>
      call.url.includes('/pay/')
        ? response(pay)(call)
        : response({ ...order, state: 'TO_FULFILL', payState: 'PAID' })(call)
    )
  const page = useOrder()
  show()
  hide()
  show()
  response(order)(old)
  await vi.waitFor(() => expect(page.busy.value).toBe(false))
  expect(page.order.value?.state).toBe('TO_FULFILL')
})

it('M3 finds an original refund after re-login and never replays a stored number', async () => {
  send.mockImplementationOnce((call) => call.fail()).mockImplementationOnce(response(order))
  await expect(submit(apply, 'Original')).rejects.toMatchObject({ code: 1008001003 })
  clearSession()
  expect([...storage.values()]).toEqual([
    { userId: current.userId, orderId: apply.orderId, applyKey: apply.applyKey },
  ])
  restorePending('77')
  expect(pending).toHaveLength(0)
  storage.set('mall.session', current)
  session.value = current
  restorePending(current.userId)
  expect(pending[0].input).toBeNull()
  send.mockImplementationOnce(response(order))
  await expect(check(pending[0])).resolves.toBeNull()
  await expect(resend(pending[0])).rejects.toMatchObject({ code: 1008001002 })
  send.mockImplementationOnce(response({ ...order, refunds: [{ bizRefundNo: apply.applyKey }] }))
  await expect(check(pending[0])).resolves.toBe(order.id)
  expect([...storage.keys()]).toEqual(['mall.session'])
})

it('M4 scopes open requests to each SKU and refund order and allows explicit clearing', async () => {
  const empty = response({ items: [], total: 0 })
  send
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(empty)
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(response(order))
  await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
  await expect(submit(apply, 'Original')).rejects.toMatchObject({ code: 1008001003 })
  expect(forSku('31')).toHaveLength(1)
  expect(forSku('32')).toHaveLength(0)
  expect(forRefund(apply.orderId)).toBe(true)
  expect(forRefund('98')).toBe(false)
  expect(() => dismiss(pending[0])).toThrow(ApiError)
  send.mockImplementationOnce(empty)
  await check(pending[0])
  dismiss(pending[0])
  expect(forSku('31')).toHaveLength(0)
  expect(pending[0].input).toBe(apply)
})

it('M2 rejects an old form before sending when the storage event is late', async () => {
  const next = { ...rotated, userId: '77' }
  storage.set('mall.session', next)
  await expect(request('/member/address/update', 'PUT', {})).rejects.toMatchObject({ code: 401 })
  expect(send).not.toHaveBeenCalled()
  expect(relaunch).toHaveBeenCalledWith({ url: '/pages/home' })
  expect(session.value).toEqual(next)
  storage.delete('mall.session')
  syncSession()
  expect(session.value).toBeNull()
})

it('M2 never clears a different stored session, even before the change event', () => {
  const next = { ...rotated, userId: '77' }
  storage.set('mall.session', next)
  clearSession()
  expect(storage.get('mall.session')).toEqual(next)
})

it('M2 leaves the mini program outside browser tab synchronization', () => {
  vi.stubGlobal('__TERMINAL__', '10')
  storage.clear()
  syncSession()
  expect(session.value).toEqual(current)
  expect(relaunch).not.toHaveBeenCalled()
})

it('M9 polls through CLOSED until the trade is cancelled', async () => {
  vi.useFakeTimers()
  try {
    send
      .mockImplementationOnce(response(order))
      .mockImplementationOnce(response({ ...pay, state: 'CLOSED' }))
      .mockImplementationOnce(response({ ...order, payState: 'CLOSED', state: 'CANCELLED' }))
    const page = useOrder()
    show()
    await vi.advanceTimersByTimeAsync(1)
    expect(page.method.value).toBe('closed')
    await vi.advanceTimersByTimeAsync(12000)
    expect(page.order.value?.state).toBe('CANCELLED')
    expect(send).toHaveBeenCalledTimes(3)
  } finally {
    vi.useRealTimers()
  }
})

// 两份模块共用同一个 uni 存储，但各自持有页内会话和续期请求。
async function secondTab() {
  vi.resetModules()
  const tab = await import('../src/core/request')
  tab.restore()
  return tab
}

describe('A cross-tab refresh', () => {
  it.each(['failure', 'success'])('handles %s first when Web Locks are unavailable', async (first) => {
    const other = await secondTab()
    const rotations: Call[] = []
    send.mockImplementation((call) => {
      if (call.url.endsWith('refresh-token')) rotations.push(call)
      else if (call.header.Authorization === 'Bearer test-b') response(true)(call)
      else response(null, 1004003)(call)
    })
    const left = request('/a', 'GET', {}).catch((e: ApiError) => e.code)
    const right = other.request('/b', 'GET', {}).catch((e: ApiError) => e.code)
    await vi.waitFor(() => expect(rotations).toHaveLength(2))
    if (first === 'failure') {
      rotations[0].fail()
      expect(await left).toBe(-1)
      expect(storage.get('mall.session')).toEqual(current)
    }
    response(rotated)(rotations[1])
    expect(await right).toBe(true)
    if (first === 'success') {
      rotations[0].fail()
      expect(await left).toBe(true)
    } else {
      await expect(request('/a', 'GET', {})).resolves.toBe(true)
    }
    expect(rotations).toHaveLength(2)
    expect(storage.get('mall.session')).toEqual(rotated)
    expect(relaunch).not.toHaveBeenCalled()
  })

  it('serializes two tabs and rechecks the token inside the Web Lock', async () => {
    vi.stubGlobal('isSecureContext', true)
    const other = await secondTab()
    const rotations: Call[] = []
    send.mockImplementation((call) => {
      if (call.url.endsWith('refresh-token')) rotations.push(call)
      else if (call.header.Authorization === 'Bearer test-b') response(true)(call)
      else response(null, 401)(call)
    })
    const results = Promise.all([request('/a', 'GET', {}), other.request('/b', 'GET', {})])
    await vi.waitFor(() => expect(rotations.length).toBeGreaterThan(0))
    const count = rotations.length
    for (const call of rotations) response(rotated)(call)
    expect(count).toBe(1)
    expect(await results).toEqual([true, true])
    expect(rotations).toHaveLength(1)
  })

  it.each([502, 504])('keeps the shared session on gateway HTTP %i', async (statusCode) => {
    send
      .mockImplementationOnce(response(null, 401))
      .mockImplementationOnce((call) => call.success({ statusCode, data: { code: 1004004 } }))
    await expect(request('/a', 'GET', {})).rejects.toMatchObject({ code: -2 })
    expect(storage.get('mall.session')).toEqual(current)
    expect(relaunch).not.toHaveBeenCalled()
  })

  it('keeps a session when the authentication service is temporarily unavailable', async () => {
    send.mockImplementationOnce(response(null, 401)).mockImplementationOnce(response(null, 1004009))
    await expect(request('/a', 'GET', {})).rejects.toMatchObject({ code: 1004009 })
    expect(storage.get('mall.session')).toEqual(current)
    expect(relaunch).not.toHaveBeenCalled()
  })

  it('uses a new stored token even if the old renewal returns revoked', async () => {
    send
      .mockImplementationOnce(response(null, 401))
      .mockImplementationOnce((call) => {
        storage.set('mall.session', rotated)
        response(null, 1004004)(call)
      })
      .mockImplementationOnce(response(true))
    await expect(request('/a', 'GET', {})).resolves.toBe(true)
    expect(send.mock.calls[2][0].header.Authorization).toBe('Bearer test-b')
  })

  it('keeps a valid renewal when the retried resource returns 401', async () => {
    send
      .mockImplementationOnce(response(null, 401))
      .mockImplementationOnce(response(rotated))
      .mockImplementationOnce(response(null, 401))
    await expect(request('/a', 'GET', {})).rejects.toMatchObject({ code: 401 })
    expect(storage.get('mall.session')).toEqual(rotated)
    expect(send).toHaveBeenCalledTimes(3)
  })
})

describe('B pending numbers shared by two tabs', () => {
  const second = { ...input, requestKey: 'D'.repeat(32) }
  it('stops a stale checkout before saving a number when the owner event is late', async () => {
    storage.set('mall.session', { ...rotated, userId: '83' })
    await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 401 })
    expect(send).not.toHaveBeenCalled()
    expect([...storage.keys()]).toEqual(['mall.session'])
    expect(uni.setStorageSync).not.toHaveBeenCalled()
  })

  it.each(['before', 'after'])(
    'merges an unknown SKU when the event comes %s the second checkout',
    async (event) => {
      await secondTab()
      const other = await import('../src/modules/trade/pending')
      send
        .mockImplementationOnce((call) => call.fail())
        .mockImplementationOnce((call) => call.fail())
        .mockImplementationOnce(response({ ...order, orderNo: second.requestKey }))
      await expect(submit(input, 'Course')).rejects.toMatchObject({ code: -1 })
      if (event === 'before') other.restorePending(current.userId)
      await expect(other.submit(second, 'Course')).rejects.toMatchObject({ code: 1008001002 })
      other.restorePending(current.userId)
      expect(send).toHaveBeenCalledTimes(2)
      expect(other.pending).toHaveLength(1)
      expect(other.pending[0].input).toBeNull()
      expect(other.pending[0].reference).toEqual({ userId: current.userId, requestKey: input.requestKey })
      restorePending(current.userId)
      expect(pending).toHaveLength(1)
      expect(pending[0].input).toBe(input)
    }
  )

  it('does not resend a number removed by the other tab during the last lookup', async () => {
    const empty = response({ items: [], total: 0 })
    send
      .mockImplementationOnce((call) => call.fail())
      .mockImplementationOnce(empty)
      .mockImplementationOnce(empty)
      .mockImplementationOnce((call) => {
        storage.delete('mall.pending.' + current.userId + '.order.' + input.requestKey)
        empty(call)
      })
      .mockImplementationOnce(response(order))
    await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
    await check(pending[0])
    await expect(resend(pending[0])).rejects.toMatchObject({ code: 1008001002 })
    expect(send).toHaveBeenCalledTimes(4)
  })

  it.each(['before', 'after'])('honors a removal delivered %s the next checkout', async (event) => {
    await secondTab()
    const other = await import('../src/modules/trade/pending')
    const empty = response({ items: [], total: 0 })
    send
      .mockImplementationOnce((call) => call.fail())
      .mockImplementationOnce(empty)
      .mockImplementationOnce(empty)
      .mockImplementationOnce(response({ ...order, orderNo: second.requestKey }))
    await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
    other.restorePending(current.userId)
    await check(pending[0])
    dismiss(pending[0])
    if (event === 'before') other.restorePending(current.userId)
    await expect(other.submit(second, 'Course')).resolves.toBe(order.id)
    other.restorePending(current.userId)
    expect(other.pending).toHaveLength(0)
  })
})

it('M8 forbids resending a stale price after a failed lookup followed by an empty one', async () => {
  const empty = response({ items: [], total: 0 })
  send
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(empty)
    .mockImplementationOnce(empty)
    .mockImplementationOnce(empty)
    .mockImplementationOnce(response(null, 1008002001))
    .mockImplementationOnce((call) => call.fail())
    .mockImplementationOnce(empty)
    .mockImplementationOnce(empty)
    .mockImplementationOnce(response(order))
  await expect(submit(input, 'Course')).rejects.toMatchObject({ code: 1008001003 })
  const item = pending[0]
  await check(item)
  await expect(resend(item)).rejects.toMatchObject({ code: -1 })
  expect(pending[0]).toBe(item)
  await expect(check(item)).resolves.toBeNull()
  await expect(resend(item)).rejects.toMatchObject({ code: 1008001002 })
  expect(send).toHaveBeenCalledTimes(7)
})
