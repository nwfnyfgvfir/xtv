<script setup lang="ts">
import AppIcon from './AppIcon.vue'

defineProps<{
  icon?: string
  title: string
  hint?: string
  error?: boolean
  compact?: boolean
}>()
</script>

<template>
  <div class="list-status" :class="{ compact }">
    <AppIcon v-if="!compact" :name="icon || (error ? 'info' : 'film')" :size="38" />
    <div :role="error ? 'alert' : 'status'">
      <p class="status-title">{{ title }}</p>
      <p v-if="hint" class="status-hint">{{ hint }}</p>
    </div>
    <slot />
  </div>
</template>

<style scoped>
.list-status {
  display: grid;
  justify-items: center;
  align-content: center;
  gap: 16px;
  min-height: clamp(240px, 42svh, 460px);
  padding: 24px;
  color: var(--muted);
  text-align: center;
  overflow-wrap: anywhere;
}
.list-status.compact {
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  min-height: 0;
  padding: 12px 16px;
  margin-bottom: 16px;
  text-align: left;
}
.status-title {
  margin: 0;
  color: var(--text);
  font-size: 18px;
  font-weight: 600;
}
.status-hint {
  margin: 5px 0 0;
  color: var(--muted);
  font-size: var(--text-sm);
}
.list-status :deep(.el-button) {
  min-height: 44px;
}
</style>
