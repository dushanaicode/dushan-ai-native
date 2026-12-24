import { onHide, onLoad, onShow, onUnload } from '@dcloudio/uni-app'
import { computed, ref } from 'vue'
import type { OrderDetail, Payment } from '../../core/types'
import { message, requireMember, routeId, useTask } from '../../core/ui'
import { detail } from '../trade'
import { channel, payment } from './index'

export function useOrder() {
  const { busy, error, run } = useTask()
  const id = ref<string>()
  const order = ref<OrderDetail>()
  const pay = ref<Payment>()
  const method = computed(() => order.value && channel(order.value, pay.value))
  let visible = false
  let generation = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  let reading: Promise<void> | undefined

  // 隐藏使本次结果失效。如果已回到前台，等原读取退出再补读。
  async function readVisible() {
    clearTimeout(timer)
    while (visible && id.value) {
      const started = generation
      try {
        const next = await detail(id.value)
        if (started !== generation) continue
        // canPay 不区分未提交和渠道处理中，只在支付单仍开放时查尝试状态。
        const attempt =
          next.state === 'WAIT_PAY' && next.payState === 'OPEN' && !next.reviewRequired
            ? await payment(next)
            : undefined
        if (started !== generation) continue
        pay.value = attempt
        order.value = next
        break
      } catch (reason) {
        if (started === generation) throw reason
      }
    }
    if (
      visible &&
      method.value &&
      ['submitted', 'checking', 'confirming', 'closing', 'closed'].includes(method.value)
    ) {
      timer = setTimeout(() => {
        refresh().catch((reason) => {
          if (visible) error.value = message(reason)
        })
      }, 5000)
    }
  }

  // 手动刷新与静默轮询共用一次读取。仅用户操作改变 busy。
  function refresh() {
    if (!reading)
      reading = readVisible().finally(() => {
        reading = undefined
      })
    return reading
  }

  function change(write: () => Promise<void>) {
    return run(async () => {
      if (reading) await reading
      if (!visible) return
      clearTimeout(timer)
      try {
        await write()
      } finally {
        await refresh()
      }
    })
  }

  function hide() {
    visible = false
    generation++
    clearTimeout(timer)
  }

  onLoad((query) => {
    if (!requireMember()) return
    try {
      id.value = routeId(query?.id)
    } catch (reason) {
      error.value = message(reason)
    }
  })
  onShow(() => {
    visible = true
    if (id.value) run(refresh)
  })
  onHide(hide)
  onUnload(hide)
  return { id, order, pay, method, busy, error, run, refresh, change }
}
