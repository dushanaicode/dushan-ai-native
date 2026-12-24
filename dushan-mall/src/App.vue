<script setup lang="ts">
import { onLaunch, onShow } from '@dcloudio/uni-app'
import { watch } from 'vue'
import { ApiError, epoch, restore, session, sessionKey, syncSession } from './core/request'
import { check, pending, pendingPrefix, restorePending } from './modules/trade/pending'
import { language, message, open, t } from './core/ui'

async function recover(userId: string) {
  const owner = epoch.value
  restorePending(userId)
  for (const item of [...pending]) {
    if (owner !== epoch.value) return
    if (!pending.includes(item)) continue
    try {
      const id = await check(item)
      if (owner !== epoch.value) return
      if (id === null) {
        uni.showToast({ title: t('notFound'), icon: 'none' })
        continue
      }
      const answer = await uni.showModal({
        title: t('found'),
        content: t('foundHint'),
        confirmText: t('viewOrder'),
        cancelText: t('later'),
      })
      if (owner === epoch.value && answer.confirm) open('order?id=' + id)
    } catch (error) {
      if (!(error instanceof ApiError)) throw error
      if (owner === epoch.value) uni.showToast({ title: message(error), icon: 'none' })
    }
  }
}

onLaunch(() => {
  language()
  restore()
  watch(
    () => session.value?.userId,
    (id) => {
      if (id) return recover(id)
    },
    { immediate: true, flush: 'sync' }
  )
  // #ifdef H5
  window.addEventListener('storage', (event) => {
    if (event.key === null || event.key === sessionKey || event.key.startsWith(pendingPrefix)) syncStorage()
  })
  // #endif
})
// #ifdef H5
function syncStorage() {
  syncSession()
  if (session.value) restorePending(session.value.userId)
}
onShow(syncStorage)
// #endif
</script>

<style>
@import './theme.css';

page {
  color: var(--ink);
  background: var(--wash);
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif;
}
view,
text,
button,
input,
textarea,
image,
scroll-view {
  box-sizing: border-box;
}
view,
text {
  overflow-wrap: anywhere;
}
image {
  display: block;
}
.screen {
  min-height: 100vh;
  max-width: 560px;
  margin: auto;
  padding: 0 var(--edge) calc(86px + env(safe-area-inset-bottom));
}
.row,
.between,
.wrap,
.dock,
.stack {
  display: flex;
  gap: var(--gap);
}
.row,
.between,
.wrap,
.dock {
  align-items: center;
}
.between {
  justify-content: space-between;
}
.wrap {
  flex-wrap: wrap;
  gap: 8px;
}
.stack {
  flex-direction: column;
}
.grow {
  flex: 1;
  min-width: 0;
}
.fixed {
  flex-shrink: 0;
}
.top {
  margin-top: 18px;
}
.gap {
  margin-top: 6px;
}
.card,
.section,
.panel {
  border-radius: var(--radius);
  background: var(--paper);
  overflow: hidden;
}
.section,
.panel {
  padding: var(--pad);
  margin-bottom: var(--gap);
}
.panel {
  background: var(--wash);
  margin: 0;
}
.title {
  font-weight: 700;
  font-size: 20px;
  line-height: 1.4;
}
.heading {
  font-weight: 650;
  font-size: 16px;
  line-height: 1.45;
}
.label {
  font-weight: 600;
  font-size: 14px;
}
.muted,
.hint {
  color: var(--muted);
  font-size: 13px;
}
.hint {
  text-align: center;
  padding: 20px 0;
}
.code {
  color: var(--muted);
  font-size: 12px;
  word-break: break-all;
  font-variant-numeric: tabular-nums;
}
.accent {
  color: var(--accent);
}
.notice {
  padding: 12px var(--pad);
  border-radius: var(--small);
  background: var(--tint);
  color: var(--accent);
  font-weight: 600;
  border-left: 4px solid var(--brand);
  margin: var(--gap) 0;
}
.split {
  padding-top: var(--gap);
  border-top: 1px solid var(--line);
}
.center {
  text-align: center;
}
.field {
  display: flex;
  align-items: center;
  width: 100%;
  height: 48px;
  background: var(--wash);
  padding: 0 var(--pad);
  border-radius: var(--small);
  font-size: 15px;
  color: var(--ink);
}
textarea.field {
  display: block;
  height: 100px;
  padding: 12px var(--pad);
}
.dock {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  margin: auto;
  max-width: 560px;
  z-index: 5;
  background: var(--paper);
  border-top: 1px solid var(--line);
  padding: 9px var(--edge) calc(9px + env(safe-area-inset-bottom));
}
.mall-nav.wd-tabbar {
  max-width: 560px;
  margin: auto;
  right: 0;
}
.screen .wd-button.is-text,
.screen .wd-button.is-plain {
  --wot-button-primary-bg-color: var(--accent);
}
.screen .wd-message-box__actions {
  background: var(--paper);
}
.screen .wd-tag.is-primary {
  border-radius: 4px;
  padding: 1px 5px;
  max-width: 100%;
}
.screen .wd-cell__icon {
  color: var(--accent);
}
.screen .form .wd-tabs,
.screen .form .wd-tabs__nav {
  background: var(--paper);
}
.screen .field input {
  background: transparent;
  color: var(--ink);
}
.screen .wrap .wd-button {
  max-width: 100%;
}
.screen .wrap .wd-button__text {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
}
.screen .wrap .wd-button__content {
  min-width: 0;
  max-width: 100%;
}

.entry .wd-search__field {
  pointer-events: none;
}
.screen .search.wd-search {
  background: var(--paper);
  border: 1.5px solid var(--brand);
  border-radius: 24px;
  padding: 1px 3px 1px 0;
}
.screen .wd-popup-wrapper .sheet.wd-popup {
  background: var(--paper);
  border-radius: 18px 18px 0 0;
  max-width: 560px;
  margin: auto;
  right: 0;
}
</style>
