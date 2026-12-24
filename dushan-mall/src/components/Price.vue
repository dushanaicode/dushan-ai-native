<script setup lang="ts">
import { computed } from 'vue'
import { money } from '../modules/trade'

const props = defineProps<{ fen: number }>()
const value = computed(() => money(props.fen))
</script>

<template>
  <text class="price">
    <text class="fraction">¥</text>
    <text>{{ value.slice(1, -3) }}</text>
    <text class="fraction">{{ value.slice(-3) }}</text>
  </text>
</template>

<style scoped>
.price {
  display: inline-block;
  color: var(--accent);
  font-family: Arial, sans-serif;
  font-size: var(--price-size, 21px);
  font-weight: 700;
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.fraction {
  font-size: 0.68em;
}
</style>
