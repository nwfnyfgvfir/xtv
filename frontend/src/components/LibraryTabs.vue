<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Library } from '@/api/types'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  libraries: Library[]
  selected: number | null
  searching: boolean
}>()
const emit = defineEmits<{ select: [id: number | null] }>()
const entries = computed(() => [
  ...(props.searching ? [{ id: null, name: '全部媒体库', media_count: null }] : []),
  ...props.libraries,
])
const root = ref<HTMLElement>()
const rail = ref<HTMLElement>()
const overflow = ref(false)

function fadeEdges() {
  const el = rail.value
  if (!el) return
  el.classList.toggle('fade-left', el.scrollLeft > 2)
  el.classList.toggle('fade-right', el.scrollWidth - el.clientWidth - el.scrollLeft > 2)
}

// Measure the actual labels, including counts, after a resize, reorder or font change.
watch([root, entries, () => props.selected], ([nav], _, onCleanup) => {
  const viewport = rail.value
  if (!nav || !viewport) return
  const buttons = viewport.querySelectorAll('button')
  const active = viewport.querySelector<HTMLButtonElement>('[aria-pressed="true"]')
  if (!active) return
  function align() {
    if (!nav?.clientWidth || !viewport || !active) return
    overflow.value = viewport.scrollWidth > nav.clientWidth + 1
    viewport.style.setProperty('--x', active.offsetLeft + 'px')
    viewport.style.setProperty('--width', active.offsetWidth + 'px')
    const left = active.offsetLeft - (viewport.clientWidth - active.offsetWidth) / 2
    viewport.scrollLeft = Math.max(0, left)
    fadeEdges()
  }
  align()
  const observer = new ResizeObserver(align)
  observer.observe(nav)
  observer.observe(viewport)
  buttons.forEach(button => observer.observe(button))
  onCleanup(() => observer.disconnect())
}, { flush: 'post' })

function step(event: KeyboardEvent, direction: number) {
  if (!(event.target instanceof HTMLButtonElement)) return
  const next = direction > 0 ? event.target.nextElementSibling : event.target.previousElementSibling
  if (next instanceof HTMLButtonElement) {
    next.focus({ preventScroll: true })
    next.click()
  }
}
</script>

<template>
  <nav ref="root" class="lib-tabs" aria-label="选择媒体库">
    <div
      ref="rail"
      class="rail"
      @scroll.passive="fadeEdges"
      @keydown.left.prevent="step($event, -1)"
      @keydown.right.prevent="step($event, 1)"
    >
      <button
        v-for="entry in entries"
        :key="entry.id ?? 'all'"
        type="button"
        class="lib-tab"
        :aria-pressed="entry.id === selected"
        :title="entry.name"
        @click="emit('select', entry.id)"
      >
        <span class="name">{{ entry.name }}</span>
        <span v-if="entry.id != null" class="count">{{ entry.media_count ?? 0 }}</span>
      </button>
    </div>
    <el-dropdown
      v-if="overflow"
      :persistent="false"
      trigger="click"
      placement="bottom-start"
      popper-class="library-picker"
      :max-height="320"
      @command="entry => emit('select', entry.id)"
    >
      <button type="button" class="expand" aria-label="展开媒体库列表" title="展开媒体库列表">
        <AppIcon name="down" :size="18" />
      </button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item v-for="entry in entries" :key="entry.id ?? 'all'" :command="entry">
            <span class="menu-name">{{ entry.name }}</span>
            <AppIcon v-if="entry.id === selected" name="check" :size="16" />
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </nav>
</template>

<style scoped>
.lib-tabs {
  display: flex;
  align-items: center;
  min-width: 0;
  background: color-mix(in srgb, var(--text) 7%, var(--bg));
  border-radius: var(--radius-full);
}
.rail {
  position: relative;
  display: flex;
  flex: 1 1 auto;
  padding: 3px;
  border-radius: inherit;
  overflow-x: auto;
  overscroll-behavior-x: contain;
  scrollbar-width: none;
  scroll-behavior: smooth;
}
.rail.fade-left { --left: 16px }
.rail.fade-right { --right: 16px }
.rail:where(.fade-left, .fade-right) {
  mask-image: linear-gradient(to right, transparent, #000 var(--left, 0px),
    #000 calc(100% - var(--right, 0px)), transparent);
}
.rail::before {
  content: '';
  position: absolute;
  inset: 3px auto 3px 0;
  width: var(--width, 0);
  transform: translateX(var(--x, 0));
  background: var(--text);
  border-radius: inherit;
  box-shadow: 0 2px 6px #0002;
  transition: transform .32s var(--ease-out), width .32s var(--ease-out);
}
button {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  min-height: 44px;
  border-radius: var(--radius-full);
  border: 0;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  transition: color .18s;
}
button:focus-visible { outline-offset: -3px }
button:hover { color: var(--text) }
.lib-tab {
  flex: 1 0 auto;
  max-width: 100%;
  gap: 7px;
  padding-inline: 20px;
  font-size: 15px;
  font-weight: 600;
  white-space: nowrap;
}
.lib-tab[aria-pressed='true'] { color: var(--bg) }
.lib-tab .name {
  max-width: min(12em, 29vw);
  overflow: hidden;
  text-overflow: ellipsis;
}
.count {
  font-size: 12px;
  font-weight: 500;
  font-variant-numeric: tabular-nums;
}
.lib-tab[aria-pressed='true'] .count { opacity: .76 }
.expand { color: var(--text) }
:global(.library-picker .el-dropdown-menu__item) {
  min-height: 44px;
  font-size: 14px;
}
.menu-name {
  flex: 1;
  min-width: 100px;
  max-width: min(60vw, 320px);
  margin-right: 12px;
  overflow-wrap: anywhere;
}
@media (max-width: 640px) {
  .lib-tabs:has(.lib-tab + .lib-tab) { flex: 1 1 auto }
  .lib-tab { padding-inline: 12px }
}
@media (max-width: 475px) {
  .lib-tab {
    padding-inline: 9px;
    gap: 5px;
    font-size: 14px;
  }
  .lib-tab[aria-pressed='false'] .count { display: none }
}
@media (max-width: 359px) {
  .lib-tab { padding-inline: 7px }
}
</style>
