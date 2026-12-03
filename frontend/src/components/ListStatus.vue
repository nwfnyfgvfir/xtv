<script setup lang="ts">
defineProps<{
  title: string
  hint?: string
  error?: boolean
  compact?: boolean
}>()
</script>

<template>
  <div class="list-status" :class="{ compact }">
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
  min-height: 220px;
  padding: 24px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  text-align: center;
  overflow-wrap: anywhere;
}
.list-status.compact {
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
