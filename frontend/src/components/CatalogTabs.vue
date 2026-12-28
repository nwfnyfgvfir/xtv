<script setup lang="ts">
import { ref } from 'vue'
import AppIcon from './AppIcon.vue'

type Category = 'media' | 'actors'
defineProps<{ active: Category; label: string; mediaLabel: string; drag?: number }>()
const emit = defineEmits<{ change: [category: Category] }>()
const media = ref<HTMLButtonElement>()
const actors = ref<HTMLButtonElement>()

function select(category: Category) {
  emit('change', category)
  const button = category === 'media' ? media : actors
  button.value?.focus()
}
</script>

<template>
  <div
    role="group"
    :aria-label="label"
    class="catalog-tabs"
    :class="{ dragging: drag != null }"
    :style="{ '--offset': drag ?? (active === 'media' ? 0 : 1) }"
    @keydown.left.prevent="select('media')"
    @keydown.right.prevent="select('actors')"
  >
    <button ref="media" type="button" value="media" :aria-pressed="active === 'media'" @click="emit('change', 'media')">
      <AppIcon name="film" :size="17" />{{ mediaLabel }}
    </button>
    <button ref="actors" type="button" value="actors" :aria-pressed="active === 'actors'" @click="emit('change', 'actors')">
      <AppIcon name="users" :size="17" />演员
    </button>
  </div>
</template>

<style scoped>
.catalog-tabs {
  display: grid;
  position: relative;
  grid-template-columns: 1fr 1fr;
  padding: 3px;
  border-radius: var(--radius-full);
  background: color-mix(in srgb, var(--text) 8%, transparent);
  user-select: none;
}
.catalog-tabs::before {
  content: '';
  position: absolute;
  inset: 3px auto 3px 3px;
  width: calc(50% - 3px);
  background: var(--panel);
  border-radius: inherit;
  box-shadow: 0 1px 5px #0002, inset 0 0 0 1px var(--border-subtle);
  transform: translateX(calc(var(--offset) * 100%));
  transition: transform .32s cubic-bezier(.22,.8,.22,1.05);
}
.dragging::before { transition: none }
button {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  min-height: 44px;
  padding-inline: clamp(12px, 2vw, 22px);
  font-size: 14px;
  font-weight: 600;
  border: 0;
  color: var(--muted);
  background: transparent;
  border-radius: inherit;
  cursor: pointer;
  transition: color .2s;
}
button:hover, button[aria-pressed=true] { color: var(--text) }
@media (max-width: 415px) {
  .app-icon { display: none }
  button { padding-inline: 14px }
}
</style>
