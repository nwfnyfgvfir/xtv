<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ThemePreview from './ThemePreview.vue'
import AppIcon from '@/components/AppIcon.vue'
import { type ThemeId, useTheme } from '@/composables/useTheme'

withDefaults(
  defineProps<{
    showSettingsLink?: boolean
    compact?: boolean
  }>(),
  {
    showSettingsLink: true,
    compact: false,
  },
)

const route = useRoute()
const router = useRouter()
const { theme, currentTheme, isDark, themes, setTheme, toggle } = useTheme()

const open = ref(false)
const rootEl = ref<HTMLElement | null>(null)
const triggerEl = ref<HTMLButtonElement | null>(null)

function togglePanel() {
  open.value = !open.value
}

function closePanel(restoreFocus = false) {
  if (!open.value) return
  open.value = false
  if (restoreFocus) triggerEl.value?.focus()
}

function pickTheme(id: ThemeId) {
  setTheme(id)
}

function openAppearanceSettings() {
  closePanel(false)
  void router.push({ path: '/settings', query: { section: 'appearance' } })
}

function onPointerDown(event: PointerEvent) {
  if (!open.value || !rootEl.value) return
  const target = event.target
  if (target instanceof Node && !rootEl.value.contains(target)) {
    closePanel(false)
  }
}

function onKeyDown(event: KeyboardEvent) {
  if (open.value && event.key === 'Escape') {
    event.stopPropagation()
    closePanel(true)
  }
}

watch(() => route.fullPath, () => closePanel(false))

onMounted(() => {
  document.addEventListener('pointerdown', onPointerDown)
  document.addEventListener('keydown', onKeyDown)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onPointerDown)
  document.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div ref="rootEl" class="theme-switcher" :class="{ open, compact }">
    <button
      ref="triggerEl"
      type="button"
      class="theme-trigger"
      :aria-expanded="open"
      aria-haspopup="dialog"
      :aria-label="`切换主题，当前为${currentTheme.name}`"
      :title="`主题：${currentTheme.name}`"
      @click="togglePanel"
    >
      <AppIcon name="palette" :size="18" />
      <span v-if="!compact" class="trigger-label">{{ currentTheme.name }}</span>
      <span class="trigger-dot" :style="{ background: currentTheme.preview.accent }" aria-hidden="true" />
    </button>

    <Transition name="theme-pop">
      <div
        v-if="open"
        class="theme-popover"
        role="dialog"
        aria-label="选择界面主题"
      >
        <header class="popover-head">
          <div>
            <p class="popover-title">外观主题</p>
            <p class="popover-sub">当前 · {{ currentTheme.name }}</p>
          </div>
          <button
            type="button"
            class="quick-mode"
            :title="isDark ? '快速切到浅色主题' : '快速切到深色主题'"
            @click="toggle"
          >
            <AppIcon :name="isDark ? 'sun' : 'moon'" :size="14" />
            <span>{{ isDark ? '浅色' : '深色' }}</span>
          </button>
        </header>

        <div class="theme-list" role="radiogroup" aria-label="可用主题">
          <button
            v-for="item in themes"
            :key="item.id"
            type="button"
            role="radio"
            class="theme-option"
            :class="{ active: theme === item.id }"
            :aria-checked="theme === item.id"
            @click="pickTheme(item.id)"
          >
            <ThemePreview class="mini-stage" :palette="item.preview" />
            <span class="option-meta">
              <span class="option-row">
                <span class="option-name">{{ item.name }}</span>
                <span v-if="theme === item.id" class="option-check" aria-hidden="true">
                  <AppIcon name="check" :size="12" />
                </span>
              </span>
              <span class="option-tag">{{ item.badge }}</span>
            </span>
          </button>
        </div>

        <footer v-if="showSettingsLink" class="popover-foot">
          <button type="button" class="more-link" @click="openAppearanceSettings">
            <span>外观画廊与网格密度</span>
            <AppIcon name="chevron" :size="13" />
          </button>
        </footer>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.theme-switcher {
  position: relative;
}

.theme-trigger {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  height: 44px;
  padding: 0 11px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  color: var(--text-soft);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition:
    background-color var(--dur-1) var(--ease-out),
    border-color var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out);
}

