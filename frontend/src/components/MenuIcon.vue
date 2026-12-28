<script setup lang="ts">
import AppIcon from './AppIcon.vue'

defineProps<{ name: string; subtle?: boolean }>()
const colors: Record<string, string> = {
  palette: '#8261d7', folder: '#3386e6', server: '#288d83', translate: '#526ad4',
  image: '#cf7343', shield: '#67788c', settings: '#288d83', edit: '#3386e6',
  refresh: '#21998a', trash: 'var(--danger)', clock: '#ba762c', sort: '#8261d7',
  search: '#3386e6',
}
</script>

<template>
  <span class="menu-icon" :class="{ subtle }" :style="{ '--tint': colors[name] }" aria-hidden="true">
    <AppIcon :name="name" :size="subtle ? 18 : 20" />
  </span>
</template>

<style scoped>
.menu-icon {
  display: inline-grid;
  flex: none;
  place-items: center;
  width: 36px;
  height: 36px;
  border-radius: 10px;
  color: white;
  background: linear-gradient(155deg, #ffffff2e, transparent 72%), var(--tint, var(--accent));
  box-shadow: inset 0 1px 1px #ffffff40;
}
.subtle {
  width: 30px;
  height: 30px;
  margin-inline: 3px;
  border-radius: 9px;
  color: color-mix(in srgb, var(--tint) 64%, var(--text));
  background: color-mix(in srgb, var(--tint) 16%, transparent);
  box-shadow: none;
}
</style>
