<script setup lang="ts" generic="T extends string">
import { computed, onDeactivated, ref } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  modelValue: T
  options: { value: T; label: string }[]
  label: string
  hint?: string
}>()
const emit = defineEmits<{ change: [value: T] }>()
const dialog = ref<HTMLDialogElement>()
const ascending = computed(() => props.modelValue.endsWith('_asc'))
const selected = computed(() => props.options.find(o => o.value === props.modelValue))
const opposite = computed(() => {
  const key = props.modelValue.replace(/_(asc|desc)$/, ascending.value ? '_desc' : '_asc')
  return props.options.find(o => o.value === key)
})

function openPicker() {
  dialog.value?.showModal()
  dialog.value?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus()
}

function choose(value: T) {
  dialog.value?.close()
  if (value !== props.modelValue) emit('change', value)
}

onDeactivated(() => dialog.value?.close())
</script>

<template>
  <div class="catalog-sort">
    <button
      v-if="opposite"
      type="button"
      class="reverse"
      :aria-label="'切换为' + opposite.label"
      :title="'切换为' + opposite.label"
      @click="choose(opposite.value)"
    >
      <AppIcon :name="ascending ? 'sortUp' : 'sort'" :size="19" />
    </button>
    <button
      type="button"
      class="sort-picker"
      :aria-label="label + '，' + selected?.label"
      aria-haspopup="dialog"
      @click="openPicker"
    >
      {{ selected?.label }}<AppIcon name="down" :size="14" />
    </button>
    <dialog ref="dialog" class="sort-sheet" :aria-label="label" @click.self="dialog?.close()">
      <div class="sheet-body">
        <header>
          <h2>{{ label }}</h2>
          <button type="button" aria-label="关闭排序" @click="dialog?.close()">
            <AppIcon name="close" :size="18" />
          </button>
        </header>
        <div class="choices">
          <button
            v-for="option in options"
            :key="option.value"
            type="button"
            :aria-pressed="option.value === modelValue"
            @click="choose(option.value)"
          >
            <AppIcon v-if="option.value === modelValue" name="check" :size="16" />
            {{ option.label }}
          </button>
        </div>
        <p v-if="hint">{{ hint }}</p>
      </div>
    </dialog>
  </div>
</template>

<style scoped>
.catalog-sort, button, header {
  display: flex;
  align-items: center;
}
.catalog-sort { flex-shrink: 0; color: var(--text-soft) }
button {
  justify-content: center;
  gap: 6px;
  cursor: pointer;
  padding: 0;
  min-height: 44px;
  min-width: 44px;
  background: transparent;
  border: 0;
  border-radius: var(--radius-full);
  color: inherit;
  font-size: 14px;
  font-weight: 500;
}
.sort-picker { padding: 0 4px 0 10px; position: relative }
.sort-picker::before {
  content: '';
  position: absolute;
  left: 0;
  height: 15px;
  width: 1px;
  background: var(--border);
}
.sort-picker:hover, .reverse:hover { color: var(--accent) }
.sort-sheet {
  border: 1px solid var(--border-subtle);
  border-radius: 26px;
  width: min(394px, calc(100% - 24px));
  max-height: calc(100dvh - 24px);
  padding: 0;
  color: var(--text);
  background: var(--bg-elevated);
  box-shadow: 0 20px 80px #0003;
  overscroll-behavior: contain;
}
.sort-sheet[open] { animation: reveal .22s var(--ease-out) }
.sort-sheet::backdrop { background: #0006; backdrop-filter: blur(5px) }
.sheet-body { padding: 12px 18px 20px }
header { justify-content: space-between; margin: 0 -6px 12px 4px }
header button { color: var(--muted) }
h2 { font-size: 19px; font-weight: 650; margin: 0 }
.choices { display: grid; grid-template-columns: 1fr 1fr; gap: 10px }
.choices button {
  min-height: 50px;
  background: color-mix(in srgb, var(--text) 7%, transparent);
  border-radius: 15px;
  font-weight: 550;
}
.choices button:hover { background: var(--panel-hover) }
.choices button[aria-pressed=true] { color: var(--bg); background: var(--text) }
p { color: var(--muted); margin: 16px 4px 0; font-size: 13px }
@media (max-width: 700px) {
  .sort-sheet { margin: auto auto calc(12px + env(safe-area-inset-bottom)) }
}
@media (max-height: 360px) {
  .sheet-body { padding-block: 6px 12px }
  .choices button { min-height: 44px }
}
@keyframes reveal {
  from { opacity: 0; transform: translateY(12px) }
}
</style>
