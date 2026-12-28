<script setup lang="ts" generic="T extends { favorited?: boolean }">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import AppIcon from './AppIcon.vue'
import { getErrorMessage } from '@/utils/errors'

const props = defineProps<{
  active?: boolean
  save: (next: boolean) => Promise<T>
}>()
const emit = defineEmits<{ refreshed: [value: T] }>()
const favLoading = ref(false)
const favorited = ref(Boolean(props.active))
watch(() => props.active, (value) => { favorited.value = Boolean(value) })

// Keep the button focusable during a request so keyboard focus stays on the card.
async function toggleFav() {
  if (favLoading.value) return
  favLoading.value = true
  try {
    const result = await props.save(!favorited.value)
    favorited.value = Boolean(result.favorited)
    emit('refreshed', result)
  } catch (error) {
    ElMessage.error(getErrorMessage(error, '收藏操作失败'))
  } finally {
    favLoading.value = false
  }
}
</script>

<template>
  <button
    class="fav"
    type="button"
    :class="{ on: favorited }"
    :aria-disabled="favLoading"
    :aria-label="favorited ? '取消收藏' : '收藏'"
    :aria-pressed="favorited"
    :aria-busy="favLoading"
    @click="toggleFav"
  >
    <span class="fav-badge" aria-hidden="true">
      <span v-if="favLoading" class="fav-spin" />
      <AppIcon v-else name="heart" :size="14" />
    </span>
  </button>
</template>

<style scoped>
.fav {
  position: absolute;
  right: 0;
  top: 0;
  z-index: 5;
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  padding: 0;
  border: 0;
  border-radius: 0;
  background: transparent;
  opacity: 0;
  cursor: pointer;
  touch-action: manipulation;
  transition: opacity var(--dur-2) var(--ease-out);
}
.fav-badge {
  display: grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--poster-fav-bg);
  color: var(--poster-fav-fg);
  border: 1px solid rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  pointer-events: none;
  transition:
    color var(--dur-2) var(--ease-out),
    background-color var(--dur-2) var(--ease-out),
    transform var(--dur-2) var(--ease-out);
}
.collection-card:hover .fav,
.collection-card:focus-within .fav,
.fav.on,
.fav[aria-disabled='true'] {
  opacity: 1;
}
.fav:hover .fav-badge {
  background: var(--poster-fav-active-bg);
  color: var(--poster-fav-active-fg);
  transform: scale(1.08);
}
.fav.on .fav-badge {
  color: var(--poster-fav-active-fg);
  background: var(--poster-fav-active-bg);
}
.fav.on :deep(svg) {
  fill: currentColor;
}
.fav:focus-visible {
  outline: none;
}
.fav:focus-visible .fav-badge {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.fav[aria-disabled='true'] {
  cursor: wait;
}
.fav-spin {
  width: 14px;
  height: 14px;
  border: 2px solid color-mix(in oklab, var(--poster-fav-active-fg) 35%, transparent);
  border-top-color: var(--poster-fav-active-fg);
  border-radius: 50%;
  animation: fav-spin 0.7s linear infinite;
}
@keyframes fav-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (hover: none), (any-pointer: coarse) {
  .fav {
    opacity: 1;
  }
}
</style>
