<script setup lang="ts">
import { useMessage } from 'wot-design-uni/components/wd-message-box'
import { epoch } from '../core/request'
import { t, type Word } from '../core/ui'

const box = useMessage()

async function ask(word: Word) {
  const owner = epoch.value
  try {
    await box.confirm({ title: t(word), confirmButtonText: t('ok'), cancelButtonText: t('cancel') })
    return owner === epoch.value
  } catch (result) {
    if (
      result &&
      typeof result === 'object' &&
      'action' in result &&
      (result.action === 'cancel' || result.action === 'modal')
    )
      return false
    throw result
  }
}

defineExpose({ ask })
</script>
<template><wd-message-box /></template>