.compact .theme-trigger {
  width: 44px;
  padding: 0;
}

.theme-trigger:hover,
.open .theme-trigger {
  background: var(--panel-hover);
  border-color: var(--accent-line);
  color: var(--text);
}

.trigger-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
  box-shadow: 0 0 0 2px var(--accent-soft);
}

.compact .trigger-dot {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 6px;
  height: 6px;
  box-shadow: 0 0 0 1.5px var(--bg-elevated);
}

.theme-popover {
  position: absolute;
  top: calc(100% + 10px);
  right: 0;
  width: min(332px, calc(100vw - 28px));
  max-height: calc(100dvh - 112px);
  overflow-y: auto;
  padding: 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--panel);
  box-shadow: var(--shadow-lg);
  z-index: var(--z-modal);
}

.popover-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding-bottom: 12px;
  margin-bottom: 12px;
  border-bottom: 1px solid var(--border-subtle);
}

.popover-title {
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}

.popover-sub {
  margin: 2px 0 0;
  font-size: 11px;
  color: var(--muted);
}

.quick-mode {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-height: 44px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  background: var(--bg-elevated);
  color: var(--text-soft);
  font-size: 11px;
  font-weight: 500;
  cursor: pointer;
  transition:
    border-color var(--dur-1) var(--ease-out),
    color var(--dur-1) var(--ease-out),
    background-color var(--dur-1) var(--ease-out);
}

.quick-mode:hover {
  border-color: var(--accent-line);
  color: var(--accent);
  background: var(--accent-soft);
}

.theme-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.theme-option {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 7px;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition:
    border-color var(--dur-1) var(--ease-out),
    background-color var(--dur-1) var(--ease-out),
    transform var(--dur-1) var(--ease-out);
}

.theme-option:hover {
  border-color: var(--border-strong);
  background: var(--panel-hover);
  transform: translateY(-1px);
}

.theme-option.active {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.theme-option .mini-stage {
  height: 54px;
  border-radius: 6px;
}
.option-meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 0 2px;
}

.option-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
}

.option-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--text);
}

.option-check {
  display: grid;
  place-items: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--accent);
  color: var(--on-accent);
  flex-shrink: 0;
}

.option-tag {
  font-size: 10px;
  color: var(--muted);
}

.popover-foot {
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid var(--border-subtle);
}

.more-link {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 44px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--muted);
  font-size: 11px;
  cursor: pointer;
  transition:
    color var(--dur-1) var(--ease-out),
    background-color var(--dur-1) var(--ease-out);
}

.more-link:hover {
  color: var(--accent);
  background: var(--accent-soft);
}

.theme-pop-enter-active,
.theme-pop-leave-active {
  transition:
    opacity var(--dur-2) var(--ease-out),
    transform var(--dur-2) var(--ease-out);
  transform-origin: top right;
}

.theme-pop-enter-from,
.theme-pop-leave-to {
  opacity: 0;
  transform: translateY(-6px) scale(0.97);
}

@media (max-width: 1020px) {
  .trigger-label {
    display: none;
  }
  .theme-trigger {
    width: 44px;
    padding: 0;
  }
  .trigger-dot {
    position: absolute;
    top: 6px;
    right: 6px;
    width: 6px;
    height: 6px;
    box-shadow: 0 0 0 1.5px var(--bg-elevated);
  }
}

@media (max-width: 860px) {
  .theme-trigger {
    width: 44px;
    height: 44px;
  }
  .trigger-dot {
    top: 8px;
    right: 8px;
  }
}

@media (max-width: 520px) {
  .theme-popover {
    position: fixed;
    top: 72px;
    left: 12px;
    right: 12px;
    width: auto;
    max-height: calc(100dvh - 156px);
    overflow-y: auto;
  }
}
</style>
