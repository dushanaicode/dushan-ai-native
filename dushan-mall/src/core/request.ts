import { shallowRef } from 'vue'
import type { Session } from './types'

export class ApiError extends Error {
  constructor(readonly code: number) {
    super(String(code))
  }
}

export const sessionKey = 'mall.session'
const auth = '/member/auth/'
const refreshCodes = [401, 1004001, 1004002, 1004003, 1004004, 1004006, 1002000006, 1002000009, 1002000010]
export const session = shallowRef<Session | null>(null)
export const epoch = shallowRef(0)
let loginId = 0
let loginTask: UniApp.RequestTask | undefined
let refreshing: Promise<void> | null = null

function valid(value: Session) {
  return (
    typeof value.userId === 'string' &&
    /^[1-9]\d{0,18}$/.test(value.userId) &&
    typeof value.accessToken === 'string' &&
    value.accessToken.length > 0 &&
    Number.isSafeInteger(value.expiresTime)
  )
}

function storedSession(): Session | null {
  const saved = uni.getStorageSync(sessionKey)
  if (saved === '') return null
  if (
    !saved ||
    !valid(saved) ||
    (__TERMINAL__ === '10' && !/^dushan_member_refresh=[^;\s]+$/.test(saved.refreshCookie))
  ) {
    uni.removeStorageSync(sessionKey)
    return null
  }
  return saved
}

export function restore() {
  session.value = storedSession()
}

function cancelLogin() {
  loginId++
  // 网页还会接收登录响应的 HttpOnly Cookie，作废时一并中止在途请求。
  loginTask?.abort()
  loginTask = undefined
}

function replaceOwner(next: Session | null) {
  cancelLogin()
  epoch.value++
  refreshing = null
  session.value = next
}

// 网页共享存储。切换账号时丢弃整个旧页面栈；同一会员的令牌轮换不清空交易快照。
export function syncSession() {
  if (__TERMINAL__ !== '20') return
  const saved = storedSession()
  if (saved?.userId !== session.value?.userId) {
    replaceOwner(saved)
    uni.reLaunch({ url: '/pages/home' })
  } else if (saved?.accessToken !== session.value?.accessToken) {
    session.value = saved
  }
}

export function clearSession() {
  const current = session.value
  replaceOwner(null)
  const saved = storedSession()
  if (current && saved && saved.userId === current.userId && saved.accessToken === current.accessToken)
    uni.removeStorageSync(sessionKey)
}

type Method = 'GET' | 'POST' | 'PUT' | 'DELETE'
interface Envelope<T> {
  code: number
  data: T
}

async function send<T>(path: string, method: Method, data: object, account: Session | null) {
  const header: Record<string, string> = { terminal: __TERMINAL__ }
  const cookieRoute = path === auth + 'refresh-token' || path === auth + 'logout'
  if (account && path !== auth + 'refresh-token') header.Authorization = 'Bearer ' + account.accessToken
  if (__TERMINAL__ === '10' && cookieRoute && account) {
    if (!account.refreshCookie) throw new ApiError(401)
    header.Cookie = account.refreshCookie
    header.Origin = __API__.slice(0, -'/app-api'.length)
  }
  const result = await new Promise<UniApp.RequestSuccessCallbackResult>((resolve, reject) => {
    const task = uni.request({
      url: __API__ + path,
      method,
      data,
      header,
      timeout: 15000,
      withCredentials: path.startsWith(auth),
      success: resolve,
      fail: () => reject(new ApiError(-1)),
    })
    if (path === auth + 'login' || path === auth + 'sms-login') loginTask = task
  })
  const body = result.data as Envelope<T>
  if (result.statusCode === 401) throw new ApiError(401)
  if (result.statusCode !== 200) throw new ApiError(-2)
  if (!body || !Number.isInteger(body.code)) throw new ApiError(-2)
  if (body.code !== 0) throw new ApiError(body.code)
  if (body.data == null) throw new ApiError(-2)
  return { data: body.data, cookies: result.cookies }
}

