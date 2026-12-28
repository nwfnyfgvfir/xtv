<script setup lang="ts">
import { computed } from 'vue'
import { monogramChar, monogramStyle } from '@/utils/monogram'

const props = withDefaults(
  defineProps<{
    number?: string | null
    title?: string | null
    filename?: string | null
    size?: 'xs' | 'sm' | 'lg'
  }>(),
  { size: 'sm' },
)

const glyph = computed(() =>
  monogramChar({ number: props.number, title: props.title, filename: props.filename }),
)
const seed = computed(() => props.number || props.title || props.filename || glyph.value)
const style = computed(() => monogramStyle(seed.value))
const caption = computed(() => props.number || props.title || '')
</script>

<template>
  <div class="cover-placeholder" :class="size" :style="style" aria-hidden="true">
    <span class="glyph">{{ glyph }}</span>
    <span v-if="caption && size === 'lg'" class="caption num">{{ caption }}</span>
  </div>
</template>

<style scoped>
.cover-placeholder {
  width: 100%;
  height: 100%;
  aspect-ratio: var(--poster-ratio);
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  padding: 18px;
  overflow: hidden;
  background: linear-gradient(150deg,
    hsl(var(--mono-hue) var(--placeholder-s) calc(var(--placeholder-l) + 7%)),
    hsl(var(--mono-hue) var(--placeholder-s) calc(var(--placeholder-l) - 6%)));
  color: var(--placeholder-fg);
}
.glyph {
  position: relative;
  font-family: var(--font-display);
  font-size: 48px;
  font-weight: 500;
  opacity: 0.86;
  line-height: 1;
}
.lg .glyph {
  font-size: 76px;
}
.caption {
  max-width: 90%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: var(--placeholder-muted);
}
.lg {
  border-radius: var(--radius-card);
}
.xs {
  gap: 0;
  padding: 6px;
}
.xs .glyph {
  font-size: 24px;
}
</style>