export async function publicGet<T>(path: string, data: object) {
  return (await send<T>(path, 'GET', data, null)).data
}

export async function sendCode(mobile: string) {
  const result = await send<number>(auth + 'send-sms-code', 'POST', { mobile, scene: 1 }, null)
  if (!Number.isInteger(result.data) || result.data < 1) throw new ApiError(-2)
  return result.data
}

async function authenticate(
  action: 'login' | 'sms-login' | 'refresh-token',
  credentials: object,
  attempt: number | null
) {
  const owner = epoch.value
  const previous = session.value
  const result = await send<Session>(auth + action, 'POST', credentials, previous)
  if (attempt !== null && attempt !== loginId) throw new ApiError(401)
  syncSession()
  if (owner !== epoch.value) throw new ApiError(401)
  // 同会员的另一个标签已完成轮换，不能让迟到的续期覆盖它。
  if (action === 'refresh-token' && previous !== session.value) return
  if (!valid(result.data)) throw new ApiError(-2)
  const { userId, accessToken, expiresTime } = result.data
  if (action === 'refresh-token' && (!previous || userId !== previous.userId)) throw new ApiError(401)
  const next: Session = { userId, accessToken, expiresTime }
  if (__TERMINAL__ === '10') {
    if (!Array.isArray(result.cookies)) throw new ApiError(-2)
    const cookie = result.cookies.find((line) => /^dushan_member_refresh=[^;\s]+/.test(line))
    if (!cookie) throw new ApiError(-2)
    next.refreshCookie = cookie.split(';')[0]
  }
  uni.setStorageSync(sessionKey, next)
  if (action !== 'refresh-token') epoch.value++
  session.value = next
}

export function login(input: { mobile: string; password: string } | { mobile: string; code: string }) {
  cancelLogin()
  const id = loginId
  const current = () => id === loginId
  return {
    current,
    cancel() {
      if (current()) cancelLogin()
    },
    done: authenticate('code' in input ? 'sms-login' : 'login', input, id).finally(() => {
      if (current()) loginTask = undefined
    }),
  }
}

function renew(owner: number, account: Session) {
  if (!refreshing) {
    async function rotate() {
      // 轮到当前标签时，另一标签可能已完成轮换或切换会员。
      if (memberFor(owner) !== account) return
      try {
        await authenticate('refresh-token', {}, null)
      } catch (error) {
        if (memberFor(owner) !== account) return
        if (error instanceof ApiError && refreshCodes.includes(error.code)) {
          clearSession()
          uni.reLaunch({ url: '/pages/login' })
        }
        throw error
      }
    }
    // 同一刷新凭据被重复使用会撤销整个会话。锁内完成轮换和共享存储写入。
    const locks = __TERMINAL__ === '20' && globalThis.isSecureContext && navigator.locks
    refreshing = (locks ? locks.request<void>(sessionKey, rotate) : rotate()).finally(() => {
      if (owner === epoch.value) refreshing = null
    })
  }
  return refreshing
}

export function memberFor(owner: number) {
  syncSession()
  if (!session.value || owner !== epoch.value) throw new ApiError(401)
  return session.value
}

export async function request<T>(path: string, method: Method, data: object): Promise<T> {
  const owner = epoch.value
  for (let attempt = 0; ; attempt++) {
    const current = memberFor(owner)
    try {
      const result = await send<T>(path, method, data, current)
      memberFor(owner)
      return result.data
    } catch (error) {
      if (!(error instanceof ApiError) || !refreshCodes.includes(error.code)) throw error
      const latest = memberFor(owner)
      if (attempt === 1) throw error
      // 迟到的 401 直接用已轮换的令牌，不再发起第二次续期。
      if (current === latest) await renew(owner, current)
    }
  }
}

export async function logout() {
  const owner = epoch.value
  try {
    if (refreshing) await refreshing
    syncSession()
    if (owner === epoch.value) await send(auth + 'logout', 'POST', {}, session.value)
  } finally {
    if (owner === epoch.value) clearSession()
  }
}
